# Commands — Hermes Discord Bot (55 commands)

## Core Interaction

| Command | Description |
|---------|-------------|
| `/ask <message>` | Send an instruction or question to Hermes via AIAgent |
| `/retry` | Retry the last agent operation with a continuation prompt |
| `/background <text>` | Run a prompt in a background agent thread. Result delivered to same channel when done. Aliases: bg, btw |
| `/steer <text>` | Inject a feedback message mid-task for the agent to consider |

## Voice & Audio

| Command | Description |
|---------|-------------|
| `/join` | Join your voice channel and start listening for speech |
| `/leave` | Disconnect from voice channel, stop all voice receivers |
| `/whip <sound>` | Play audio in voice channel: `retry` (fouet.mp3), `goal` (goal.mp3), or `both` (mixed) |
| `/voice <voice>` | Select TTS voice. Available: alloy, echo, fable, onyx, nova, shimmer, coral, ash, sage. Omit argument to list. |

## Session Management

| Command | Description |
|---------|-------------|
| `/new` | Reset session: new session ID, clear conversation history. Alias: reset |
| `/clear` | New session + clear screen equivalent |
| `/history` | Show conversation history |
| `/save` | Save conversation to state.db |
| `/title <text>` | Set a title for the current session |
| `/handoff <platform>` | Transfer session to another platform (cli, discord, telegram...). Saves to state.db. |
| `/undo` | Remove the last exchange from conversation history |
| `/compress [focus]` | Compress conversation context: summarize history into 2 messages preserving key decisions. Optional focus text. |
| `/rollback` | Restore a checkpoint file |
| `/snapshot` | Snapshot of config/state. Alias: snap |
| `/resume <id>` | Resume a previous session from state.db |
| `/sessions` | Browse available sessions |
| `/branch` | Branch the current session. Alias: fork |
| `/topic` | Sessions Telegram DM by subject |

## Goal Management

| Command | Description |
|---------|-------------|
| `/goal <text>` | Set a persistent goal and start a background goal loop (progress reported every 30s) |
| `/goal status` | Show current goal and status |
| `/goal pause` | Pause the goal loop |
| `/goal resume` | Resume the goal loop |
| `/goal clear` | Clear the goal and stop the goal loop. Also: stop, done |
| `/subgoal` | Manage sub-goals |

## Process Control

| Command | Description |
|---------|-------------|
| `/stop` | Kill all running Hermes background processes (pkill -9) |
| `/kill all` | Kill all hermes, run_agent, and simple processes |
| `/kill list` | List hermes/simple/bot processes with indices |
| `/kill <n>` | Kill process by index number |
| `/kill vc` | Kill voice/Whisper-related processes. Alias: voice |
| `/restart` | Restart the gateway |
| `/agents` | Show active background agents and tasks (ps listing). Alias: tasks |
| `/queue` | Show task queue. Alias: q |
| `/background <text>` | Run a prompt in a separate background agent thread |

## Model & Provider

| Command | Description |
|---------|-------------|
| `/model` | Show current model, provider, and base URL |
| `/model <name>` | Switch model. Auto-detects provider from prefix: gpt→openai, claude→anthropic, gemini→google, otherwise stays on current provider. |
| `/fast` | Enable fast mode |
| `/reasoning` | Manage reasoning configuration |
| `/verbose <mode>` | Set verbosity: off, new, all, verbose |

## Tools & Skills

| Command | Description |
|---------|-------------|
| `/tools` | Manage enabled tools |
| `/toolsets` | List available toolsets |
| `/skills` | Manage skills |
| `/bundles` | List bundles of skills |
| `/curator` | Skills maintenance |
| `/reload` | Reload .env configuration |
| `/reload-mcp` | Reload MCP servers |
| `/reload-skills` | Re-scan skills directory |
| `/browser` | Connect the browser tool |
| `/plugins` | List available plugins |

## Status & Info

| Command | Description |
|---------|-------------|
| `/status` | Show current session status: model, provider, process count, goal state |
| `/stat` | Quick status: process count + active voice receivers |
| `/config` | Show current configuration (model, provider, base URL) |
| `/usage` | Show token usage and cost statistics from state.db (if available) |
| `/insights` | Usage analytics |
| `/help` | Show available commands |
| `/commands` | Browse commands and skills |
| `/redraw` | Redraw the TUI |

## Automation & Multi-Agent

| Command | Description |
|---------|-------------|
| `/kanban` | Multi-agent kanban board |
| `/cron` | Scheduled tasks |

## Safety & Mode

| Command | Description |
|---------|-------------|
| `/yolo` | Toggle YOLO mode: auto-approve dangerous commands without confirmation |
| `/personality` | Change agent personality |

## Architecture Note

### Specific Implementations (real behavior, not chat-passthrough):
stop, agents, background, model, goal, steer, status, config, help, retry, handoff, yolo, usage, new, compress, kill, stat, whip, voice, ask, join, leave

### Generic (sent to AIAgent as chat instruction):
topic, clear, redraw, history, save, undo, title, branch, rollback, snapshot, queue, subgoal, resume, sessions, personality, verbose, reasoning, fast, tools, toolsets, skills, bundles, cron, curator, kanban, reload, reload-mcp, reload-skills, browser, plugins, commands, restart, insights
