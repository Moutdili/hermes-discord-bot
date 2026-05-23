# Hermes Discord Bot — Documentation (Legacy)

> **For the current architecture and project structure, see [ARCHITECTURE.md](ARCHITECTURE.md).**
> This document is retained for historical reference.

## Roundmap du projet

```
hermes-discord-bot/                  # Racine du projet
├── main.py                          # Point d'entrée (actif) — AIAgent + Tree + Voice
├── bot.py                           # Version précédente (archivée)
├── requirements.txt                 # Dépendances Python
├── .env / .env.example              # Configuration (tokens, IDs)
├── PLAN.md / PLAN_REFONTE.md        # Plans d'implémentation
├── README.md                        # Ce fichier
├── deploy/
│   └── hermes-bot.service           # Service systemd
├── audio/
│   ├── fouet.mp3                    # Son Funny Whip (60KB)
│   └── goal.mp3                     # Son TikTok Jamal (227KB)
└── src/                             # Modules
    ├── __init__.py                  # Package marker
    ├── config.py                    # Validation du .env
    ├── hermes_session.py            # Session Hermes (PTY, archivé)
    ├── voice_receiver.py            # Capture audio Discord (RTP + Opus + VAD)
    ├── whisper_transcriber.py       # STT via OpenAI Whisper API
    ├── slash_commands.py            # Commandes slash (archivé)
    ├── log_dispatcher.py            # Dispatch logs vers salons Discord
    └── whip_handler.py              # Mécanique du fouet (réaction emoji)
```

## Fichiers (3309 lignes total)

| Fichier | Lignes | Rôle | Status |
|---|---|---|---|
| `main.py` | 209 | Point d'entrée actif | ✅ Actif |
| `bot.py` | 490 | Version précédente | Archivé |
| `src/voice_receiver.py` | 508 | Capture audio + VAD | ✅ Actif |
| `src/hermes_session.py` | 423 | Ancienne session PTY | Archivé |
| `src/log_dispatcher.py` | 392 | Dispatch logs | En attente |
| `src/whip_handler.py` | 337 | Coup de fouet | En attente |
| `src/whisper_transcriber.py` | 197 | OpenAI Whisper | ✅ Actif |
| `src/config.py` | 195 | Validation config | Archivé |
| `src/slash_commands.py` | 193 | Commandes slash | Archivé |
| `src/__init__.py` | 9 | Package | ✅ Actif |

## Dépendances

| Librairie | Version | Usage |
|---|---|---|
| `discord.py` | 2.7.1 | Connexion Discord, gateway, voice |
| `PyNaCl` | 1.5+ | Décryptage RTP voix Discord |
| `opuslib` | — | Décodage Opus → PCM |
| `openai` | 2.37+ | Whisper STT |
| `aiohttp` | — | Requêtes HTTP async |
| `requests` | — | API Discord REST |
| `yaml` | — | Lecture config Hermes |

## Système

| Composant | Détail |
|---|---|
| OS | Fedora 44 |
| Python | 3.14.4 |
| Hermes Agent | v0.14.0 |
| Modèle IA | deepseek-v4-flash |
| Provider | DeepSeek API |
| FFmpeg | Conversion/mix audio |
