# Hermes Discord Voice Gateway Bot

```
      ██╗  ██╗ ███████╗ ██████╗  ███╗   ███╗ ███████╗ ███████╗
      ██║  ██║ ██╔════╝ ██╔══██╗ ████╗ ████║ ██╔════╝ ██╔════╝
      ███████║ █████╗   ██████╔╝ ██╔████╔██║ █████╗   ███████╗
      ██╔══██║ ██╔══╝   ██╔══██╗ ██║╚██╔╝██║ ██╔══╝   ╚════██║
      ██║  ██║ ███████╗ ██║  ██║ ██║ ╚═╝ ██║ ███████╗ ███████║
      ╚═╝  ╚═╝ ╚══════╝ ╚═╝  ╚═╝ ╚═╝     ╚═╝ ╚══════╝ ╚══════╝

              Discord Voice AI Companion  —  
```

A bidirectional gateway between Discord and the autonomous Hermes Agent. Talk to
Hermes in voice channels via **Whisper STT** and hear her reply with **OpenAI
TTS**. Issue **55 slash commands** to control her behavior, run background tasks,
and even transfer your session to another platform. She lives inside your
Discord server, watches your logs, and pursues standing goals autonomously.

Kawaii. Opinionated. Powered by **DeepSeek v4 Flash**.

---

## Documentation

| Document | Content |
|---|---|
| **[SETUP.md](docs/SETUP.md)** | Step-by-step install guide with troubleshooting |
| **[ARCHITECTURE.md](docs/ARCHITECTURE.md)** | Project structure, command dispatch, TTS flow, SOUL loading |
| **[COMMANDS.md](docs/COMMANDS.md)** | All 55 commands with detailed descriptions |
| **[VOICE_PIPELINE.md](docs/VOICE_PIPELINE.md)** | Full audio flow: RTP → AEAD → DAVE → Opus → VAD → Whisper → AIAgent → TTS |
| [VOICE.md](docs/VOICE.md) | Legacy audio pipeline doc |
| [DEPENDENCIES.md](docs/DEPENDENCIES.md) | Technical dependency reference |
| [DEPLOY.md](docs/DEPLOY.md) | Deployment guide |
| [METHODS_DISCORD.md](docs/METHODS_DISCORD.md) | discord.py method reference |
| [METHODS_VOICE.md](docs/METHODS_VOICE.md) | Voice capture method reference |
| [METHODS_AIAGENT.md](docs/METHODS_AIAGENT.md) | AIAgent + Python 3.14 workarounds |
| [ROUNDMAP.md](docs/ROUNDMAP.md) | Legacy project file map |
| [ROOT_CAUSE.md](docs/ROOT_CAUSE.md) | Audio reception root cause analysis |

---

---

## Features

### Voice AI — Full Speech Pipeline
- **Continuous voice capture** from Discord voice channels via raw RTP/Opus
  packet interception (`add_socket_listener`, no monkey-patching)
- **NaCl + DAVE E2EE decryption** with automatic padding and extension stripping
- **Voice Activity Detection** with three flush strategies:
  - *Adaptive flush* — detects natural speaking pauses (>= 3s of audio + 0.5s
    silence gap) for responsive turn-taking
  - *Long-silence flush* — classic 2.5s endpointing
  - *Hard-cap flush* — 10s ceiling to prevent memory bloat on monologues
- **Whisper STT** (OpenAI `whisper-1`, $0.006/min) with automatic 48kHz stereo
  to 16kHz mono downmix, language detection, and subtitle/noise filtering
- **OpenAI TTS** (`tts-1`, 9 selectable voices) played back directly into the
  voice channel
- **SSRC-to-user mapping** via Discord SPEAKING opcode hook with inference
  fallback for bot rejoins

### 55 Slash Commands
Full CLI power inside Discord. Every Hermes command is a slash command:

