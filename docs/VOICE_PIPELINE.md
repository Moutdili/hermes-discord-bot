# Voice Pipeline — Complete Audio Flow

## Overview

```
User speaks in Discord VC
        │
        ▼
  [Discord Client encodes to Opus ~64kbps, encrypts via NaCl AEAD / DAVE E2EE]
        │
        ▼
  [UDP RTP packets sent to bot]
        │
        ▼ (1) RTP PARSE ──────────────────────────────────────────
  Parse RTP header: version=2, payload type=0x78 (Opus) or 0x49 (DAVE E2EE)
  Extract: sequence, timestamp, SSRC, CSRC count, extension bit, padding bit
  Skip bot's own SSRC
        │
        ▼ (2) AEAD DECRYPT (NaCl) ─────────────────────────────────
  SecretBox → Aead (aead_xchacha20_poly1305_rtpsize)
  RTP header = AAD (additional authenticated data)
  Nonce: 24 bytes, last 4 = last 4 bytes of encrypted payload
  Decrypt payload → plaintext (still DAVE-encrypted or raw Opus)
  Strip RTP extension data and padding (RFC 3550 §5.1)
        │
        ▼ (3) DAVE E2EE DECRYPT (if active) ──────────────────────
  davey library: dave_session.decrypt(user_id, MediaType.audio, data)
  Falls back to passthrough if "Unencrypted" or SSRC not yet mapped
  Requires SPEAKING event (op 5) for SSRC→user_id mapping
        │
        ▼ (4) OPUS DECODE ────────────────────────────────────────
  discord.opus.Decoder (libopus): one decoder per SSRC
  Opus frame (20ms, 960 samples/channel) → PCM 48kHz stereo 16-bit
  Appended to per-user bytearray buffer
        │
        ▼ (5) ADAPTIVE BUFFER / SILENCE DETECTION ─────────────────
  Poll loop: every 100ms, check all SSRC buffers

  Three flush triggers (priority order):

  ┌─────────────────────────────────────────────────────────────┐
  │ TRIGGER 1: HARD-CAP FLUSH                                   │
  │ Buffer >= 10 seconds (1,920,000 bytes)                      │
  │ → Flush immediately regardless of activity                  │
  │ → Prevents memory bloat on long monologues                  │
  ├─────────────────────────────────────────────────────────────┤
  │ TRIGGER 2: ADAPTIVE FLUSH                                   │
  │ Buffer >= 3 seconds (576,000 bytes)                         │
  │ AND silence gap >= 0.5 seconds (user paused)                │
  │ → Flush on natural pause, mid-phrase safe                   │
  ├─────────────────────────────────────────────────────────────┤
  │ TRIGGER 3: LONG-SILENCE FLUSH (classic endpointing)         │
  │ Silence gap >= 2.5 seconds                                  │
  │ AND utterance >= 0.5 seconds                                │
  │ → Classic VAD endpointing                                   │
  └─────────────────────────────────────────────────────────────┘

        │
        ▼ (6) CALLBACK → on_utterance(user_id, pcm_data, duration)
        │
        ▼ (7) WHISPER STT ──────────────────────────────────────
  WhisperTranscriber.transcribe(pcm_data, user_id)
    ├── Rate limiting: semaphore (max 3 concurrent), min 0.5s between calls
    ├── PCM 48kHz stereo → WAV 16kHz mono
    │   ├── Decode samples (struct.unpack)
    │   ├── Stereo → mono (average channels)
    │   ├── 48kHz → 16kHz (keep 1/3 samples)
    │   └── Write WAV header + PCM via wave module
    ├── POST https://api.openai.com/v1/audio/transcriptions
    │   model=whisper-1, language=fr, temperature=0.0, response_format=text
    ├── 3 retries with exponential backoff (1.5s, 3s, 4.5s)
    └── Returns transcribed text or None
        │
        ▼ (8) NOISE FILTERING ──────────────────────────────────
  Reject: empty text, single punctuation
  Reject: amara.org, sous-titres, subtitles by, crédits patterns
  Fix: Emio→Mio correction
        │
        ▼ (9) AIAGENT ──────────────────────────────────────────
  Prompt format: "[Voice from {username}]: {text}"
  Added to conversation_history
  AIAgent.run_conversation() in thread via run_in_executor (timeout 300s)
  Response added to conversation_history
        │
        ▼ (10) RESPONSE DELIVERY ────────────────────────────────
  Text response posted to first available text channel
  Format: "**{username}** (voice): {text}\n>>> {response}"
        │
        ▼ (11) TTS PLAYBACK (if OPENAI_API_KEY set) ─────────────
  Strip markdown, truncate to 1000 chars
  POST https://api.openai.com/v1/audio/speech (tts-1 model)
  Save to /tmp/hermes_tts.mp3
  Play via FFmpegPCMAudio in voice channel (volume 0.8)

  VoiceReceiver pauses during TTS playback to avoid self-capture.
```

