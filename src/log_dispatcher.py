"""
Dispatch intelligent des logs Hermes vers les salons Discord thématiques.

Analyse les flux stdout/stderr d'Hermes en temps réel et route chaque
message vers le salon approprié :
  - #logs-general   → messages informatifs, tool calls, task starts
  - #logs-erreurs   → erreurs, exceptions, crashs
  - #statut-taches   → début/fin de tâches, statuts
"""

import asyncio
import logging
import re
import time
from collections import defaultdict
from typing import Optional, Dict

import discord

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Patterns de classification
# ---------------------------------------------------------------------------

CATEGORY_PATTERNS: Dict[str, re.Pattern] = {
    "error": re.compile(
        r"(?i)(error|exception|traceback|failed|crash|fatal|"
        r"cannot|unable|permission denied|not found|timeout|"
        r"rate.limit|unauthorized|forbidden|500|502|503)",
    ),
    "task_start": re.compile(
        r"(?i)(starting|début|commencing|running task|executing|"
        r"🚀|⚡|▶️|processing|working on)",
    ),
    "task_done": re.compile(
        r"(?i)(complete|done|finished|✅|🏁|terminé|succès|success|"
        r"accompli|résultat|result)",
    ),
    "tool_call": re.compile(
        r"(?i)(🔧|tool|invoking|executing tool|terminal|read_file|"
        r"write_file|search_files|browser|web_search)",
    ),
    "warning": re.compile(
        r"(?i)(warning|warn|deprecated|⚠️|🟡|attention|caution)",
    ),
}

# Mapping catégorie → salon
CATEGORY_TO_CHANNEL = {
    "error": "errors",
    "warning": "errors",
    "task_start": "tasks",
    "task_done": "tasks",
    "tool_call": "general",
}


# ---------------------------------------------------------------------------
# LogEntry
# ---------------------------------------------------------------------------

class LogEntry:
    """Une entrée de log classifiée."""
    __slots__ = ("category", "line", "timestamp")

    def __init__(self, category: str, line: str):
        self.category = category
        self.line = line
        self.timestamp = time.time()


# ---------------------------------------------------------------------------
# LogDispatcher
# ---------------------------------------------------------------------------

