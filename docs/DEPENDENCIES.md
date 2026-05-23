# Dépendances Techniques — Référence

## discord.py 2.7.1
- **Site:** https://discordpy.readthedocs.io/
- **VoiceClient:** Gère la connexion vocale Discord (UDP + WebSocket)
- **VoiceConnectionState:** Interne, expose `add_socket_listener()`, `secret_key`, `ssrc`
- **Intents:** `message_content`, `voice_states` requis pour la capture audio
- **Python 3.14:** Compatible avec adaptations (pas de `get_event_loop`, pas de `recvfrom`)

## Opus Codec
- **Bibliothèque:** libopus 1.3+
- **Wrapper Python:** `opuslib` (pip install)
- **Spécifications:**
  - Fréquence: 48kHz
  - Canaux: 2 (stéréo)
  - Trame: 20ms (960 échantillons par canal)
  - Bitrate: ~64kbps (Discord)
  - PCM output: 16-bit signed integer

## NaCl / DAVE (Chiffrement)
- **Bibliothèque:** libsodium
- **Wrapper Python:** `PyNaCl` (pip install)
- **Modes:**
  - NaCl: Secret key (XOR 32 octets)
  - DAVE: End-to-end encryption (MLS-based)
- **Secret box:** `XSalsa20-Poly1305`

## RTP (Real-time Transport Protocol)
- **RFC 3550**
- **Header structure:** V(2) P(1) X(1) CC(4) M(1) PT(7) Seq(16) TS(32) SSRC(32)
- **SSRC extraction:** `struct.unpack_from("!BBHII", data, 0)[4]`

## OpenAI Whisper API
- **Endpoint:** `POST https://api.openai.com/v1/audio/transcriptions`
- **Modèle:** `whisper-1`
- **Input:** WAV 16kHz mono 16-bit
- **Coût:** $0.006/minute
- **Limite:** 25MB
- **Langues:** Multilingue (auto-détection)

## FFmpeg
- **Usage:** Conversion PCM→WAV, mix audio (amix)
- **Commandes clés:**
  - Mix: `ffmpeg -i a.mp3 -i b.mp3 -filter_complex amix=inputs=2 -q:a 5 out.mp3`
  - PCM→WAV: `ffmpeg -f s16le -ar 48000 -ac 2 -i pipe:0 out.wav`

## DeepSeek API
- **Base URL:** `https://api.deepseek.com/v1`
- **Modèles:** `deepseek-v4-flash` (rapide, économique), `deepseek-v4-pro` (plus puissant)
- **Reasoning config:** `{'effort': 'minimal'}` pour économiser les tokens
- **SDK:** `openai` package (compatible API)

## Python 3.14 Breaking Changes

| Changement | Impact |
|---|---|
| `asyncio.get_event_loop()` deprecated | Utiliser `asyncio.create_task()` |
| `socket.recvfrom` read-only | Pas de monkey-patch possible |
| `FlowControlMixin(reader=)` removed | Plus de PTY |
| `intents.members` needs explicit approval | Utiliser `Intents.default()` |
| Unicode in logging format | Éviter emojis dans `%s` |
