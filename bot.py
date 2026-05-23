#!/usr/bin/env python3
"""
Hermes Discord Voice Gateway Bot — Point d'entrée principal.

Passerelle bidirectionnelle entre Discord et l'agent autonome Hermes :
  - Capture vocale continue (Whisper STT)
  - Commandes slash (ask, reset, status, stop, goal, retry, join, leave)
  - Dispatch de logs multi-salons (#logs-general, #logs-erreurs, #statut-taches)
  - Mécanique du « coup de fouet » 🫲 (réaction emoji → VC → audio → /retry)

Usage :
  python bot.py
"""

import asyncio
import logging
import os
import signal
import sys
from pathlib import Path
from typing import Optional, Dict

import discord
from discord.ext import commands

# Ajouter le dossier parent au path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.config import load_config, BotConfig
from src.hermes_session import HermesSession
from src.voice_receiver import VoiceReceiver
from src.whisper_transcriber import WhisperTranscriber
from src.log_dispatcher import LogDispatcher
from src.whip_handler import WhipHandler
from src.slash_commands import SlashCommandManager


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def setup_logging(level: str = "INFO") -> logging.Logger:
    """Configure le logging coloré pour le bot."""
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    # Handler console avec couleurs
    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(logging.DEBUG)

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    handler.setFormatter(fmt)

    # Nettoyer les handlers existants
    root.handlers.clear()
    root.addHandler(handler)

    # Réduire le bruit des libs tierces
    logging.getLogger("discord").setLevel(logging.WARNING)
    logging.getLogger("discord.gateway").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("openai").setLevel(logging.WARNING)

    return logging.getLogger("hermes-bot")


# ---------------------------------------------------------------------------
# VoiceManager — Coordination vocale
# ---------------------------------------------------------------------------

class VoiceManager:
    """Coordonne la capture vocale et la transcription.

    Gère le cycle de vie complet :
      VoiceReceiver → WhisperTranscriber → HermesSession
    """

    def __init__(self, bot: commands.Bot, config: BotConfig,
                 hermes_session: HermesSession):
        self._bot = bot
        self._config = config
        self._hermes = hermes_session

        # Whisper
        self._transcriber = WhisperTranscriber(
            api_key=config.openai_api_key,
            model=config.whisper_model,
            max_concurrent=config.max_concurrent_whisper_calls,
        )

        # État par guilde
        self._voice_clients: Dict[int, discord.VoiceClient] = {}
        self._receivers: Dict[int, VoiceReceiver] = {}
        self._listen_tasks: Dict[int, asyncio.Task] = {}
        self._text_channels: Dict[int, int] = {}  # guild_id → text_channel_id

        # Stats
        self._utterances_count: int = 0
        self._transcriptions_count: int = 0

    # ------------------------------------------------------------------
    # Contrôle de connexion
    # ------------------------------------------------------------------

    async def join_channel(self, channel: discord.VoiceChannel) -> bool:
        """Rejoint un salon vocal et démarre la capture.

        Args:
            channel: Salon vocal Discord à rejoindre

        Returns:
            True si la connexion a réussi
        """
        guild_id = channel.guild.id

        # Déjà connecté à ce salon ?
        if guild_id in self._voice_clients:
            vc = self._voice_clients[guild_id]
            if vc.is_connected():
                if vc.channel.id == channel.id:
                    return True
                await vc.move_to(channel)
                # Redémarrer le receiver avec le nouveau contexte
                await self._stop_listening(guild_id)
                await self._start_listening(guild_id, vc)
                return True

        try:
            vc = await channel.connect()
            self._voice_clients[guild_id] = vc
            await self._start_listening(guild_id, vc)

            logger.info("🎙️  Connecté au VC #%s dans la guilde %s", channel.name, guild_id)
            return True

        except Exception as e:
            logger.error("❌ Échec connexion VC : %s", e)
            return False

    async def leave_channel(self, guild_id: int):
        """Quitte le salon vocal et arrête la capture."""
        await self._stop_listening(guild_id)

        vc = self._voice_clients.pop(guild_id, None)
        if vc and vc.is_connected():
            await vc.disconnect()
            logger.info("🚪 Déconnecté du VC guilde %s", guild_id)

        self._text_channels.pop(guild_id, None)

    # ------------------------------------------------------------------
    # Capture audio
    # ------------------------------------------------------------------

    async def _start_listening(self, guild_id: int, vc: discord.VoiceClient):
        """Démarre l'écoute audio sur un VC."""
        # Récupérer la liste des utilisateurs autorisés (rôle Admin-Hermes)
        allowed_ids = await self._get_admin_user_ids(guild_id)

        # Créer le receiver
        receiver = VoiceReceiver(vc, allowed_user_ids=allowed_ids)
        receiver.on_utterance(self._on_utterance)
        receiver.start()

        self._receivers[guild_id] = receiver

        logger.info("🎧 Écoute démarrée — %s utilisateurs Admin-Hermes", len(allowed_ids))

    async def _stop_listening(self, guild_id: int):
        """Arrête l'écoute audio sur une guilde."""
        receiver = self._receivers.pop(guild_id, None)
        if receiver:
            receiver.stop()

        task = self._listen_tasks.pop(guild_id, None)
        if task and not task.done():
            task.cancel()

    # ------------------------------------------------------------------
    # Callback utterance → Whisper → Hermes
    # ------------------------------------------------------------------

    async def _on_utterance(self, user_id: int, pcm_data: bytes, duration: float):
        """Callback : un utilisateur a fini de parler.

        Flow: PCM → Whisper STT → HermesSession.send_command()
        """
        self._utterances_count += 1

        # Transcrire via Whisper
        text = await self._transcriber.transcribe(pcm_data, user_id=user_id)

        if not text:
            return

        self._transcriptions_count += 1

        # Récupérer le nom de l'utilisateur
        user = self._bot.get_user(user_id)
        username = user.display_name if user else f"user_{user_id}"

        # Envoyer à Hermes
        try:
            prompt = f"[Voice from {username}]: {text}"
            await self._hermes.send_async(prompt)
            logger.info("🗣️  %s → Hermes : %s", username, text)
        except Exception as e:
            logger.error("❌ Erreur envoi vocal à Hermes : %s", e)

    # ------------------------------------------------------------------
    # Résolution des admins
    # ------------------------------------------------------------------

    async def _get_admin_user_ids(self, guild_id: int) -> set:
        """Récupère les IDs des membres avec le rôle Admin-Hermes.

        Sans l'intent MEMBERS, on ne peut pas scanner guild.members.
        On retourne un set vide — les admins seront ajoutés au fur et
        à mesure via on_voice_state_update.
        """
        return set()

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    @property
    def stats(self) -> dict:
        connected_guild = next(iter(self._voice_clients), None)
        channel_name = None
        if connected_guild is not None:
            vc = self._voice_clients.get(connected_guild)
            if vc and vc.channel:
                channel_name = vc.channel.name

        listening_users = 0
        receiver = next(iter(self._receivers.values()), None)
        if receiver:
            listening_users = len(receiver.stats.get("active_users", 0)) if hasattr(receiver, 'stats') else 0

        return {
            "connected": bool(self._voice_clients),
            "channel_name": channel_name,
            "listening_users": listening_users,
            "utterances": self._utterances_count,
            "transcriptions": self._transcriptions_count,
            "packets": sum(
                r.stats.get("packets", 0) if hasattr(r, 'stats') else 0
                for r in self._receivers.values()
            ),
            "whisper": self._transcriber.stats,
        }


