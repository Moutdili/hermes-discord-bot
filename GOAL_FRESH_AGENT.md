# GOAL pour Agent Frais — Hermes Discord Bot

## Contexte
Projet: Bot Discord pour contrôler l'agent Hermes. Code à ~/hermes-discord-bot/main.py.
VPS: ssh mio@100.76.54.29 (pass: 246069, alias fhp)
Bot: hermes-whip#8418, app ID 1506856483793666170
Guild: WhipHermes (1506855794476453898)

## Ce qui marche
- /ask via AIAgent direct (deepseek-v4-flash, reasoning minimal)
- /join, /leave, /whip (sons fouet.mp3 + goal.mp3), /kill, /stat
- 40+ commandes Hermes via tree.command()
- VoiceReceiver natif du Gateway Hermes (extrait dans src/voice_receiver.py)
- AEAD decrypt (nacl.secret.Aead) — PAS SecretBox
- DAVE E2EE actif
- NAT hole-punching
- Paquets audio reçus (1729 confirmés)

## Le bug restant (PRIORITÉ #1)
L'infrastructure audio complète fonctionne MAIS `on_utterance` n'est jamais déclenché.
Cause: Discord envoie des trames silence continues → `_last_packet_time` jamais expiré → pas de flush.

**Solution à implémenter:** Dans `_on_packet`, après avoir bufferizé le PCM, déclencher un flush toutes les 3 secondes d'audio accumulé (576000 bytes à 48kHz stereo 16-bit).

## Pipeline complet
_on_packet → RTP decode (SSRC=header[4]) → AEAD decrypt → Opus decode → buffer → flush every 3s → on_utterance → Whisper API → AIAgent → réponse Discord

## Fichiers clés
- main.py (209 lignes): point d'entrée, commands.Bot, tree
- src/voice_receiver.py: Gateway VoiceReceiver extrait + timed flush
- src/holepunch.py: NAT hole-punching + UDP reader
- src/whisper_transcriber.py: OpenAI Whisper STT
- docs/: 13 fichiers de documentation

## Commandes de lancement
```bash
ssh fhp
cd ~/hermes-discord-bot && source .venv/bin/activate
pkill -f main.py; sleep 2
python3 -u main.py > /tmp/hermes-main.log 2>&1 &
```

## Logs
`tail -f /tmp/hermes-main.log` — chercher "VOICE:" pour confirmer le pipeline complet.

## IDs channels logs
- Général: 1506864461221200043
- Erreurs: 1506864397585223750
- Tâches: 1506864342522396812
