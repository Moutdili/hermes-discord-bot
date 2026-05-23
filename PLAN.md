# Plan d'Implémentation — Hermes Discord Voice Gateway Bot

> **Pour Hermes:** Utilise subagent-driven-development pour implémenter ce plan tâche par tâche.

**Goal:** Bot Discord standalone qui sert de passerelle bidirectionnelle entre Discord et l'agent Hermes, avec capture vocale Whisper, dispatch de logs multi-salons, et mécanisme « fouet » humoristique.

**Architecture:** Bot discord.py v2.x avec connexion PTY persistante à `hermes chat`. Capture audio via VoiceReceiver (adapté de l'existant Hermes) + Whisper API. Communication asynchrone complète (asyncio). État des tâches en SQLite.

**Tech Stack:** Python 3.10+, discord.py 2.x, openai (Whisper), aiosqlite, python-dotenv, ffmpeg-python, nacl, opuslib

---

## Architecture Globale

```
┌─────────────────────────────────────────────────────────┐
│  Discord                                                │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐              │
│  │ VC Audio │  │ Slash    │  │ Reactions│              │
│  │ (Opus)   │  │ Commands │  │ (🫲 whip)│              │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘              │
└───────┼──────────────┼──────────────┼───────────────────┘
        │              │              │
   ┌────▼────┐    ┌────▼────┐    ┌────▼────┐
   │VoiceRec │    │Command  │    │Whip     │
   │eiver    │    │Router   │    │Handler  │
   └────┬────┘    └────┬────┘    └────┬────┘
        │              │              │
   ┌────▼────┐    ┌────▼──────────────▼────┐
   │Whisper  │    │  HermesSession (PTY)    │
   │API STT  │    │  hermes chat interactif │
   └────┬────┘    └───────────┬────────────┘
        │                     │
   ┌────▼─────────────────────▼────┐
   │      LogDispatcher             │
   │  #logs-general | #logs-erreurs │
   │  #statut-taches                │
   └────────────────────────────────┘
```

## Flux de Données

### 1. Contrôle Vocal
```
User parle (VC) → VoiceReceiver capture Opus → Silence détecté 
→ Encode WAV → Whisper API (async) → Texte → HermesSession.send()
→ Hermes traite → Réponse → Discord channel
```

### 2. Commandes Slash
```
/ask "message" → HermesSession.send() → Hermes traite 
→ Réponse streamée → Discord (éditions successives du message)
```

### 3. Logs
```
Hermes stdout/stderr → LogParser (regex patterns) 
→ LogDispatcher → bon salon Discord selon catégorie
```

### 4. Coup de Fouet 🫲
```
Admin réagit 🫲 sur message → Vérification rôle Admin-Hermes 
→ Join VC de l'utilisateur → Play fouet.mp3 → HermesSession.send("/retry") 
→ Message confirmation dans le channel
```

---

## Tâches d'Implémentation

### Task 0: Setup du projet
- Créer `/home/mio/hermes-discord-bot/`
- Créer structure: `bot.py`, `.env.example`, `requirements.txt`, `src/`
- Installer dépendances système (FFmpeg, opus, libsodium)

### Task 1: Configuration & .env
- `src/config.py` — charger .env, valider les variables requises
- Variables: DISCORD_TOKEN, OPENAI_API_KEY, HERMES_HOME, channel IDs, WHIP_EMOJI_ID

### Task 2: HermesSession — Connexion PTY persistante
- `src/hermes_session.py` — subprocess PTY avec `hermes chat`
- File descriptor async (asyncio.StreamReader) pour lecture non-bloquante
- Queue pour les commandes entrantes
- Parsing des logs (stdout vs stderr vs réponse finale)
- Méthodes: `send_command()`, `read_response()`, `is_alive()`

### Task 3: VoiceReceiver — Capture audio Discord
- `src/voice_receiver.py` — adapté de `gateway/platforms/discord.py:VoiceReceiver`
- Capture RTP, déchiffrement NaCl/DAVE, décodage Opus → PCM
- Buffer par utilisateur, détection de silence
- Callback asyncio quand un utterance est complet

### Task 4: WhisperTranscriber — STT via OpenAI
- `src/whisper_transcriber.py` — client async OpenAI Whisper
- Conversion PCM → WAV en mémoire
- Envoi à l'API, retour du texte
- Rate limiting (max N requêtes/minute)

### Task 5: LogDispatcher — Routing multi-salons
- `src/log_dispatcher.py` — parsing des logs Hermes
- Patterns regex pour catégoriser: erreur, warning, task_status, general
- Distribution asynchrone vers les salons configurés

### Task 6: WhipHandler — Mécanique du fouet
- `src/whip_handler.py` — écoute on_raw_reaction_add
- Vérification rôle Admin-Hermes + emoji custom
- Join VC, play audio, send /retry à Hermes

### Task 7: SlashCommandRouter — Commandes Discord → Hermes
- `src/slash_commands.py` — définition des commandes slash
- /ask, /reset, /status, /stop, /goal, /retry
- Routage vers HermesSession, réponse async avec édition progressive

### Task 8: bot.py — Point d'entrée principal
- Initialisation du Bot discord.py
- Wiring de tous les composants
- Gestion des événements (on_ready, on_message, on_reaction, on_voice_state_update)
- Graceful shutdown

### Task 9: Fichiers de déploiement
- `.env.example` avec tous les placeholders
- `requirements.txt` avec versions précises
- `deploy/hermes-bot.service` (systemd)
- Instructions d'installation complètes

---

## Fichiers à créer

```
/home/mio/hermes-discord-bot/
├── bot.py                    # Point d'entrée
├── .env.example              # Template configuration
├── requirements.txt          # Dépendances Python
├── README.md                 # Instructions
├── deploy/
│   └── hermes-bot.service    # Service systemd
├── audio/
│   └── .gitkeep              # Pour fouet.mp3
└── src/
    ├── __init__.py
    ├── config.py             # Configuration .env
    ├── hermes_session.py     # Connexion PTY à Hermes
    ├── voice_receiver.py     # Capture audio Discord
    ├── whisper_transcriber.py # STT Whisper API
    ├── log_dispatcher.py     # Dispatch multi-salons
    ├── whip_handler.py       # Mécanique fouet
    └── slash_commands.py     # Commandes slash
```