# ---------------------------------------------------------------------------
# HermesBot — Application principale
# ---------------------------------------------------------------------------

class HermesBot:
    """Application principale du bot Discord Hermes Gateway."""

    def __init__(self):
        self.config: Optional[BotConfig] = None
        self.bot: Optional[commands.Bot] = None
        self.hermes: Optional[HermesSession] = None
        self.voice: Optional[VoiceManager] = None
        self.logs: Optional[LogDispatcher] = None
        self.whip: Optional[WhipHandler] = None
        self.slash: Optional[SlashCommandManager] = None
        self._shutdown_event = asyncio.Event()

    # ------------------------------------------------------------------
    # Démarrage
    # ------------------------------------------------------------------

    async def start(self):
        """Démarre le bot et tous ses composants."""
        # 1. Charger la configuration
        logger.info("📋 Chargement de la configuration...")
        self.config = load_config()

        # 2. Démarrer la session Hermes
        logger.info("🤖 Démarrage de la session Hermes...")
        self.hermes = HermesSession(self.config)
        if not await self.hermes.start():
            logger.error("❌ Impossible de démarrer Hermes. Abandon.")
            return

        # 3. Créer le bot Discord
        logger.info("💬 Initialisation du bot Discord...")
        intents = discord.Intents.default()
        intents.message_content = True
        intents.guild_messages = True
        intents.dm_messages = True
        intents.voice_states = True
        intents.reactions = True  # Pour le fouet 💥

        self.bot = commands.Bot(
            command_prefix="!",
            intents=intents,
        )

        # 4. Initialiser les composants
        self.voice = VoiceManager(self.bot, self.config, self.hermes)
        self.logs = LogDispatcher(self.bot, self.config)
        self.whip = WhipHandler(self.bot, self.config, self.hermes)
        self.slash = SlashCommandManager(
            self.bot, self.config, self.hermes,
            voice_manager=self.voice,
            log_dispatcher=self.logs,
        )

        # 5. Wirer les callbacks Hermes → Logs
        self.hermes.on_log(self._on_hermes_log)

        # 6. Enregistrer les événements Discord
        self._register_events()

        # 7. Connecter Discord (le reste s'initialise dans on_ready)
        logger.info("🔌 Connexion à Discord...")
        try:
            await self.bot.start(self.config.discord_token)
        except discord.LoginFailure:
            logger.error("❌ Token Discord invalide. Vérifiez DISCORD_TOKEN dans .env")
            await self.shutdown()
        except Exception as e:
            logger.error("❌ Erreur de connexion Discord : %s", e)
            await self.shutdown()

    # ------------------------------------------------------------------
    # Événements Discord
    # ------------------------------------------------------------------

    def _register_events(self):
        """Enregistre les handlers d'événements Discord."""

        @self.bot.event
        async def on_ready():
            logger.info("✅ Bot connecté en tant que %s (ID %s)",
                        self.bot.user, self.bot.user.id)

            # Démarrer les composants qui nécessitent une connexion Discord
            if self.logs and not self.logs._running:
                await self.logs.start()
            if self.whip and not self.whip._running:
                self.whip.start()

            # Synchroniser les commandes slash
            await self.slash.sync()

            # Afficher les serveurs connectés
            guilds = self.bot.guilds
            logger.info("📡 Connecté à %s serveur(s) :", len(guilds))
            for guild in guilds:
                logger.info("   🏠 %s (ID %s) — %s membres", guild.name, guild.id, guild.member_count)

            logger.info("🎯 Bot prêt ! En attente de commandes...")

        @self.bot.event
        async def on_voice_state_update(member: discord.Member,
                                        before: discord.VoiceState,
                                        after: discord.VoiceState):
            """Gère les changements d'état vocal (auto-join, suivi des admins)."""
            if member.bot:
                return

            # Vérifier si le membre est Admin-Hermes
            is_admin = await self._is_admin_member(member)
            if not is_admin:
                return

            guild_id = member.guild.id

            # L'admin rejoint un VC → auto-join si configuré
            if after.channel and not before.channel:
                # Ajouter l'admin au receiver s'il existe
                if guild_id in self.voice._receivers:
                    self.voice._receivers[guild_id].add_allowed_user(member.id)
                    logger.debug("👂 Écoute de l'admin %s ajoutée", member.display_name)

                if self.config.voice_auto_join:
                    logger.info("🎙️  Admin %s a rejoint le VC #%s → auto-join",
                                member.display_name, after.channel.name)
                    await self.voice.join_channel(after.channel)

            # L'admin quitte le VC → mise à jour du receiver
            if before.channel and not after.channel:
                if guild_id in self.voice._receivers:
                    receiver = self.voice._receivers[guild_id]
                    # Le receiver filtrera naturellement quand l'utilisateur
                    # ne sera plus dans le VC (plus de paquets reçus)
                    logger.debug("👋 Admin %s a quitté le VC", member.display_name)

    # ------------------------------------------------------------------
    # Callbacks Hermes → Logs
    # ------------------------------------------------------------------

    async def _on_hermes_log(self, category: str, line: str):
        """Reçoit un log classifié d'HermesSession → LogDispatcher."""
        if self.logs:
            await self.logs.dispatch(category, line)

    # ------------------------------------------------------------------
    # Vérification rôle admin
    # ------------------------------------------------------------------

    async def _is_admin_member(self, member: discord.Member) -> bool:
        """Vérifie si un membre a le rôle Admin-Hermes."""
        admin_role_id = self.config.admin_role_id
        admin_role_name = self.config.admin_role_name

        if admin_role_id and admin_role_id != 0:
            if any(role.id == admin_role_id for role in member.roles):
                return True

        if admin_role_name:
            if any(role.name.lower() == admin_role_name.lower()
                   for role in member.roles):
                return True

        return False

    # ------------------------------------------------------------------
    # Arrêt
    # ------------------------------------------------------------------

    async def shutdown(self):
        """Arrêt propre de tous les composants."""
        logger.info("🛑 Arrêt du bot...")

        # 1. LogDispatcher
        if self.logs:
            await self.logs.stop()

        # 2. Vocal — quitter tous les VC
        if self.voice:
            for guild_id in list(self.voice._voice_clients.keys()):
                await self.voice.leave_channel(guild_id)

        # 3. Discord
        if self.bot and not self.bot.is_closed():
            await self.bot.close()

        # 4. Hermes
        if self.hermes:
            await self.hermes.stop()

        logger.info("✅ Bot arrêté proprement")
        self._shutdown_event.set()


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------

logger = setup_logging()


def main():
    """Point d'entrée principal avec gestion des signaux."""
    app = HermesBot()

    # Python 3.14+: get_event_loop() ne crée plus de loop automatiquement
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    def _signal_handler():
        logger.info("⚠️  Signal d'arrêt reçu")
        asyncio.create_task(app.shutdown())

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _signal_handler)
        except NotImplementedError:
            pass

    try:
        loop.run_until_complete(app.start())
    except KeyboardInterrupt:
        logger.info("⚠️  Interruption clavier")
    finally:
        loop.run_until_complete(app.shutdown())
        loop.close()


if __name__ == "__main__":
    main()
