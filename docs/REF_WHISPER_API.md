# OpenAI Whisper API — Référence Officielle

> Source: https://platform.openai.com/docs/guides/speech-to-text
> Récupéré le 2026-05-22

## Endpoints
- `POST /v1/audio/transcriptions` — Transcription
- `POST /v1/audio/translations` — Traduction + transcription en anglais

## Modèles disponibles
| Modèle | Usage |
|---|---|
| `whisper-1` | Original open-source (utilisé par le bot) |
| `gpt-4o-mini-transcribe` | Nouveau, plus rapide |
| `gpt-4o-transcribe` | Nouveau, meilleure qualité |
| `gpt-4o-transcribe-diarize` | Avec segmentation par locuteur |

## Formats supportés
- **Input:** mp3, mp4, mpeg, mpga, m4a, wav, webm
- **Limite:** 25 MB par fichier
- **Output whisper-1:** json, text, srt, verbose_json, vtt
- **Output gpt-4o-transcribe:** json, text (uniquement)

## Exemple d'appel (Python)
```python
from openai import OpenAI
client = OpenAI()
audio_file = open("audio.mp3", "rb")
transcription = client.audio.transcriptions.create(
    model="whisper-1",
    file=audio_file
)
print(transcription.text)
```

## Paramètres optionnels
- `prompt`: Texte guide pour améliorer la transcription
- `response_format`: json (défaut), text, srt, verbose_json, vtt
- `temperature`: 0-1 (défaut 0)
- `language`: Code ISO-639-1 (optionnel, auto-détection sinon)

## Coût
- `whisper-1`: $0.006 / minute
- `gpt-4o-mini-transcribe`: $0.003 / minute
- `gpt-4o-transcribe`: $0.006 / minute

## Dans notre implémentation
```python
# src/whisper_transcriber.py
import openai
client = openai.OpenAI(api_key=WK)
response = client.audio.transcriptions.create(
    model="whisper-1",
    file=("audio.wav", wav_data, "audio/wav")
)
return response.text
```
