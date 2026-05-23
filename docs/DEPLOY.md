# Guide de Déploiement

> **For the full step-by-step install guide with troubleshooting, see [SETUP.md](SETUP.md).**
> This document covers deployment-specific steps (systemd, background process management).

## Prérequis Système

```bash
# Fedora
sudo dnf install -y ffmpeg opus opus-devel libsodium libsodium-devel python3-devel
```

## Installation

```bash
cd ~/hermes-discord-bot
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Configuration

Variables dans `~/.hermes/.env`:

```env
DISCORD_BOT_TOKEN=xxx          # Token bot Discord
DEEPSEEK_API_KEY=xxx           # Clé API DeepSeek
OPENAI_API_KEY=xxx             # Clé API OpenAI (Whisper)
```

IDs dans `config.yaml` ou en dur dans `main.py`.

## Lancement

```bash
source .venv/bin/activate
python3 -u main.py > /tmp/hermes-main.log 2>&1 &
```

## Service systemd

```bash
cp deploy/hermes-bot.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now hermes-bot
```

## Commandes Discord

| Commande | Description |
|---|---|
| `/ask` | Parler à Hermes |
| `/join` | Rejoindre VC + capture audio |
| `/leave` | Quitter VC |
| `/whip` | Sons (retry/goal/both) |
| `/kill` | Gérer processus |
| `/stat` | Status |
| 35+ autres | Toutes les commandes Hermes |

## Logs

- `tail -f /tmp/hermes-main.log`
- Salons Discord: `#logs-general`, `#logs-erreurs`, `#statut-taches`
