# Hermes Discord Bot — Plan de Refonte

> For Hermes: implement task-by-task.

**Goal:** Bot Discord stable avec voix, 40+ commandes, sons, logs.

**Architecture:** `commands.Bot` + `bot.tree.command()` + `AIAgent` direct + `VoiceReceiver` natif.

## État des lieux

| Composant | Status |
|---|---|
| `simple.py` | Fonctionnel (commandes tree, /ask, /whip) |
| `src/voice_receiver.py` | Buggy (add_socket_listener + VAD conflits) |
| `src/whisper_transcriber.py` | OK |
| `src/log_dispatcher.py` | Non utilisé |
| Zombies | 0 (nettoyé) |

## Tâches

### Task 1: Nettoyer voice_receiver.py
- Garder add_socket_listener (fonctionnel)
- Garder VAD RMS (fonctionnel)
- Supprimer _attach_raw (crash Python 3.14)
- Ajouter fallback user_id = -ssrc
- Ajouter speaking hook pour SSRC mapping
- Single buffer (key=0) pour éviter fragmentation SSRC

### Task 2: Intégrer VoiceReceiver + Whisper dans simple.py
- /join → connect VC → start VoiceReceiver
- on_utterance → Whisper → AIAgent → réponse Discord

### Task 3: Logs live
- LogDispatcher configuré avec IDs channels
- Chaque commande → log dans #logs-general

### Task 4: Tests et stabilisation
- /join → parle → vérifier transcription
- /ask → vérifier réponse
- /whip both → vérifier sons mixés
- /kill → vérifier nettoyage
