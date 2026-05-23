"""
Session persistante avec l'agent Hermes via PTY (pseudo-terminal).

Maintient un process ``hermes chat`` interactif en arrière-plan,
permet d'envoyer des commandes et de recevoir les réponses de manière
asynchrone et non-bloquante.

Architecture :
    send_command() → PTY stdin → hermes chat → PTY stdout → read_loop()
                                                      ↓
                                              LogDispatcher (logs)
                                              ResponseQueue (réponses)
"""

import asyncio
import logging
import os
import pty
import re
import signal
import time
from pathlib import Path
from typing import Optional, Callable, Awaitable, Dict

import psutil

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constantes
# ---------------------------------------------------------------------------

# Délimiteur de réponse — inséré après chaque commande pour savoir quand
# Hermes a fini de répondre. On utilise un marqueur unique.
RESPONSE_MARKER = "___HERMES_DONE___"
RESPONSE_MARKER_CMD = f"\necho '{RESPONSE_MARKER}'\n"

# Timeout maximum pour une réponse (secondes)
DEFAULT_RESPONSE_TIMEOUT = 300  # 5 minutes pour les tâches complexes

# Patterns de logs Hermes (pour le LogDispatcher)
LOG_PATTERNS: Dict[str, re.Pattern] = {
    "error": re.compile(
        r"(?i)(error|exception|traceback|failed|crash|fatal|🚫|❌|critical)",
    ),
    "warning": re.compile(
        r"(?i)(warning|warn|deprecated|⚠️|🟡)",
    ),
    "task_start": re.compile(
        r"(?i)(starting task|task started|🚀|début|commencing|running)",
    ),
    "task_done": re.compile(
        r"(?i)(task complete|done|finished|✅|🏁|terminé|succès)",
    ),
    "tool_call": re.compile(
        r"🔧|Tool call|invoking|executing",
    ),
}


# ---------------------------------------------------------------------------
# HermesSession
# ---------------------------------------------------------------------------

