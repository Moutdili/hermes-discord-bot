# Référence des Méthodes — Capture Audio

## VoiceReceiver

### `VoiceReceiver.__init__(voice_client, allowed_user_ids=None)`
- Reçoit un `VoiceClient` connecté
- `allowed_user_ids`: Set d'IDs autorisés (optionnel, vide = tous)

### `VoiceReceiver.start()`
```python
conn = self._vc._connection  # VoiceConnectionState interne
conn.add_socket_listener(self._on_packet)  # Enregistre le callback
self._poll_task = asyncio.create_task(self._poll_silence())  # VAD polling
```

### `conn.add_socket_listener(callback)`
- **API discord.py native** (non documentée publiquement)
- Le callback reçoit chaque paquet UDP brut (bytes)
- Plus fiable que le monkey-patch `socket.recvfrom` (impossible en Python 3.14)

## Décodage RTP

### `_decode_rtp(data: bytes) -> (ssrc, payload)`
```python
header = struct.unpack_from("!BBHII", data, 0)
ssrc = header[4]  # ⚠️ index 4, pas 3 (timestamp)
offset = 12 + (csrc_count * 4)
payload = data[offset:]
```

### Structure RTP (RFC 3550)
```
Byte 0:    V(2) P(1) X(1) CC(4)
Byte 1:    M(1) PT(7)
Byte 2-3:  Sequence Number
Byte 4-7:  Timestamp
Byte 8-11: SSRC (Synchronization Source)
Byte 12+:  CSRC list + Extension + Payload
```

## Décryptage

### `_decrypt(payload: bytes) -> bytes`
- **NaCl:** XOR avec `secret_key` (32 octets) sur le header RTP non chiffré
- **DAVE:** Déchiffrement E2EE via session MLS
- Retourne le flux Opus brut

## Décodage Opus

### `_decode_opus(ssrc: int, data: bytes) -> bytes`
```python
decoder = opuslib.Decoder(48000, 2)  # 48kHz stéréo
pcm = decoder.decode(data, 960)      # 960 échantillons = 20ms
```
- Crée un décodeur par SSRC
- Output: PCM 16-bit signed integer, 48kHz, 2 canaux
- Taille trame: 960 échantillons × 2 canaux × 2 octets = 3840 bytes

## VAD (Voice Activity Detection)

### `_compute_rms(pcm_data: bytes, tail_ms=40) -> float`
```python
samples = array.array('h', pcm_data[-tail_samples:])
rms = math.sqrt(sum(s*s for s in samples) / len(samples))
```
- Prend les 40ms de queue du buffer
- Convertit en signed short (`array('h')`)
- Calcule RMS (Root Mean Square)

### `_poll_silence()`
- Machine à 3 états par utilisateur:
  - `NOT_SPEAKING` (RMS < 150)
  - `SPEAKING` (RMS ≥ 150)
  - `TRAILING_SILENCE` (RMS < 150 après avoir parlé)
- Transition TRAILING → FLUSH après 1.5s de silence
- Poll toutes les 100ms

### `_flush_utterance(user_id, buffer)`
- Convertit le buffer PCM en WAV
- Appelle `on_utterance_callback(user_id, wav_data, duration)`

## WhisperTranscriber

### `transcribe(pcm_data: bytes, user_id: int) -> str`
```python
wav = self._pcm_to_wav(pcm_data)
response = await openai.Audio.transcribe(model="whisper-1", file=wav)
return response.text
```
- PCM 48kHz stéréo → WAV 16kHz mono
- Appel API OpenAI Whisper
- Retourne le texte transcrit