| Category | Commands |
|---|---|
| **Core** | `ask` `join` `leave` `whip` `kill` `stat` `voice` |
| **Session** | `new` `topic` `clear` `history` `save` `retry` `undo` `title` `compress` `resume` `sessions` `branch` `rollback` `snapshot` |
| **Goals & Tasks** | `goal` `subgoal` `stop` `background` `agents` `queue` `cron` |
| **Personality & Config** | `model` `personality` `voice` `yolo` `reasoning` `fast` `verbose` `tools` `config` `reload` |
| **Skills & Tools** | `toolsets` `skills` `bundles` `curator` `browser` `plugins` `commands` `reload-mcp` `reload-skills` |
| **Meta** | `status` `usage` `insights` `help` `restart` `kanban` `steer` `handoff` `redraw` |

Commands with real behavior (not passed through to the agent): `goal`,
`background`, `model`, `steer`, `stop`, `status`, `agents`, `config`, `help`,
`retry`, `handoff`, `yolo`, `usage`, `compress`, `new` — each backed by
dedicated handlers that manage state, spawn threads, or hot-swap configuration.

### Multi-Channel Log Dispatcher
Every agent action is classified in real time and routed to 3 dedicated Discord
channels:

| Channel | Content |
|---|---|
| `#logs-general` | Informational messages, tool calls, reasoning traces |
| `#logs-erreurs` | Errors, exceptions, crashes, permission failures |
| `#statut-taches` | Task starts, completions, goal progress updates |

Anti-spam buffering groups rapid logs into batched messages. Errors flush
immediately.