class LogDispatcher:
    """Reçoit les logs d'Hermes et les dispatche vers les salons Discord.

    Utilisation ::

        dispatcher = LogDispatcher(bot, config)
        dispatcher.start()

        # Quand HermesSession détecte un log :
        await dispatcher.dispatch("error", "Connection refused: ...")
    """

    # Taille max d'un message Discord
    MAX_MESSAGE_LENGTH = 1900

    def __init__(self, bot: discord.Client, config):
        """
        Args:
            bot: Client discord.py
            config: BotConfig
        """
        self._bot = bot
        self._config = config

        # Files d'attente par salon
        self._queues: Dict[str, asyncio.Queue] = {
            "general": asyncio.Queue(),
            "errors": asyncio.Queue(),
            "tasks": asyncio.Queue(),
        }

        # Tâches de consommation
        self._tasks: list = []

        # Cache des salons
        self._channels: Dict[str, Optional[discord.TextChannel]] = {
            "general": None,
            "errors": None,
            "tasks": None,
        }

        # Buffer pour accumuler les logs rapides (anti-spam)
        self._buffers: Dict[str, list] = {
            "general": [],
            "errors": [],
            "tasks": [],
        }
        self._buffer_timers: Dict[str, Optional[asyncio.Task]] = {
            "general": None,
            "errors": None,
            "tasks": None,
        }
        self._buffer_lock = asyncio.Lock()

        # Stats
        self._stats: Dict[str, int] = defaultdict(int)
        self._running = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self):
        """Démarre le dispatch (3 workers asynchrones)."""
        self._running = True

        # Résoudre les salons
        await self._resolve_channels()

        # Démarrer les workers
        for channel_key in ("general", "errors", "tasks"):
            task = asyncio.create_task(self._worker(channel_key))
            self._tasks.append(task)

        logger.info("📋 LogDispatcher démarré — %s workers", len(self._tasks))

    async def stop(self):
        """Arrête le dispatch proprement."""
        self._running = False

        # Flusher les buffers
        for key in self._buffers:
            if self._buffers[key]:
                await self._flush_buffer(key)

        # Annuler les workers
        for task in self._tasks:
            if not task.done():
                task.cancel()
        self._tasks.clear()

        logger.info("📋 LogDispatcher arrêté — %s messages dispatchés", sum(self._stats.values()))

    # ------------------------------------------------------------------
    # Interface publique
    # ------------------------------------------------------------------

    async def dispatch(self, category: str, line: str):
        """Reçoit une ligne de log classifiée et la route vers le bon salon.

        Args:
            category: 'error', 'warning', 'task_start', 'task_done', 'tool_call'
            line: La ligne de log à envoyer
        """
        if not self._running:
            return

        # Déterminer le salon cible
        channel_key = CATEGORY_TO_CHANNEL.get(category, "general")

        # Ajouter un préfixe visuel selon la catégorie
        prefix = {
            "error": "🚫",
            "warning": "⚠️",
            "task_start": "🚀",
            "task_done": "✅",
            "tool_call": "🔧",
        }.get(category, "📄")

        formatted = f"{prefix} `{line}`"

        # Bufferiser pour éviter le spam
        async with self._buffer_lock:
            self._buffers[channel_key].append(formatted)
            self._stats[channel_key] += 1

            # Flusher immédiatement les erreurs, bufferiser le reste
            if category in ("error", "warning"):
                await self._flush_buffer(channel_key)
            else:
                # Démarrer un timer de buffer (flush après 1.5s d'inactivité)
                if self._buffer_timers[channel_key] and not self._buffer_timers[channel_key].done():
                    self._buffer_timers[channel_key].cancel()
                self._buffer_timers[channel_key] = asyncio.create_task(
                    self._delayed_flush(channel_key, 1.5)
                )

    async def send_direct(self, channel_key: str, content: str):
        """Envoie un message directement dans un salon, hors classification.

        Args:
            channel_key: 'general', 'errors', ou 'tasks'
            content: Contenu du message (markdown Discord)
        """
        channel = self._channels.get(channel_key)
        if channel is None:
            return

        # Tronquer si nécessaire
        if len(content) > self.MAX_MESSAGE_LENGTH:
            content = content[: self.MAX_MESSAGE_LENGTH - 3] + "..."

        try:
            await channel.send(content)
        except discord.Forbidden:
            logger.warning("⚠️  Permission manquante pour écrire dans le salon '%s'", channel_key)
        except Exception as e:
            logger.error("❌ Erreur envoi log vers '%s' : %s", channel_key, e)

    # ------------------------------------------------------------------
    # Workers
    # ------------------------------------------------------------------

    async def _worker(self, channel_key: str):
        """Worker asynchrone qui vide la file d'attente d'un salon."""
        queue = self._queues[channel_key]
        channel = self._channels.get(channel_key)

        if channel is None:
            logger.warning("⚠️  Worker '%s' : salon introuvable, logs ignorés", channel_key)
            # Consommer la queue sans envoyer
            while self._running:
                try:
                    await asyncio.wait_for(queue.get(), timeout=5.0)
                    queue.task_done()
                except asyncio.TimeoutError:
                    continue
            return

        while self._running:
            try:
                # Attendre un batch de messages
                messages = await self._collect_batch(queue, max_messages=10, timeout=2.0)
                if not messages:
                    continue

                # Formater et envoyer
                content = "\n".join(messages)
                if len(content) > self.MAX_MESSAGE_LENGTH:
                    # Split en plusieurs messages
                    chunks = self._split_long_message(content)
                    for chunk in chunks:
                        await channel.send(chunk)
                        await asyncio.sleep(0.3)  # Rate limit préventif
                else:
                    await channel.send(content)

            except asyncio.CancelledError:
                break
            except discord.Forbidden:
                logger.warning("⚠️  Permission manquante pour le salon '%s'", channel_key)
                await asyncio.sleep(30)
            except Exception:
                logger.exception("❌ Erreur worker '%s'", channel_key)
                await asyncio.sleep(5)

    # ------------------------------------------------------------------
    # Buffer
    # ------------------------------------------------------------------

    async def _delayed_flush(self, channel_key: str, delay: float):
        """Flush le buffer après un délai (pour grouper les logs)."""
        await asyncio.sleep(delay)
        await self._flush_buffer(channel_key)

    async def _flush_buffer(self, channel_key: str):
        """Vide le buffer dans la queue du worker."""
        if not self._buffers[channel_key]:
            return

        batch = self._buffers[channel_key][:]
        self._buffers[channel_key].clear()

        # Mettre dans la queue
        for msg in batch:
            await self._queues[channel_key].put(msg)

    # ------------------------------------------------------------------
    # Résolution des salons
    # ------------------------------------------------------------------

    async def _resolve_channels(self):
        """Résout les IDs de salons en objets discord.TextChannel."""
        mapping = {
            "general": self._config.channel_general,
            "errors": self._config.channel_errors,
            "tasks": self._config.channel_tasks,
        }

        for key, channel_id in mapping.items():
            if channel_id == 0:
                logger.warning("⚠️  Salon '%s' non configuré (ID=0)", key)
                continue

            try:
                channel = self._bot.get_channel(channel_id)
                if channel is None:
                    # Essayer de fetch
                    channel = await self._bot.fetch_channel(channel_id)

                if isinstance(channel, discord.TextChannel):
                    self._channels[key] = channel
                    logger.info("📋 Salon '%s' → #%s (%s)", key, channel.name, channel.id)
                else:
                    logger.warning("⚠️  L'ID %s n'est pas un salon textuel (type=%s)", channel_id, type(channel).__name__)
            except discord.NotFound:
                logger.error("❌ Salon introuvable pour '%s' (ID %s)", key, channel_id)
            except discord.Forbidden:
                logger.error("❌ Accès refusé au salon '%s' (ID %s)", key, channel_id)

    # ------------------------------------------------------------------
    # Utilitaires
    # ------------------------------------------------------------------

    async def _collect_batch(self, queue: asyncio.Queue, max_messages: int,
                             timeout: float) -> list:
        """Collecte un batch de messages depuis une queue."""
        messages = []

        try:
            # Premier message (bloquant)
            msg = await asyncio.wait_for(queue.get(), timeout=timeout)
            messages.append(msg)
            queue.task_done()
        except asyncio.TimeoutError:
            return []

        # Messages suivants (non-bloquants)
        for _ in range(max_messages - 1):
            try:
                msg = queue.get_nowait()
                messages.append(msg)
                queue.task_done()
            except asyncio.QueueEmpty:
                break

        return messages

    def _split_long_message(self, content: str) -> list:
        """Découpe un message trop long en chunks < 2000 caractères."""
        chunks = []
        while len(content) > self.MAX_MESSAGE_LENGTH:
            # Couper à la dernière nouvelle ligne avant la limite
            split_at = content.rfind("\n", 0, self.MAX_MESSAGE_LENGTH)
            if split_at == -1:
                split_at = self.MAX_MESSAGE_LENGTH
            chunks.append(content[:split_at])
            content = content[split_at:].lstrip("\n")
        if content:
            chunks.append(content)
        return chunks

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    @property
    def stats(self) -> dict:
        """Statistiques de dispatch."""
        return {
            "running": self._running,
            "dispatched": dict(self._stats),
            "queues": {k: q.qsize() for k, q in self._queues.items()},
            "buffers": {k: len(v) for k, v in self._buffers.items()},
        }
