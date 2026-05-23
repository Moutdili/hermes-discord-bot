# Architecture — Hermes Discord Bot

## Project Structure

```
hermes-discord-bot/
├── main.py                      # Entry point (1168 lines). AIAgent + Tree + Voice + TTS + Log dispatch.
│                                # Contains all slash commands, voice pipeline glue, TTS, background
│                                # tasks, goal loop, session tracking, and message routing.
├── bot.py                       # Archived previous version (490 lines). Used a PTY-based HermesSession
│                                # approach. Kept for reference.
├── requirements.txt             # Python dependencies
├── .env                         # Secrets: DISCORD_TOKEN, OPENAI_API_KEY, DEEPSEEK_API_KEY, LOG_CHANNEL_*
├── .env.example                 # Template for .env
├── PLAN.md / PLAN_REFONTE.md    # Implementation plans
├── README.md                    # Project overview
├── deploy/
│   └── hermes-bot.service       # systemd service unit
├── audio/
│   ├── fouet.mp3                # Whip sound effect (60KB)
│   └── goal.mp3                 # Jamal meme sound (227KB)
└── src/
    ├── __init__.py              # Package marker
    ├── config.py                # .env validation (BotConfig dataclass)
    ├── voice_receiver.py        # Voice capture: RTP decode, AEAD decrypt, DAVE E2EE, Opus decode,
    │                            # per-user buffering, adaptive flush / silence detection
    ├── whisper_transcriber.py   # STT via OpenAI Whisper API (async, rate-limited)
    ├── holepunch.py             # NAT traversal + UDP reader for voice reception
    ├── log_dispatcher.py        # Routes classified logs to Discord channels (#logs-general,
    │                            # #logs-errors, #statut-taches)
    ├── whip_handler.py          # Emoji reaction → join VC → play audio → /retry (the "whip" mechanic)
    ├── hermes_session.py        # Archived PTY-based Hermes session manager
    └── slash_commands.py        # Archived slash command manager (HTTP API registration)
```

## How Voice Pipeline Works

See VOICE_PIPELINE.md for the full audio flow. The voice pipeline is wired in `main.py`:

1. `on_voice_state_update` detects a non-bot user joining a voice channel
2. Creates a `VoiceReceiver`, attaches it to the VoiceClient's socket listener
3. Calls `holepunch_and_read()` to enable NAT traversal + UDP reading
4. `VoiceReceiver._on_packet()` receives raw UDP → RTP parsing → NaCl AEAD decrypt → DAVE E2EE → Opus decode → PCM buffer
5. `VoiceReceiver._poll_loop()` runs every 100ms, checks silence thresholds
6. On utterance flush (adaptive 0.5s gap / hard-cap 10s / long-silence 2.5s), calls `on_utterance(pcm_data, user_id, duration)`
7. `WhisperTranscriber.transcribe()` converts PCM → WAV 16kHz mono → OpenAI Whisper API → text
8. Text runs through `AIAgent.run_conversation()` in a thread via `run_in_executor`
9. Response posted to a text channel + TTS audio played in voice channel

## How Commands Are Dispatched

### Registration

Commands are registered with `@bot.tree.command(name=..., description=...)`. Two-stage sync:

1. `bot.tree.sync()` is attempted first (may fail on Python 3.14)
2. HTTP fallback in `_sync_commands()`: DELETE existing guild commands, then POST each payload via Discord REST API v10

### Dispatch Flow

```
Discord → Gateway → on_interaction (slash) or process_commands(!prefix)
                            │
                            ▼
                     _defer(thinking=True)  ← 15-minute timeout window
                            │
                            ▼
                     COMMAND_IMPLS lookup OR _mk_handler
                            │
                ┌───────────┴───────────┐
                │                       │
         Specific handler       Generic handler
         (threaded, sync)       (send to AIAgent)
                │                       │
                └───────────┬───────────┘
                            ▼
                    _reply(i, text)
                     (followup.send)
```

### Specific Command Implementations (`COMMAND_IMPLS`)

These commands have real behavior, not just chat-to-agent passthrough:

| Command      | Handler               | Behavior                                              |
|--------------|-----------------------|-------------------------------------------------------|
| stop         | `_handle_stop()`      | pkill -9 all hermes/run_agent processes               |
| agents       | `_handle_agents()`    | Show ps listing of hermes processes                   |
| background   | `_handle_background()`| Start async agent thread, deliver result when done    |
| model        | `_handle_model()`     | Switch API provider/model, auto-detect from prefix    |
| goal         | `_handle_goal()`      | Set/clear/pause/resume persistent goal with loop      |
| steer        | `_handle_steer()`     | Inject feedback as immediate agent instruction        |
| status       | `_handle_status()`    | Show model, provider, process count, goal state       |
| config       | `_handle_config()`    | Show current model/provider/base_url                  |
| help         | `_handle_help()`      | List available commands                               |
| retry        | `_handle_retry()`     | Send retry prompt to agent                            |
| handoff      | `_handle_handoff()`   | Save to state.db, initiate platform transfer          |
| yolo         | `_handle_yolo()`      | Toggle auto-approve dangerous commands                |
| usage        | `_handle_usage()`     | Show process count + token usage from state.db        |
| new          | `_handle_new()`       | Reset session ID + clear conversation history         |
| compress     | `_handle_compress()`  | Summarize conversation history into 2 messages        |

### Generic Commands (34 remaining)

All other commands (topic, clear, redraw, history, save, undo, title, branch, rollback, snapshot, queue, subgoal, resume, sessions, personality, verbose, reasoning, fast, tools, toolsets, skills, bundles, cron, curator, kanban, reload, reload-mcp, reload-skills, browser, plugins, commands, restart, insights) are sent to the AIAgent as `[Hermes command: /{name}] Execute the /{name} command.`

## TTS (Text-to-Speech) Flow

```
Response text from AIAgent
       │
       ▼
_speak(text, vc)                    ← runs in a daemon thread
       │
       ▼
Strip markdown (**, _, ~, `, >, #, [], (), -)
Strip control chars
Truncate to 1000 chars
       │
       ▼
POST https://api.openai.com/v1/audio/speech
{model: 'tts-1', voice: from TTS_VOICE env, speed: 1.0, response_format: 'mp3'}
       │
       ▼
Save to /tmp/hermes_tts.mp3
       │
       ▼
bot.loop.call_soon_threadsafe() → vc.play(FFmpegPCMAudio) with volume 0.8
```

The TTS voice is configurable via `/voice` command or `TTS_VOICE` env var. Available voices: alloy, echo, fable, onyx, nova, shimmer, coral, ash, sage.

VoiceReceiver is paused during TTS playback to avoid capturing the bot's own audio.

## SOUL Loading

The AIAgent loads its personality from `~/.hermes/SOUL.md`:

```python
_shared_agent = AIAgent(
    load_soul_identity=True,   # Reads ~/.hermes/SOUL.md
    ...
)
```

The SOUL.md file defines the agent's identity, communication style, and behavioral rules. The agent is initialized once (lazy, thread-safe singleton) and reused across all `/ask`, voice, and background calls.

## Session and History Management

- **Session ID**: UUID4 shortened to 12 chars, set at bot startup
- **Conversation History**: Global list of `{role, content}` dicts, appended by voice, `/ask`, and message routing
- **State DB**: Optional persistence to `~/.hermes/sessions/state.db` via `hermes_state.SessionDB`
- **Handoff**: `/handoff` saves history to state.db, marks session for transfer to CLI/Telegram/etc.

## Python 3.14 Compatibility

| Issue | Solution |
|-------|----------|
| `get_event_loop()` deprecated | Use `asyncio.create_task()` and `new_event_loop()` |
| `socket.recvfrom` read-only | Use `conn.add_socket_listener()` native API |
| `tree.sync` broken on 3.14 | HTTP fallback via Discord REST API v10 |
| `import discord` required in voice_receiver | Already present at top of file |
| DAVE payload type `0x49` | Handled alongside standard `0x78` (Opus) |
