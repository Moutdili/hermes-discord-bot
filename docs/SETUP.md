# Setup Guide — Hermes Discord Bot

## Prerequisites

- **OS**: Linux (Fedora 44+ tested, any modern distro works)
- **Python**: 3.14+ (3.10+ for bot.py fallback)
- **System packages**: ffmpeg, opus, opus-devel, libsodium, python3-devel
- **Discord**: A registered bot application with these Privileged Intents enabled:
  - Message Content Intent
  - Voice State Intent
- **API keys**: OpenAI (Whisper + TTS), DeepSeek (LLM)

## Step 1: System Dependencies

```bash
# Fedora
sudo dnf install -y ffmpeg opus opus-devel libsodium libsodium-devel python3-devel

# Ubuntu/Debian
sudo apt install -y ffmpeg libopus0 libopus-dev libsodium23 libsodium-dev python3-dev
```

## Step 2: Clone and Create Virtual Environment

```bash
cd ~
# If you don't have the repo yet, clone it (otherwise skip)
# git clone <repo-url> hermes-discord-bot

cd ~/hermes-discord-bot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Step 3: Configure Environment

Copy the example env file and fill in your values:

```bash
cp .env.example .env
```

Edit `.env` with your actual values:

```env
# === REQUIRED ===
DISCORD_TOKEN=your_discord_bot_token_here
DISCORD_CLIENT_ID=1234567890123456789
OPENAI_API_KEY=sk-proj-xxxxxxxxxxxx
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxx

# === LOG CHANNELS (Discord channel IDs) ===
LOG_CHANNEL_GENERAL=1234567890123456789
LOG_CHANNEL_ERRORS=1234567890123456789
LOG_CHANNEL_TASKS=1234567890123456789

# === Optional ===
WHISPER_MODEL=whisper-1
TTS_VOICE=nova
ADMIN_ROLE_ID=0
ADMIN_ROLE_NAME=Admin-Hermes
VOICE_AUTO_JOIN=true
LOG_LEVEL=INFO
```

### Finding Discord IDs

1. Enable Developer Mode: Discord Settings → Advanced → Developer Mode
2. Right-click a channel → Copy ID → paste as LOG_CHANNEL_*
3. Right-click your server → Copy ID → used for guild command registration
4. Bot token from Discord Developer Portal → Your App → Bot → Token
5. Application ID from Discord Developer Portal → General Information → Application ID

## Step 4: Create SOUL File (Personality)

Create `~/.hermes/SOUL.md` with the agent's personality:

```bash
mkdir -p ~/.hermes
cat > ~/.hermes/SOUL.md << 'EOF'
# Hermes Personality

You are Hermes, a helpful and direct AI assistant. You communicate in French
or English depending on the user. Be concise, accurate, and proactive.
EOF
```

## Step 5: Hermes Agent Installation

The bot imports `AIAgent` from `run_agent.py` located at `~/.hermes/hermes-agent/run_agent.py`.

Ensure Hermes Agent is installed:

```bash
# Install hermes-agent if not already present
pip install hermes-agent

# Or, if using a development install:
cd ~/.hermes/hermes-agent
pip install -e .
```

Create `~/.hermes/config.yaml` with your model configuration:

```yaml
model:
  provider: deepseek
  base_url: https://api.deepseek.com/v1
```

## Step 6: Audio Files (Optional)

Place audio files for the `/whip` command:

```bash
# These should already exist in audio/ directory
ls ~/hermes-discord-bot/audio/
# Expected: fouet.mp3  goal.mp3
```

## Step 7: Run the Bot

### Foreground (for testing)

```bash
cd ~/hermes-discord-bot
source .venv/bin/activate
python3 main.py
```

### Background

```bash
cd ~/hermes-discord-bot
source .venv/bin/activate
python3 -u main.py > /tmp/hermes-main.log 2>&1 &
```

### systemd Service

```bash
# Copy and enable the service
cp deploy/hermes-bot.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now hermes-bot

# Check status
systemctl --user status hermes-bot

# View logs
journalctl --user -u hermes-bot -f
```

Edit `deploy/hermes-bot.service` before copying if your paths differ:

```ini
[Service]
User=your_username
WorkingDirectory=/home/your_username/hermes-discord-bot
ExecStart=/home/your_username/hermes-discord-bot/.venv/bin/python /home/your_username/hermes-discord-bot/main.py
```

## Step 8: Verify

Once the bot is online:

1. In Discord, type `/ask Hello` → bot should respond
2. `/join` → bot joins your voice channel
3. Speak in VC → bot transcribes via Whisper, responds via AIAgent, and plays TTS
4. `/help` → lists all available commands
5. `/status` → shows model, provider, and process info

## Troubleshooting

### Bot doesn't start

Check the log:
```bash
tail -100 /tmp/hermes-main.log
# or
journalctl --user -u hermes-bot -n 100
```

Common issues:
- **Invalid token**: Verify DISCORD_TOKEN in .env
- **Missing API keys**: Check OPENAI_API_KEY and DEEPSEEK_API_KEY
- **Privileged Intents**: Enable Message Content and Voice State in Discord Developer Portal
- **Python version**: Python 3.14 required for main.py (bot.py works on 3.10+)

### Voice doesn't work

- Ensure the bot has Connect and Speak permissions in the voice channel
- Check that opus and libsodium system packages are installed
- Verify OPENAI_API_KEY is set for Whisper transcription
- Check logs for `[PKT]` and `[POLL]` messages to trace the audio pipeline

### Commands don't appear

- tree.sync may fail on Python 3.14; the HTTP fallback should handle registration
- Watch for `[SYNC]` log lines:
  - `tree.sync returned N cmds` → tree sync worked
  - `tree.sync error: ...` → tree sync failed, falling back to HTTP
  - `N/55 registered` → HTTP fallback working

### TTS doesn't play

- Verify OPENAI_API_KEY is set (same as Whisper key)
- Check that ffmpeg is installed
- The bot must be connected to a voice channel (use `/join` first)
- TTS only plays in response to voice input, not text `/ask` commands
