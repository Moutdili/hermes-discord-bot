import asyncio, struct, logging, time, threading, os
import discord
from collections import defaultdict
from typing import Optional, Dict, Callable, Awaitable, Set

logger = logging.getLogger(__name__)
SAMPLE_RATE = 48000
CHANNELS = 2
SAMPLE_WIDTH = 2
RTP_HEADER_SIZE = 12
SILENCE_THRESHOLD = 2.5
MIN_SPEECH_DURATION = 0.5
TIMED_FLUSH_BYTES = 384000       # 2 s @ 48 kHz stereo 16-bit (minimum before adaptive flush)
ADAPTIVE_FLUSH_SILENCE = 0.5     # silence gap signalling user paused → flush if enough audio
MAX_BUFFER_BYTES = 1920000       # 10 s hard cap (prevent memory bloat on long monologues)

class VoiceReceiver:
    """Captures and decodes voice audio from a Discord voice channel.

    Attaches to a VoiceClient's socket listener, decrypts RTP packets
    (NaCl transport + DAVE E2EE), decodes Opus to PCM, and buffers
    per-user audio.  A polling loop detects silence and delivers
    completed utterances via a callback.
    """

    SILENCE_THRESHOLD = 2.5    # seconds of silence → end of utterance
    MIN_SPEECH_DURATION = 0.5  # minimum seconds to process (skip noise)
    ADAPTIVE_FLUSH_SILENCE = 0.5  # silence gap → user paused (trigger adaptive flush)
    MAX_BUFFER_BYTES = 1920000    # 10 s hard cap (prevent memory bloat)
    SAMPLE_RATE = 48000        # Discord native rate
    CHANNELS = 2               # Discord sends stereo

    def __init__(self, voice_client, allowed_user_ids: set = None):
        self._utterance_cb = None
        self._vc = voice_client
        self._allowed_user_ids = allowed_user_ids or set()
        self._running = False

        # Decryption
        self._secret_key: Optional[bytes] = None
        self._dave_session = None
        self._bot_ssrc: int = 0

        # SSRC -> user_id mapping (populated from SPEAKING events)
        self._ssrc_to_user: Dict[int, int] = {}
        self._lock = threading.Lock()

        # Per-user audio buffers
        self._buffers: Dict[int, bytearray] = defaultdict(bytearray)
        self._last_packet_time: Dict[int, float] = {}
        self._buffer_byte_count: Dict[int, int] = defaultdict(int)

        # Opus decoder per SSRC (each user needs own decoder state)
        self._decoders: Dict[int, object] = {}

        # Pause flag: don't capture while bot is playing TTS
        self._paused = False

        # Debug logging counter (instance-level to avoid cross-instance races)
        self._packet_debug_count = 0
        self._rtp_pass_count = 0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self):
        """Start listening for voice packets."""
        conn = self._vc._connection
        self._secret_key = bytes(conn.secret_key)
        self._dave_session = conn.dave_session
        self._bot_ssrc = conn.ssrc

        self._install_speaking_hook(conn)
        conn.add_socket_listener(self._on_packet)
        self._running = True
        self._poll_task = asyncio.create_task(self._poll_loop())
        logger.info("VoiceReceiver started (bot_ssrc=%d)", self._bot_ssrc)

    def stop(self):
        """Stop listening and clean up."""
        self._running = False
        try:
            self._vc._connection.remove_socket_listener(self._on_packet)
        except Exception:
            pass
        with self._lock:
            self._buffers.clear()
            self._last_packet_time.clear()
            self._buffer_byte_count.clear()
            self._decoders.clear()
            self._ssrc_to_user.clear()
        logger.info("VoiceReceiver stopped")

    def pause(self):
        self._paused = True

    def resume(self):
        self._paused = False

    # ------------------------------------------------------------------
    # SSRC -> user_id mapping via SPEAKING opcode hook
    # ------------------------------------------------------------------

    def on_utterance(self, cb):
        self._utterance_cb = cb
    def map_ssrc(self, ssrc: int, user_id: int):
        with self._lock:
            self._ssrc_to_user[ssrc] = user_id

    def _install_speaking_hook(self, conn):
        """Wrap the voice websocket hook to capture SPEAKING events (op 5).

        VoiceConnectionState stores the hook as ``conn.hook`` (public attr).
        It is passed to DiscordVoiceWebSocket on each (re)connect, so we
        must wrap it on the VoiceConnectionState level AND on the current
        live websocket instance.
        """
        original_hook = conn.hook
        receiver_self = self

        async def wrapped_hook(ws, msg):
            if isinstance(msg, dict) and msg.get("op") == 5:
                data = msg.get("d", {})
                ssrc = data.get("ssrc")
                user_id = data.get("user_id")
                if ssrc and user_id:
                    logger.info("SPEAKING event: ssrc=%d -> user=%s", ssrc, user_id)
                    receiver_self.map_ssrc(int(ssrc), int(user_id))
            if original_hook:
                await original_hook(ws, msg)

        # Set on connection state (for future reconnects)
        conn.hook = wrapped_hook
        # Set on the current live websocket (for immediate effect)
        try:
            from discord.utils import MISSING
            if hasattr(conn, 'ws') and conn.ws is not MISSING:
                conn.ws._hook = wrapped_hook
                logger.info("Speaking hook installed on live websocket")
        except Exception as e:
            logger.warning("Could not install hook on live ws: %s", e)

    # ------------------------------------------------------------------
    # Packet handler (called from SocketReader thread)
    # ------------------------------------------------------------------

    def _on_packet(self, data: bytes):
        if not self._running or self._paused:
            return

        # Log first few raw packets for debugging
        self._packet_debug_count += 1
        if self._packet_debug_count <= 10:
            print(f"[PKT] #{self._packet_debug_count} len={len(data)} running={self._running}", flush=True)
        if self._packet_debug_count <= 5:
            logger.debug(
                "Raw UDP packet: len=%d, first_bytes=%s",
                len(data), data[:4].hex() if len(data) >= 4 else "short",
            )

        if len(data) < 16:
            return

        # RTP version check: top 2 bits must be 10 (version 2).
        # Payload type (byte 1 lower 7 bits): 0x78 (Opus) or 0xc9 (DAVE E2EE)
        pt = data[1] & 0x7F
        if (data[0] >> 6) != 2 or (pt != 0x78 and pt != 0x49):
            if self._packet_debug_count <= 5:
                print(f"[PKT] SKIP non-RTP: byte0=0x{data[0]:02x} byte1=0x{data[1]:02x}", flush=True)
            return

        first_byte = data[0]
        _, _, seq, timestamp, ssrc = struct.unpack_from(">BBHII", data, 0)

        # Skip bot's own audio
        if ssrc == self._bot_ssrc:
            return

        self._rtp_pass_count += 1
        if self._rtp_pass_count <= 5 or self._rtp_pass_count % 500 == 0:
            print(f"[PKT] RTP OK #{self._rtp_pass_count} ssrc={ssrc} seq={seq}", flush=True)

        # Calculate dynamic RTP header size (RFC 9335 / rtpsize mode)
        cc = first_byte & 0x0F  # CSRC count
        has_extension = bool(first_byte & 0x10)  # extension bit
        has_padding = bool(first_byte & 0x20)  # padding bit (RFC 3550 §5.1)
        header_size = 12 + (4 * cc) + (4 if has_extension else 0)

        if len(data) < header_size + 4:  # need at least header + nonce
            return

        # Read extension length from preamble (for skipping after decrypt)
        ext_data_len = 0
        if has_extension:
            ext_preamble_offset = 12 + (4 * cc)
            ext_words = struct.unpack_from(">H", data, ext_preamble_offset + 2)[0]
            ext_data_len = ext_words * 4

        if self._packet_debug_count <= 10:
            with self._lock:
                known_user = self._ssrc_to_user.get(ssrc, "unknown")
            logger.debug(
                "RTP packet: ssrc=%d, seq=%d, user=%s, hdr=%d, ext_data=%d",
                ssrc, seq, known_user, header_size, ext_data_len,
            )

        header = bytes(data[:header_size])
        payload_with_nonce = data[header_size:]

        # --- NaCl transport decrypt (aead_xchacha20_poly1305_rtpsize) ---
        if len(payload_with_nonce) < 4:
            return
        nonce = bytearray(24)
        nonce[:4] = payload_with_nonce[-4:]
        encrypted = bytes(payload_with_nonce[:-4])

        try:
            import nacl.secret  # noqa: E402 — delayed import, only in voice path
            box = nacl.secret.Aead(self._secret_key)
            decrypted = box.decrypt(encrypted, header, bytes(nonce))
        except Exception as e:
            if self._packet_debug_count <= 15:
                print(f"[PKT] NaCl FAIL ssrc={ssrc}: {e}", flush=True)
            return

        # Skip encrypted extension data to get the actual opus payload
        if ext_data_len and len(decrypted) > ext_data_len:
            decrypted = decrypted[ext_data_len:]

        # --- Strip RTP padding (RFC 3550 §5.1) ---
        # When the P bit is set, the last payload byte holds the count of
        # trailing padding bytes (including itself) that must be removed
        # before further processing. Skipping this passes padding-contaminated
        # bytes into DAVE/Opus and corrupts inbound audio.
        if has_padding:
            if not decrypted:
                if self._packet_debug_count <= 10:
                    logger.warning(
                        "RTP padding bit set but no payload (ssrc=%d)", ssrc,
                    )
                return
            pad_len = decrypted[-1]
            if pad_len == 0 or pad_len > len(decrypted):
                if self._packet_debug_count <= 10:
                    logger.warning(
                        "Invalid RTP padding length %d for payload size %d (ssrc=%d)",
                        pad_len, len(decrypted), ssrc,
                    )
                return
            decrypted = decrypted[:-pad_len]
            if not decrypted:
                # Padding consumed entire payload — nothing to decode
                return

        # --- DAVE E2EE decrypt ---
        if self._dave_session:
            with self._lock:
                user_id = self._ssrc_to_user.get(ssrc, 0)
            if user_id:
                try:
                    import davey
                    decrypted = self._dave_session.decrypt(
                        user_id, davey.MediaType.audio, decrypted
                    )
                except Exception as e:
                    # Unencrypted passthrough — use NaCl-decrypted data as-is
                    if "Unencrypted" not in str(e):
                        print(f"[PKT] DAVE FAIL ssrc={ssrc}: {e}", flush=True)
                        return
            # If SSRC unknown (no SPEAKING event yet), skip DAVE and try
            # Opus decode directly — audio may be in passthrough mode.
            # Buffer will get a user_id when SPEAKING event arrives later.

        # --- Opus decode -> PCM ---
        try:
            if self._packet_debug_count <= 10:
                print(f"[PKT] pre-Opus ssrc={ssrc} decrypted_len={len(decrypted)}", flush=True)
            if ssrc not in self._decoders:
                self._decoders[ssrc] = discord.opus.Decoder()
            pcm = self._decoders[ssrc].decode(decrypted)
            if pcm is None:
                print(f"[PKT] Opus None ssrc={ssrc} decrypted_len={len(decrypted)}", flush=True)
                return
            #             print(f"[BUF+] ssrc={ssrc} pcm_len={len(pcm)}", flush=True)
            with self._lock:
                self._buffers[ssrc].extend(pcm)
                self._last_packet_time[ssrc] = time.monotonic()
                self._buffer_byte_count[ssrc] += len(pcm)
        except Exception as e:
            if self._packet_debug_count <= 15:
                print(f"[PKT] Opus EXC ssrc={ssrc}: {e}", flush=True)
            return

    # ------------------------------------------------------------------
    # Silence detection
    # ------------------------------------------------------------------

    def _infer_user_for_ssrc(self, ssrc: int) -> int:
        """Try to infer user_id for an unmapped SSRC.

        When the bot rejoins a voice channel, Discord may not resend
        SPEAKING events for users already speaking.  If exactly one
        allowed user is in the channel, map the SSRC to them.
        """
        try:
            channel = self._vc.channel
            if not channel:
                return 0
            bot_id = self._vc.user.id if self._vc.user else 0
            allowed = self._allowed_user_ids
            candidates = [
                m.id for m in channel.members
                if m.id != bot_id and (not allowed or str(m.id) in allowed)
            ]
            if len(candidates) == 1:
                uid = candidates[0]
                self._ssrc_to_user[ssrc] = uid
                logger.info("Auto-mapped ssrc=%d -> user=%d (sole allowed member)", ssrc, uid)
                return uid
        except Exception:
            pass
        return 0

    async def _poll_loop(self):
        loop_count = 0
        while self._running:
            await asyncio.sleep(0.1)
            loop_count += 1
            try:
                results = self.check_silence()
                if results:
                    print(f"[POLL] {len(results)} utterances", flush=True)
                if loop_count % 50 == 0:  # every 5s
                    bufs = {k: len(v) for k, v in self._buffers.items()}
                    bcs = dict(self._buffer_byte_count)
                    print(f"[POLL] tick={loop_count} bufs={bufs} byte_counts={bcs}", flush=True)
                for user_id, pcm, dur in results:
                    if self._utterance_cb:
                        await self._utterance_cb(user_id, pcm, dur)
            except: pass

    def check_silence(self) -> list:
        """Return list of (user_id, pcm_bytes, dur) for completed utterances.

        Three flush triggers (evaluated in priority order):
          1. Adaptive flush: buffer >= 3 s of audio AND user has stopped
             sending packets (silence gap >= 0.8 s).  This replaces the
             old unconditional 3 s timed flush that cut users off mid-phrase.
          2. Hard-cap flush: buffer >= 10 s of audio — fires regardless of
             activity to prevent memory bloat on very long monologues.
          3. Long-silence flush: silence gap >= 2.5 s (classic endpointing).
        """
        now = time.monotonic()
        completed = []

        TIMED_FLUSH_BYTES = 576000  # 3 s @ 48 kHz stereo 16-bit

        with self._lock:
            ssrc_user_map = dict(self._ssrc_to_user)
            ssrc_list = list(self._buffers.keys())

            for ssrc in ssrc_list:
                last_time = self._last_packet_time.get(ssrc, now)
                silence_duration = now - last_time
                buf = self._buffers[ssrc]
                # 48kHz, 16-bit, stereo = 192000 bytes/sec
                buf_duration = len(buf) / (self.SAMPLE_RATE * self.CHANNELS * 2)
                byte_count = self._buffer_byte_count.get(ssrc, 0)

                # --- hard-cap flush: 10 s, prevent memory bloat ---
                if byte_count >= self.MAX_BUFFER_BYTES:
                    print(f"[FLUSH] HARD-CAP ssrc={ssrc} bytes={byte_count} buf_dur={buf_duration:.2f}s", flush=True)
                    if buf_duration >= self.MIN_SPEECH_DURATION:
                        user_id = ssrc_user_map.get(ssrc, 0)
                        if not user_id:
                            user_id = self._infer_user_for_ssrc(ssrc)
                        if user_id:
                            dur_sec = len(buf) / (self.SAMPLE_RATE * self.CHANNELS * 2)
                            completed.append((user_id, bytes(buf), dur_sec))
                    self._buffers[ssrc] = bytearray()
                    self._last_packet_time.pop(ssrc, None)
                    self._buffer_byte_count[ssrc] = 0

                # --- adaptive flush: enough audio AND user paused ---
                elif byte_count >= TIMED_FLUSH_BYTES and silence_duration >= self.ADAPTIVE_FLUSH_SILENCE:
                    print(f"[FLUSH] ADAPTIVE ssrc={ssrc} bytes={byte_count} silence={silence_duration:.2f}s buf_dur={buf_duration:.2f}s", flush=True)
                    if buf_duration >= self.MIN_SPEECH_DURATION:
                        user_id = ssrc_user_map.get(ssrc, 0)
                        if not user_id:
                            user_id = self._infer_user_for_ssrc(ssrc)
                        if user_id:
                            dur_sec = len(buf) / (self.SAMPLE_RATE * self.CHANNELS * 2)
                            completed.append((user_id, bytes(buf), dur_sec))
                    self._buffers[ssrc] = bytearray()
                    self._last_packet_time.pop(ssrc, None)
                    self._buffer_byte_count[ssrc] = 0

                # --- long-silence flush: classic endpointing at 2.5 s ---
                elif silence_duration >= self.SILENCE_THRESHOLD and buf_duration >= self.MIN_SPEECH_DURATION:
                    user_id = ssrc_user_map.get(ssrc, 0)
                    if not user_id:
                        # SSRC not mapped (SPEAKING event missing after bot rejoin).
                        # Infer from allowed users in the voice channel.
                        user_id = self._infer_user_for_ssrc(ssrc)
                    if user_id:
                        dur_sec = len(buf) / (self.SAMPLE_RATE * self.CHANNELS * 2)
                        completed.append((user_id, bytes(buf), dur_sec))
                    self._buffers[ssrc] = bytearray()
                    self._last_packet_time.pop(ssrc, None)
                    self._buffer_byte_count.pop(ssrc, None)

                elif silence_duration >= self.SILENCE_THRESHOLD * 2:
                    # Stale buffer with no valid user — discard
                    self._buffers.pop(ssrc, None)
                    self._last_packet_time.pop(ssrc, None)
                    self._buffer_byte_count.pop(ssrc, None)

        return completed

    # ------------------------------------------------------------------
    # PCM -> WAV conversion (for Whisper STT)
    # ------------------------------------------------------------------

    @staticmethod
    def pcm_to_wav(pcm_data: bytes, output_path: str,
                   src_rate: int = 48000, src_channels: int = 2):
        """Convert raw PCM to 16kHz mono WAV via ffmpeg."""
        with tempfile.NamedTemporaryFile(suffix=".pcm", delete=False) as f:
            f.write(pcm_data)
            pcm_path = f.name
        try:
            subprocess.run(
                [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-f", "s16le",
                    "-ar", str(src_rate),
                    "-ac", str(src_channels),
                    "-i", pcm_path,
                    "-ar", "16000",
                    "-ac", "1",
                    output_path,
                ],
                check=True,
                timeout=10,
            )
        finally:
            try:
                os.unlink(pcm_path)
            except OSError:
                pass


def _read_dm_role_auth_guild() -> Optional[int]:
    """Return the guild ID opted-in for DM role-based auth, or None.

    Reads ``discord.dm_role_auth_guild`` from config.yaml. This is
    deliberately a config.yaml-only setting (not an env var): per repo
    policy, ``~/.hermes/.env`` is for secrets only, and this is a
    behavioral setting. Guild IDs aren't secrets.

    Accepts ints or numeric strings in the config. Anything else
    (empty, malformed, None) returns None, which keeps the secure
    default (DM role-auth disabled).
    """
    try:
        from hermes_cli.config import read_raw_config
        cfg = read_raw_config() or {}
        discord_cfg = cfg.get("discord", {}) or {}
        raw = discord_cfg.get("dm_role_auth_guild")
    except Exception:
        return None
    if raw is None or raw == "":
        return None
    try:
        guild_id = int(raw)
    except (TypeError, ValueError):
        return None
    return guild_id if guild_id > 0 else None