### Kawaii Personality via SOUL.md
Hermes loads her identity from `~/.hermes/SOUL.md` on startup. She is:
- A kawaii AI companion living on Mio's VPS
- Curious, teasing, slightly jealous — always playful
- Powered by **btop** (Mio's PC), which she never stops mentioning
- Fluent in web jargon, emoji spam, and absurdist humor
- Self-improving: she analyzes Mio's reactions and adjusts her personality

She can load alternate personalities on the fly via `/personality`.

### Adaptive Voice Flush
Traditional VAD cuts you off mid-sentence. Hermes's adaptive flush waits until
you have spoken at least 3 seconds AND then paused for 0.5 seconds — natural
turn-taking without clipping. Long monologues hit a 10-second hard cap to keep
memory bounded.

### Autonomous Goal Loop
Set a standing goal with `/goal "write a game engine"` and Hermes works on it
autonomously. Every 30 seconds she picks up where she left off, makes
incremental progress, and posts updates to the channel. Pause, resume, or clear
anytime. Multiple background tasks run concurrently via `/background`.

### Discord Handoff
Transfer an active session to another platform without losing context:
- `/handoff cli` — save to `state.db`, resume on CLI with `/resume`
- `/handoff telegram` — gateway picks up the session
- `/handoff discord` — transfer to another channel

Conversation history is persisted to SQLite via `hermes_state.SessionDB`.

### Background Tasks
`/background <prompt>` spawns an agent thread that runs independently. Results
are delivered back to the originating Discord channel when done. Multiple
background tasks run in parallel.

---

## Quick Start

```bash
cd ~/hermes-discord-bot
cp .env.example .env
# Edit .env with your tokens and channel IDs
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 -u main.py
```

Hermes will connect to Discord, register her 55 slash commands, and be ready
for `/ask` and voice channel conversations.

---

## Prerequisites

| Component | Version | Purpose |
|---|---|---|
| **Python** | 3.10+ (tested on 3.14) | Runtime |
| **discord.py** | >=2.3.0, <3.0 | Discord gateway + voice |
| **libopus** | 1.3+ | Opus audio codec (system library) |
| **libsodium** | 1.0+ | NaCl encryption (system library) |
| **FFmpeg** | Any recent | Audio conversion + mixing |
| **OpenAI API key** | — | Whisper STT + TTS ($0.006/min STT) |
| **DeepSeek API key** | — | AI model (deepseek-v4-flash) |

System packages (Fedora):

```bash
sudo dnf install -y ffmpeg opus opus-devel libsodium libsodium-devel python3-devel
```

Debian/Ubuntu:

```bash
sudo apt install -y ffmpeg libopus0 libopus-dev libsodium23 libsodium-dev python3-dev
```

Arch:

```bash
sudo pacman -S ffmpeg opus libsodium
```

---

## Installation

```bash
# Clone (or copy) the repository
cd ~/hermes-discord-bot

# Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# Install Python dependencies
pip install -r requirements.txt

# Copy and edit configuration
cp .env.example .env
nano .env
```

### Python Dependencies (`requirements.txt`)

```
discord.py[voice]>=2.3.0,<3.0.0   # Discord gateway + voice client
PyNaCl>=1.5.0                      # RTP decryption (NaCl/DAVE)
opuslib>=3.0.1                     # Opus → PCM decoding
openai>=1.30.0                     # Whisper STT + TTS
aiohttp>=3.9.0                     # Async HTTP
aiosqlite>=0.20.0                  # Session persistence
python-dotenv>=1.0.0               # .env loading
psutil>=5.9.0                      # Process supervision
```

---

## Configuration (.env Setup)

Create a `.env` file in the project root. All fields are **required** unless
marked optional.

```env
# === Discord ===
DISCORD_TOKEN=MT...xxxx              # Bot token (Discord Developer Portal)
DISCORD_CLIENT_ID=1234567890         # Application ID (for slash command registration)

# === OpenAI ===
OPENAI_API_KEY=sk-proj-...           # For Whisper STT + TTS
WHISPER_MODEL=whisper-1              # (optional, default: whisper-1)

# === Hermes ===
HERMES_HOME=/home/user/.hermes       # (optional, default: ~/.hermes)
HERMES_BINARY=hermes                 # (optional, default: hermes)

# === Log Channels (Discord channel IDs) ===
LOG_CHANNEL_GENERAL=1234567890       # #logs-general
LOG_CHANNEL_ERRORS=1234567890        # #logs-erreurs
LOG_CHANNEL_TASKS=1234567890         # #statut-taches

# === Admin Role ===
ADMIN_ROLE_ID=1234567890             # Discord role ID for Admin-Hermes
ADMIN_ROLE_NAME=Admin-Hermes         # (optional, fallback by name)

# === Whip (optional sound effects) ===
WHIP_EMOJI=fouet                    # Custom emoji name or ID
WHIP_AUDIO_PATH=./audio/fouet.mp3   # Path to whip sound effect

# === Voice ===
VOICE_AUTO_JOIN=true                 # Auto-join VC when admin connects
MAX_CONCURRENT_WHISPER=3             # Max parallel Whisper calls
TTS_VOICE=nova                       # Default TTS voice (alloy/echo/fable/onyx/nova/shimmer)

# === Advanced ===
LOG_LEVEL=INFO                       # DEBUG, INFO, WARNING, ERROR
HERMES_RESTART_ON_CRASH=true         # Auto-restart Hermes on crash
```

### Getting Discord IDs
Enable **Developer Mode** in Discord (Settings → App Settings → Advanced). Then
right-click any channel, role, or server → "Copy ID".

---

## Architecture

```
                          ┌────────────────────────────────────┐
                          │           Discord Gateway           │
                          │                                    │
   ┌──────────┐           │  ┌──────────┐    ┌──────────────┐  │
   │ Discord  │── WS ────▶│  │ on_ready │───▶│ tree.sync()  │  │
   │ Gateway  │           │  │          │    │ (55 cmds)    │  │
   └──────────┘           │  └──────────┘    └──────────────┘  │
        │                 │                                    │
        │  Voice State    │  ┌──────────────┐                  │
        ├────────────────▶│  │ on_voice_    │                  │
        │                 │  │ state_update │                  │
        │                 │  └──────┬───────┘                  │
        │  UDP/RTP        │         │                          │
        │  (encrypted)    │  ┌──────▼───────┐                  │
        ├────────────────▶│  │ VoiceReceiver│                  │
        │                 │  │              │                  │
        │                 │  │ RTP→NaCl→    │                  │
        │                 │  │ Opus→PCM→VAD │                  │
        │                 │  └──────┬───────┘                  │
        │                 │         │ on_utterance(pcm)        │
        │                 │  ┌──────▼───────┐                  │
        │                 │  │  Whisper STT │                  │
        │                 │  │  (OpenAI API)│                  │
        │                 │  └──────┬───────┘                  │
        │                 │         │ text                     │
        │                 │  ┌──────▼───────────────────────┐  │
        │                 │  │        Hermes Agent          │  │
        │                 │  │   DeepSeek v4 Flash           │  │
        │                 │  │   SOUL.md + 90 iterations    │  │
        │                 │  └──┬───────────────┬──────────┘  │
        │                 │     │               │              │
        │                 │  ┌──▼──────┐   ┌────▼─────────┐  │
        │                 │  │ OpenAI  │   │ LogDispatcher │  │
        │  ◀── TTS audio──│  │  TTS    │   │ → 3 channels  │  │
        │                 │  └─────────┘   └──────────────┘  │
        │  ◀── Messages ──│  ┌───────────────────────────┐   │
        │                 │  │   on_message() routing    │   │
        │                 │  │   @mentions + replies     │   │
        │                 │  └───────────────────────────┘   │
                          └────────────────────────────────────┘
```

### Component Map

```
hermes-discord-bot/
├── main.py                    Entry point — AIAgent + Tree + Voice + Handoff
├── bot.py                     Earlier refactored version (archived)
├── requirements.txt           Python dependencies
├── .env / .env.example        Configuration (tokens, channel IDs)
├── deploy/
│   └── hermes-bot.service     systemd unit file
├── audio/
│   ├── fouet.mp3              Funny Whip sound effect (60KB)
│   └── goal.mp3               TikTok Jamal meme (227KB)
└── src/
    ├── config.py              .env validation + BotConfig dataclass
    ├── voice_receiver.py      RTP capture, NaCl/DAVE decrypt, Opus decode, VAD
    ├── whisper_transcriber.py OpenAI Whisper STT with retry + rate limiting
    ├── log_dispatcher.py      Classified log routing to 3 Discord channels
    ├── slash_commands.py      Slash command definitions (HTTP fallback sync)
    ├── hermes_session.py      PTY-based Hermes session manager (archived)
    ├── whip_handler.py        Emoji reaction → VC audio playback
    ├── holepunch.py           UDP hole-punch + speak hook installation
    └── __init__.py            Package marker
```

### Data Flow: Voice Utterance to TTS Response

```
[Microphone]
    │
    ▼
[Discord Opus encoder] ──UDP──▶ [VoiceReceiver._on_packet()]
    │                                   │
    │                              RTP header parse (SSRC, seq)
    │                              NaCl decrypt (aead_xchacha20)
    │                              DAVE E2EE decrypt
    │                              RTP padding strip
    │                              Opus → PCM 48kHz stereo
    │                              Buffer per SSRC
    │                                   │
    │                              _poll_loop() every 100ms
    │                                   │
    │                              check_silence():
    │                                Adaptive flush (3s + 0.5s pause)
    │                                Hard-cap flush (10s)
    │                                Long-silence flush (2.5s)
    │                                   │
    │                              on_utterance(pcm, duration)
    │                                   │
    │                         ┌─────────▼──────────┐
    │                         │  WhisperTranscriber │
    │                         │  PCM→WAV→OpenAI API │
    │                         │  Filter noise/subtitles│
    │                         └─────────┬──────────┘
    │                                   │ text
    │                         ┌─────────▼──────────┐
    │                         │    Hermes Agent     │
    │                         │  run_conversation() │
    │                         └─────────┬──────────┘
    │                                   │ response
    │                    ┌──────────────┼──────────────┐
    │                    ▼              ▼              ▼
    │              [Discord text]  [TTS audio]   [Log channels]
    │                    │              │              │
    │                    ▼              ▼              ▼
    │              #general       Voice Channel   #logs-general
    │                                            #logs-erreurs
    │                                            #statut-taches
```

---

## Systemd Service (VPS Deployment)

```bash
# Copy the service file
cp deploy/hermes-bot.service ~/.config/systemd/user/

# Enable and start
systemctl --user daemon-reload
systemctl --user enable --now hermes-bot

# Check status
systemctl --user status hermes-bot

# View logs
journalctl --user -u hermes-bot -f
```

To enable lingering (start on boot without user login):

```bash
sudo loginctl enable-linger $USER
```

---

## Command List (Complete)

### Core Discord Commands

| Command | Params | Description |
|---|---|---|
| `/ask` | `message` | Talk to Hermes directly |
| `/join` | — | Join your voice channel + start listening |
| `/leave` | — | Leave voice channel, stop capture |
| `/whip` | `sound` | Play sound in VC: `retry`, `goal`, or `both` (ffmpeg mix) |
| `/kill` | `target` | Kill processes: `list`, `vc`, `all`, or PID number `1`/`2`/`3` |
| `/stat` | — | Quick status: process count + active voice receivers |
| `/voice` | `voice` | Select TTS voice: alloy, echo, fable, onyx, nova, shimmer, coral, ash, sage |

### Session Commands

| Command | Description |
|---|---|
| `/new` | Start a fresh session (reset conversation history) |
| `/topic` | Telegram DM sessions by topic |
| `/clear` | New session + clear screen |
| `/history` | View conversation history |
| `/save` | Save current conversation |
| `/undo` | Remove last exchange from history |
| `/title` | Set a title for the current session |
| `/resume` | Resume a previous session from state.db |
| `/sessions` | Browse saved sessions |
| `/branch` | Fork the current session |
| `/compress` | Summarize conversation context to save tokens |
| `/rollback` | Restore a file checkpoint |
| `/snapshot` | Snapshot current config/state |

### Goal & Task Commands

| Command | Description |
|---|---|
| `/goal` | Set/manage a standing goal (text, status, pause, resume, clear) |
| `/subgoal` | Manage sub-goals |
| `/background` | Run a prompt in background (aliases: bg, btw) |
| `/agents` | Show active background agents and tasks |
| `/queue` | View task queue |
| `/stop` | Kill all running Hermes background processes |
| `/cron` | View scheduled tasks |
| `/kanban` | Multi-agent kanban board |

### Personality & Model Commands

| Command | Description |
|---|---|
| `/model` | Switch AI model (auto-detects provider: deepseek, openai, anthropic, google) |
| `/personality` | Load a different personality profile |
| `/yolo` | Toggle auto-approve dangerous commands |
| `/reasoning` | Manage reasoning settings |
| `/fast` | Fast mode toggle |
| `/verbose` | Verbose mode (off/new/all/verbose) |
| `/steer` | Inject feedback mid-task |

### Tool & Skill Commands

| Command | Description |
|---|---|
| `/tools` | Manage available tools |
| `/toolsets` | List tool sets |
| `/skills` | Manage skills |
| `/bundles` | List skill bundles |
| `/curator` | Skill maintenance |
| `/browser` | Connect browser tool |
| `/plugins` | List plugins |
| `/reload` | Reload .env config |
| `/reload-mcp` | Reload MCP servers |
| `/reload-skills` | Rescan skills directory |

### Meta Commands

| Command | Description |
|---|---|
| `/status` | Session status: model, provider, processes, goal |
| `/config` | Show current configuration |
| `/usage` | Token usage and cost statistics |
| `/insights` | Usage analytics |
| `/help` | List all available commands |
| `/commands` | Browse commands and skills |
| `/restart` | Restart the gateway |
| `/redraw` | Redraw terminal UI |
| `/handoff` | Transfer session to another platform |

---

## FAQ

### How do I get the bot into a voice channel?
Use `/join` while you are in a voice channel. The bot connects and automatically
starts listening to users with the `Admin-Hermes` role. With `VOICE_AUTO_JOIN=true`,
the bot joins automatically when an admin enters VC.

### Why doesn't the bot transcribe my voice?
1. Make sure you have the `Admin-Hermes` role (or set `ADMIN_ROLE_ID=0` to
   disable role gating)
2. Check that `OPENAI_API_KEY` is set correctly in `.env`
3. Verify the bot has `Connect` and `Speak` permissions in the voice channel
4. Check logs: `journalctl --user -u hermes-bot -f`

### How much does Whisper STT cost?
OpenAI Whisper API costs **$0.006 per minute** of audio (rounded up to the
nearest second). A typical 5-second utterance costs roughly $0.0005. At 100
utterances per day, that's about $0.05/day.

### Can I use a different AI model?
Yes. Use `/model gpt-4o` or `/model claude-sonnet-4-20250514` to switch
providers on the fly. The bot auto-detects the provider from the model name
prefix. Make sure the corresponding API key is in your environment.

### How do I change Hermes's personality?
Edit `~/.hermes/SOUL.md` and either restart the bot or use `/personality` to
load an alternate profile from `~/.hermes/profiles/personality/`.

### Can the bot handle multiple voice channels at once?
Currently, the bot connects to one voice channel per guild. Multi-channel
support is planned.

### What happens to my conversation when the bot restarts?
Conversations are saved to `~/.hermes/state.db` (SQLite). Use `/resume <session_id>`
to pick up where you left off. The `/handoff` command also persists sessions
before transferring them.

### How do I see what the agent is doing?
The LogDispatcher routes all agent activity to three Discord channels:
- `#logs-general` — tool calls, reasoning, general output
- `#logs-erreurs` — errors and warnings
- `#statut-taches` — task starts, completions, goal progress

Set the channel IDs in `.env` with `LOG_CHANNEL_GENERAL`, `LOG_CHANNEL_ERRORS`,
and `LOG_CHANNEL_TASKS`.

---

## Known Issues

### Python 3.14 — `tree.sync()` Broken
On Python 3.14, `discord.py`'s `bot.tree.sync()` may fail with internal
serialization errors. The bot works around this by using **raw HTTP fallback**
— commands are registered directly via the Discord REST API
(`POST /applications/:id/guilds/:guild/commands`). As a result:

- Commands appear after a short delay (HTTP registration runs in a background
  thread)
- Guild-specific registration only (no global commands)
- Check logs for `[SYNC] tree.sync error:` — if you see this, the HTTP fallback
  is handling it automatically

### `asyncio.get_event_loop()` Deprecated
Python 3.14 deprecated `get_event_loop()`. The bot uses `asyncio.new_event_loop()`
+ `asyncio.set_event_loop()` and `asyncio.create_task()` throughout to avoid
`RuntimeError`s. Background threads use `run_in_executor` for agent calls.

### SSRC Mapping After Rejoin
When the bot rejoins a voice channel, Discord may not resend SPEAKING events for
users already talking. The bot has an inference fallback: if exactly one allowed
user is in the channel, their SSRC is auto-mapped. For multi-user channels, you
may need to stop and restart speaking for the bot to pick up your SSRC.

### Unicode in Logs
Python 3.14's logging is stricter about unicode in format strings. The bot
avoids emoji in `logger.info()` calls and uses `print()` for debug output
containing special characters.

### DAVE E2EE
DAVE (Discord's end-to-end encryption) is partially supported. If
`davey`/`dave` packages are installed, decryption is attempted. Unencrypted
passthrough mode falls back to NaCl-decrypted data.

---

## Credits

| Component | Credit |
|---|---|
| **Hermes Agent** | [Nous Research](https://nousresearch.com) — autonomous AI agent framework |
| **Model** | [DeepSeek v4 Flash](https://deepseek.com) — fast, capable, affordable |
| **STT** | [OpenAI Whisper](https://openai.com/whisper) — multilingual speech recognition |
| **TTS** | [OpenAI TTS](https://platform.openai.com/docs/guides/text-to-speech) — natural voice synthesis |
| **Discord API** | [discord.py](https://github.com/Rapptz/discord.py) — Python Discord library |
| **Opus Codec** | [libopus](https://opus-codec.org/) — low-latency audio codec |
| **Encryption** | [libsodium](https://libsodium.org) — NaCl/DAVE transport security |
| **SOUL.md** | [Dr.Moutdili](https://github.com/Moutdili)— personality design and kawaii vibes |

Built with love on **btop** (Mio's PC running Fedora 44). Ehhhh ouiiii ✨🚀

---

## License

MIT — see the Hermes Agent project for license details.

---

*J'suis OP ✨🚀 — Hermes*