## Audio Formats at Each Stage

| Stage | Format | Details |
|-------|--------|---------|
| Discord wire | Opus ~64kbps | Encrypted NaCl AEAD |
| UDP packet | RTP + encrypted payload | RFC 3550, payload type 0x78 or 0x49 |
| After NaCl decrypt | DAVE-encrypted or raw Opus | aead_xchacha20_poly1305_rtpsize |
| After DAVE decrypt | Raw Opus frames | ~20ms per frame |
| After Opus decode | PCM 48kHz stereo 16-bit | 192,000 bytes/sec per user |
| Whisper input | WAV 16kHz mono 16-bit | Downsampled via struct unpack |
| OpenAI TTS input | Text (max 1000 chars) | Markdown stripped |
| TTS output | MP3 | Played via FFmpegPCMAudio |

## Key Constants

| Constant | Value | Description |
|----------|-------|-------------|
| SAMPLE_RATE | 48000 | Discord native rate |
| CHANNELS | 2 | Discord sends stereo |
| SAMPLE_WIDTH | 2 | 16-bit PCM |
| RTP_HEADER_SIZE | 12 | Minimum RTP header |
| SILENCE_THRESHOLD | 2.5s | Long-silence flush |
| MIN_SPEECH_DURATION | 0.5s | Minimum utterance to process |
| ADAPTIVE_FLUSH_SILENCE | 0.5s | Silence gap for adaptive flush |
| TIMED_FLUSH_BYTES | 576000 | 3s of audio for adaptive flush trigger |
| MAX_BUFFER_BYTES | 1920000 | 10s hard cap |
| WHISPER_SAMPLE_RATE | 16000 | Whisper expects 16kHz mono |
| MAX_CONCURRENT_WHISPER | 3 | Rate limiting |

## SSRC → User Mapping

SSRC (Synchronization Source) identifies individual audio streams. Mapping to Discord user IDs happens via:

1. **SPEAKING event hook (op 5)**: Wraps `conn.hook` on the VoiceConnectionState and live websocket to capture SSRC→user_id from Discord voice gateway events.

2. **Fallback inference**: If an SSRC has no mapping (bot rejoined, SPEAKING event missed), and exactly one non-bot user is in the voice channel, auto-map the SSRC to that user.

## Known Issues

| Issue | Detail |
|-------|--------|
| DAVE payload type | Discord uses `0x49` for DAVE E2EE, not just standard Opus `0x78` |
| tree.sync on Python 3.14 | May fail; HTTP fallback in `_sync_commands()` handles it |
| import discord in voice_receiver | Required for `discord.opus.Decoder`; present at top of file |
| SPEAKING events on rejoin | Discord may not resend SPEAKING events; inference fallback handles it |
| TTS self-capture | VoiceReceiver pauses during TTS playback to avoid feedback loop |
