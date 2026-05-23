# Documentation du Pipeline Audio (Legacy)

> **For the current, detailed voice pipeline documentation, see [VOICE_PIPELINE.md](VOICE_PIPELINE.md).**
> This document is retained for historical reference.

## Chaîne complète

```
Micro Discord
  → Opus encoding (Discord)
    → UDP RTP packets
      → conn.add_socket_listener (discord.py natif)
        → _on_packet(data: bytes)
          → _decode_rtp() → SSRC + payload
          → _decrypt() → NaCl/DAVE → plain Opus
          → _decode_opus() → PCM 48kHz stereo 16-bit
            → _buffers[0].extend(pcm)
              → _poll_silence() [100ms]
                → _compute_rms(buffer[-40ms])
                  → RMS ≥ 150? → SPEAKING
                  → RMS < 150? → TRAILING_SILENCE
                    → 1.5s silence? → FLUSH
                      → _flush_utterance(buffer)
                        → on_utterance(pcm_data, duration)
                          → Whisper API → texte
                            → AIAgent.run_conversation()
                              → réponse Discord
```

## Formats Audio

| Étape | Format |
|---|---|
| Discord | Opus ~64kbps mono |
| UDP/RTP | Paquets chiffrés NaCl |
| Après décryptage | Opus brut |
| Après décodage | PCM 48kHz stéréo 16-bit |
| Whisper | WAV 16kHz mono 16-bit |

## Problèmes Connus

### 1. SSRC instable
**Cause:** `header[3]` = timestamp, pas SSRC
**Fix:** `ssrc = header[4]`

### 2. Recvfrom read-only (Python 3.14)
**Cause:** `socket.recvfrom` est en lecture seule
**Fix:** `conn.add_socket_listener()` natif

### 3. user_id = None
**Cause:** Speaking hook (op 5) non installé
**Fix:** Buffer unique `_buffers[0]`, pas de filtrage par user

### 4. VAD polling ne démarre pas
**Cause:** `get_event_loop()` → RuntimeError
**Fix:** `asyncio.create_task()` natif

## Dépendances Audio

- **opuslib**: Décodage Opus → PCM. Bibliothèque Python wrapper autour de libopus.
- **PyNaCl**: Décryptage NaCl. Implémentation Python de libsodium.
- **FFmpeg**: Conversion/mix audio pour `/whip`. Utilisé en CLI.

## Whisper API

- **Endpoint:** `https://api.openai.com/v1/audio/transcriptions`
- **Modèle:** `whisper-1`
- **Format:** Multipart form data avec fichier WAV
- **Coût:** $0.006/minute
- **Limite:** 25MB par fichier
