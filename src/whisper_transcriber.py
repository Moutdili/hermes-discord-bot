"""
Transcription audio via l'API OpenAI Whisper.

Convertit les flux PCM bruts en WAV, les envoie à l'API Whisper
de manière asynchrone, et retourne le texte transcrit.

Gère le rate-limiting et les erreurs réseau avec retry.
"""

import asyncio
import io
import logging
import struct
import time
import wave
from typing import Optional

from openai import AsyncOpenAI

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

SAMPLE_RATE = 48000      # Taux natif Discord
CHANNELS = 2             # Stéréo Discord
SAMPLE_WIDTH = 2         # PCM 16-bit
WHISPER_SAMPLE_RATE = 16000  # Whisper attend du 16kHz mono

# Rate limiting
MAX_CONCURRENT_CALLS = 3
MIN_INTERVAL_BETWEEN_CALLS = 0.5  # secondes


# ---------------------------------------------------------------------------
# WhisperTranscriber
# ---------------------------------------------------------------------------

class WhisperTranscriber:
    """Client asynchrone pour l'API Whisper d'OpenAI.

    Utilisation ::

        transcriber = WhisperTranscriber(api_key="sk-...")
        text = await transcriber.transcribe(pcm_data, user_id=123)
    """

    def __init__(self, api_key: str, model: str = "whisper-1",
                 max_concurrent: int = MAX_CONCURRENT_CALLS):
        """
        Args:
            api_key: Clé API OpenAI
            model: Modèle Whisper (whisper-1, whisper-1-mini)
            max_concurrent: Nombre max d'appels simultanés
        """
        self._client = AsyncOpenAI(api_key=api_key)
        self._model = model
        self._semaphore = asyncio.Semaphore(max_concurrent)
        self._last_call_time = 0.0

        # Stats
        self._call_count: int = 0
        self._error_count: int = 0
        self._total_duration: float = 0.0

    async def transcribe(self, pcm_data: bytes, user_id: int = 0) -> Optional[str]:
        """Transcrit un flux audio PCM en texte.

        Args:
            pcm_data: Données PCM 16-bit stéréo 48kHz (format Discord natif)
            user_id: ID de l'utilisateur (pour les logs)

        Returns:
            Texte transcrit, ou None en cas d'échec
        """
        if not pcm_data or len(pcm_data) < 1600:  # < 10ms à 48kHz stéréo → trop court
            return None

        # Rate limiting
        async with self._semaphore:
            await self._rate_limit()

            # Convertir PCM → WAV 16kHz mono (format attendu par Whisper)
            wav_data = self._pcm_to_wav(pcm_data)
            if wav_data is None:
                return None

            duration = len(pcm_data) / (SAMPLE_RATE * CHANNELS * SAMPLE_WIDTH)
            logger.debug("🎤 Transcription — user %s — %.1fs — %s octets",
                        user_id, duration, len(wav_data))

            # Appel à l'API Whisper avec retry
            for attempt in range(3):
                try:
                    self._call_count += 1
                    start = time.monotonic()

                    response = await self._client.audio.transcriptions.create(
                        model=self._model,
                        file=("utterance.wav", wav_data, "audio/wav"),
                        language="fr",         # Détection auto, mais on suggère le français
                        response_format="text",
                        temperature=0.0,       # Pas de créativité en STT
                    )

                    elapsed = time.monotonic() - start
                    self._total_duration += duration

                    text = response.strip() if isinstance(response, str) else str(response).strip()

                    if text:
                        logger.info("📝 [user %s] %.1fs → « %s » (Whisper en %.2fs)",
                                    user_id, duration, text, elapsed)
                        return text
                    else:
                        logger.debug("📝 [user %s] Whisper n'a rien transcrit (silence probable)", user_id)
                        return None

                except Exception as e:
                    self._error_count += 1
                    if attempt < 2:
                        print(f"[Whisper] err attempt {attempt+1}: {e}", flush=True)
                        wait = (attempt + 1) * 1.5
                        logger.warning("⚠️  Whisper erreur (tentative %s/3) : %s — retry dans %.1fs",
                                     attempt + 1, e, wait)
                        await asyncio.sleep(wait)
                    else:
                        logger.error("❌ Whisper échec après 3 tentatives pour user %s : %s",
                                   user_id, e)
                        return None

    async def _rate_limit(self):
        """Applique un délai minimum entre les appels pour éviter le rate-limiting."""
        now = time.time()
        elapsed = now - self._last_call_time
        if elapsed < MIN_INTERVAL_BETWEEN_CALLS:
            await asyncio.sleep(MIN_INTERVAL_BETWEEN_CALLS - elapsed)
        self._last_call_time = time.time()

    # ------------------------------------------------------------------
    # Conversion PCM → WAV
    # ------------------------------------------------------------------

    def _pcm_to_wav(self, pcm_data: bytes) -> Optional[bytes]:
        """Convertit PCM 48kHz stéréo → WAV 16kHz mono.

        Args:
            pcm_data: Données PCM 16-bit stéréo 48kHz

        Returns:
            Données WAV en bytes, ou None si erreur
        """
        try:
            # Étape 1: Décoder PCM stéréo → échantillons individuels
            samples = struct.unpack(f"<{len(pcm_data) // 2}h", pcm_data)

            # Étape 2: Stéréo → mono (moyenne des canaux)
            mono_samples = []
            for i in range(0, len(samples), 2):
                if i + 1 < len(samples):
                    mono = (samples[i] + samples[i + 1]) // 2
                else:
                    mono = samples[i]
                mono_samples.append(mono)

            # Étape 3: 48kHz → 16kHz (décimation simple x3)
            # On garde 1 échantillon sur 3
            decimated = mono_samples[::3]

            # Étape 4: Écrire le WAV
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(SAMPLE_WIDTH)
                wf.setframerate(WHISPER_SAMPLE_RATE)
                wf.writeframes(struct.pack(f"<{len(decimated)}h", *decimated))

            return buffer.getvalue()

        except Exception as e:
            logger.error("❌ Erreur conversion PCM→WAV : %s", e)
            return None

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    @property
    def stats(self) -> dict:
        """Statistiques de transcription."""
        return {
            "calls": self._call_count,
            "errors": self._error_count,
            "total_audio_duration": f"{self._total_duration:.1f}s",
            "error_rate": f"{self._error_count / max(self._call_count, 1) * 100:.1f}%",
        }