class HermesSession:
    """Connexion PTY persistante à ``hermes chat``.

    Utilisation ::

        session = HermesSession(config)
        await session.start()
        response = await session.send_command("que font les logs ?")
        await session.stop()
    """

    def __init__(self, config):
        """
        Args:
            config: BotConfig depuis src.config
        """
        self.config = config
        self._process: Optional[asyncio.subprocess.Process] = None
        self._master_fd: Optional[int] = None
        self._slave_fd: Optional[int] = None
        self._reader: Optional[asyncio.StreamReader] = None
        self._writer: Optional[asyncio.StreamWriter] = None
        self._read_task: Optional[asyncio.Task] = None
        self._alive = False

        # Queue pour les réponses complètes
        self._response_queue: asyncio.Queue = asyncio.Queue()

        # Buffer pour accumuler la sortie entre deux marqueurs
        self._output_buffer: str = ""
        self._current_response_event: asyncio.Event = asyncio.Event()
        self._current_response: str = ""

        # Callbacks externes
        self._log_callbacks: list = []        # appelé avec (category, line)
        self._response_callbacks: list = []   # appelé avec (full_response)

        # Stats
        self._command_count: int = 0
        self._start_time: float = 0.0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> bool:
        """Démarre le process Hermes en mode PTY interactif.

        Returns:
            True si le démarrage a réussi.
        """
        logger.info("🚀 Démarrage de la session Hermes...")

        # Créer un pseudo-terminal
        master_fd, slave_fd = pty.openpty()
        self._master_fd = master_fd
        self._slave_fd = slave_fd

        # Préparer l'environnement
        env = os.environ.copy()
        env["HERMES_HOME"] = str(self.config.hermes_home)
        env["TERM"] = "xterm-256color"

        # Lancer hermes chat en mode interactif
        try:
            self._process = await asyncio.create_subprocess_exec(
                self.config.hermes_binary,
                "chat",
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                env=env,
                preexec_fn=os.setsid,  # Groupe de process isolé
            )
        except FileNotFoundError:
            logger.error("❌ Binaire Hermes introuvable : %s", self.config.hermes_binary)
            logger.error("   Vérifiez que 'hermes' est dans le PATH ou ajustez HERMES_BINARY")
            return False
        except Exception as e:
            logger.error("❌ Échec du lancement de Hermes : %s", e)
            return False

        # Créer les streams asyncio autour du master fd
        reader = asyncio.StreamReader()
        writer_transport, writer_protocol = await asyncio.get_event_loop().connect_write_pipe(
            lambda: asyncio.streams.FlowControlMixin(),
            os.fdopen(master_fd, "wb"),
        )
        reader_transport, reader_protocol = await asyncio.get_event_loop().connect_read_pipe(
            lambda: asyncio.streams.StreamReaderProtocol(reader),
            os.fdopen(os.dup(master_fd), "rb"),
        )

        self._reader = reader
        # Le writer écrit via le même fd (PTY bidirectionnel)
        self._writer = asyncio.StreamWriter(
            transport=writer_transport,
            protocol=writer_protocol,
            reader=reader,
            loop=asyncio.get_event_loop(),
        )

        self._alive = True
        self._start_time = time.time()

        # Démarrer la boucle de lecture
        self._read_task = asyncio.create_task(self._read_loop())

        # Attendre que Hermes soit prêt (le prompt apparaît)
        await asyncio.sleep(2.0)

        logger.info("✅ Session Hermes démarrée (PID %s)", self._process.pid)
        return True

    async def stop(self):
        """Arrête proprement le process Hermes."""
        logger.info("🛑 Arrêt de la session Hermes...")
        self._alive = False

        # Annuler la boucle de lecture
        if self._read_task and not self._read_task.done():
            self._read_task.cancel()
            try:
                await self._read_task
            except asyncio.CancelledError:
                pass

        # Envoyer /exit à Hermes
        try:
            if self._writer:
                self._writer.write(b"/exit\n")
                await self._writer.drain()
                await asyncio.sleep(0.5)
        except Exception:
            pass

        # Tuer le process s'il est encore vivant
        if self._process and self._process.returncode is None:
            try:
                os.killpg(os.getpgid(self._process.pid), signal.SIGTERM)
                await asyncio.wait_for(self._process.wait(), timeout=5.0)
            except (asyncio.TimeoutError, ProcessLookupError):
                try:
                    os.killpg(os.getpgid(self._process.pid), signal.SIGKILL)
                except ProcessLookupError:
                    pass

        # Fermer les fd
        for fd in (self._master_fd, self._slave_fd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass

        logger.info("✅ Session Hermes arrêtée")

    # ------------------------------------------------------------------
    # Envoi de commandes
    # ------------------------------------------------------------------

    async def send_command(self, command: str, timeout: float = DEFAULT_RESPONSE_TIMEOUT) -> str:
        """Envoie une commande à Hermes et attend la réponse complète.

        Args:
            command: Le texte à envoyer (sera interprété par Hermes)
            timeout: Timeout maximum en secondes

        Returns:
            La réponse complète d'Hermes (sans le marqueur)

        Raises:
            asyncio.TimeoutError: Si pas de réponse dans le délai
            RuntimeError: Si la session n'est pas active
        """
        if not self._alive:
            raise RuntimeError("Session Hermes non active")

        self._command_count += 1
        cmd_id = self._command_count

        # Réinitialiser l'event de réponse
        self._current_response_event.clear()
        self._current_response = ""

        # Injecter la commande + le marqueur
        full_input = f"{command}\n{RESPONSE_MARKER_CMD}"
        self._writer.write(full_input.encode())
        await self._writer.drain()

        logger.debug("📤 [cmd-%s] Envoyé : %s", cmd_id, command[:100])

        # Attendre la réponse
        try:
            await asyncio.wait_for(self._current_response_event.wait(), timeout=timeout)
        except asyncio.TimeoutError:
            logger.warning("⏰ [cmd-%s] Timeout après %ss", cmd_id, timeout)
            raise

        response = self._current_response
        logger.debug("📥 [cmd-%s] Réponse : %s chars", cmd_id, len(response))

        return response

    async def send_async(self, command: str) -> None:
        """Envoie une commande sans attendre la réponse (fire-and-forget).

        Utile pour les commandes de contrôle (/reset, /retry) où on ne
        veut pas bloquer.

        Args:
            command: Le texte à envoyer
        """
        if not self._alive:
            logger.warning("Session Hermes non active, commande ignorée")
            return

        full_input = f"{command}\n"
        self._writer.write(full_input.encode())
        await self._writer.drain()
        logger.debug("📤 [fire-and-forget] Envoyé : %s", command[:100])

    # ------------------------------------------------------------------
    # Boucle de lecture (interne)
    # ------------------------------------------------------------------

    async def _read_loop(self):
        """Lit en continu la sortie d'Hermes et dispatche les réponses + logs."""
        logger.debug("📖 Boucle de lecture démarrée")

        while self._alive and self._reader:
            try:
                line = await self._reader.readline()
            except (asyncio.CancelledError, Exception) as e:
                if self._alive:
                    logger.error("❌ Erreur lecture PTY : %s", e)
                break

            if not line:
                # EOF — Hermes est mort
                logger.warning("⚠️  Hermes a fermé sa sortie (EOF)")
                self._alive = False
                break

            decoded = line.decode(errors="replace")

            # Détecter le marqueur de fin de réponse
            if RESPONSE_MARKER in decoded:
                # Extraire la réponse (tout ce qui précède le marqueur)
                clean = decoded.replace(RESPONSE_MARKER, "").strip()
                if clean:
                    self._output_buffer += clean

                if self._output_buffer.strip():
                    self._current_response = self._output_buffer.strip()
                else:
                    self._current_response = ""

                self._output_buffer = ""
                self._current_response_event.set()

                # Notifier les callbacks de réponse
                for cb in self._response_callbacks:
                    try:
                        if asyncio.iscoroutinefunction(cb):
                            asyncio.create_task(cb(self._current_response))
                        else:
                            cb(self._current_response)
                    except Exception:
                        logger.exception("Erreur callback réponse")

                continue

            # Accumuler dans le buffer
            self._output_buffer += decoded

            # Classifier la ligne pour les logs
            category = self._classify_line(decoded)
            if category:
                for cb in self._log_callbacks:
                    try:
                        if asyncio.iscoroutinefunction(cb):
                            asyncio.create_task(cb(category, decoded.rstrip()))
                        else:
                            cb(category, decoded.rstrip())
                    except Exception:
                        logger.exception("Erreur callback log")

        # Nettoyage
        if self._alive:
            logger.warning("⚠️  Boucle de lecture terminée, process peut-être crashé")
            self._alive = False
            # Auto-restart si configuré
            if self.config.hermes_restart_on_crash:
                logger.info("🔄 Auto-restart de Hermes dans 3 secondes...")
                await asyncio.sleep(3)
                asyncio.create_task(self.start())

    # ------------------------------------------------------------------
    # Classification des logs
    # ------------------------------------------------------------------

    def _classify_line(self, line: str) -> Optional[str]:
        """Classifie une ligne de log Hermes.

        Returns:
            'error', 'warning', 'task_start', 'task_done', 'tool_call', ou None
        """
        for category, pattern in LOG_PATTERNS.items():
            if pattern.search(line):
                return category
        return None

    # ------------------------------------------------------------------
    # Callbacks
    # ------------------------------------------------------------------

    def on_log(self, callback: Callable[[str, str], Awaitable[None]]):
        """Enregistre un callback appelé pour chaque ligne de log classifiée.

        Args:
            callback: async def callback(category: str, line: str)
        """
        self._log_callbacks.append(callback)

    def on_response(self, callback: Callable[[str], Awaitable[None]]):
        """Enregistre un callback appelé pour chaque réponse complète.

        Args:
            callback: async def callback(response: str)
        """
        self._response_callbacks.append(callback)

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    @property
    def is_alive(self) -> bool:
        """True si la session Hermes est active."""
        if not self._alive:
            return False
        if self._process and self._process.returncode is not None:
            self._alive = False
            return False
        return True

    @property
    def uptime(self) -> float:
        """Temps écoulé depuis le démarrage (secondes)."""
        if self._start_time == 0:
            return 0
        return time.time() - self._start_time

    @property
    def pid(self) -> Optional[int]:
        """PID du process Hermes."""
        return self._process.pid if self._process else None
