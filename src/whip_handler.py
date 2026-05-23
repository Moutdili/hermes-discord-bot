"""
Mécanique humoristique du « Coup de Fouet » 🫲

Quand un membre avec le rôle Admin-Hermes réagit avec l'emoji fouet
sur n'importe quel message, le bot :
  1. Rejoint le salon vocal de l'utilisateur
  2. Joue le fichier audio fouet.mp3
  3. Envoie une commande /retry à l'agent Hermes
  4. Poste un message de confirmation dans le salon
"""

import asyncio
import logging
from typing import Optional

import discord

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# WhipHandler
# ---------------------------------------------------------------------------

class WhipHandler:
    """Gestionnaire du coup de fouet.

    S'enregistre sur ``on_raw_reaction_add`` et déclenche la séquence
    complète : VC → audio → /retry → confirmation.

    Utilisation ::

        whip = WhipHandler(bot, config, hermes_session)
        whip.start()
    """

    # Emoji fouet par défaut si non configuré
    DEFAULT_WHIP_EMOJI = "\U0001F4A5"  # 💥

    def __init__(self, bot: discord.Client, config, hermes_session):
        """
        Args:
            bot: Client discord.py
            config: BotConfig
            hermes_session: HermesSession pour envoyer /retry
        """
        self._bot = bot
        self._config = config
        self._hermes = hermes_session

        # Résoudre l'emoji fouet
        self._whip_emoji_str = config.whip_emoji or self.DEFAULT_WHIP_EMOJI

        # État
        self._running = False
        self._cooldowns: dict = {}  # user_id → timestamp (anti-spam)
        self._cooldown_seconds = 10

        # Stats
        self._whip_count: int = 0

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self):
        """Enregistre le listener de réaction."""
        if self._running:
            return

        @self._bot.event
        async def on_raw_reaction_add(payload: discord.RawReactionActionEvent):
            # Filtrer : seulement les emojis fouet
            if not self._is_whip_reaction(payload.emoji):
                return

            # Filtrer : seulement les humains
            if payload.member and payload.member.bot:
                return

            # Filtrer : l'utilisateur doit avoir le rôle Admin-Hermes
            if not await self._is_admin(payload):
                return

            # Cooldown anti-spam
            if self._on_cooldown(payload.user_id):
                logger.debug("🫲 Whip ignoré — cooldown pour user %s", payload.user_id)
                return

            self._cooldowns[payload.user_id] = time.monotonic()

            # 🚀 LANCER LA SÉQUENCE
            asyncio.create_task(self._execute_whip(payload))

        self._running = True
        logger.info("🫲 WhipHandler démarré — emoji: %s", self._whip_emoji_str)

    # ------------------------------------------------------------------
    # Séquence du fouet
    # ------------------------------------------------------------------

    async def _execute_whip(self, payload: discord.RawReactionActionEvent):
        """Exécute la séquence complète du coup de fouet.

        Args:
            payload: Événement de réaction Discord
        """
        self._whip_count += 1
        whip_id = self._whip_count

        guild = self._bot.get_guild(payload.guild_id)
        if guild is None:
            logger.warning("🫲 Whip #%s — guilde introuvable", whip_id)
            return

        member = payload.member or guild.get_member(payload.user_id)
        if member is None:
            logger.warning("🫲 Whip #%s — membre introuvable", whip_id)
            return

        logger.info("🫲 WHIP #%s — %s fouette Hermes !", whip_id, member.display_name)

        # Étape 1: Rejoindre le VC de l'utilisateur
        voice_client = await self._join_user_vc(member)
        if voice_client is None:
            logger.warning("🫲 Whip #%s — impossible de rejoindre le VC", whip_id)
            return

        # Étape 2: Jouer fouet.mp3
        await self._play_whip_audio(voice_client, whip_id)

        # Étape 3: Envoyer /retry à Hermes
        try:
            await self._hermes.send_async("/retry")
            logger.info("🫲 Whip #%s — /retry envoyé à Hermes", whip_id)
        except Exception as e:
            logger.error("🫲 Whip #%s — erreur /retry : %s", whip_id, e)

        # Étape 4: Message de confirmation
        await self._send_confirmation(payload, member, whip_id)

        # Quitter le VC après un court délai (sauf si quelqu'un parle déjà)
        asyncio.create_task(self._disconnect_after_delay(voice_client, 3.0))

    # ------------------------------------------------------------------
    # Sous-étapes
    # ------------------------------------------------------------------

    async def _join_user_vc(self, member: discord.Member) -> Optional[discord.VoiceClient]:
        """Rejoint le salon vocal où se trouve l'utilisateur.

        Returns:
            VoiceClient connecté, ou None si échec
        """
        if member.voice is None or member.voice.channel is None:
            logger.debug("🫲 L'utilisateur %s n'est pas en vocal", member.display_name)
            return None

        channel = member.voice.channel

        try:
            # Si déjà connecté dans un autre VC de cette guilde, on se déplace
            guild = member.guild
            existing_vc = guild.voice_client

            if existing_vc and existing_vc.is_connected():
                if existing_vc.channel.id == channel.id:
                    return existing_vc  # Déjà dans le bon VC
                await existing_vc.move_to(channel)
                return existing_vc

            # Sinon, on se connecte
            voice_client = await channel.connect()
            logger.info("🎙️  Rejoint le VC #%s pour le fouet", channel.name)
            return voice_client

        except discord.Forbidden:
            logger.error("❌ Permission refusée pour rejoindre le VC #%s", channel.name)
            return None
        except asyncio.TimeoutError:
            logger.error("❌ Timeout en rejoignant le VC #%s", channel.name)
            return None
        except Exception as e:
            logger.error("❌ Erreur connexion VC : %s", e)
            return None

    async def _play_whip_audio(self, voice_client: discord.VoiceClient, whip_id: int):
        """Joue le fichier fouet.mp3 dans le salon vocal.

        Args:
            voice_client: Client vocal connecté
            whip_id: ID du whip (pour les logs)
        """
        audio_path = self._config.whip_audio_path

        if not audio_path.exists():
            logger.warning("🫲 Whip #%s — fichier audio introuvable : %s", whip_id, audio_path)
            return

        # Vérifier que le client n'est pas en train de jouer autre chose
        if voice_client.is_playing():
            voice_client.stop()

        try:
            # Jouer l'audio avec FFmpeg
            source = discord.FFmpegPCMAudio(
                str(audio_path),
                before_options="-nostdin",
                options="-vn",
            )

            # Convertir FFmpegPCMAudio en source compatible avec la lecture
            # discord.py attend un AudioSource
            audio_source = discord.PCMVolumeTransformer(source, volume=1.0)

            voice_client.play(audio_source)

            # Attendre la fin de la lecture
            while voice_client.is_playing():
                await asyncio.sleep(0.1)

            logger.info("🫲 Whip #%s — audio joué ✅", whip_id)

        except Exception as e:
            logger.error("🫲 Whip #%s — erreur lecture audio : %s", whip_id, e)

    async def _send_confirmation(self, payload: discord.RawReactionActionEvent,
                                 member: discord.Member, whip_id: int):
        """Envoie un message de confirmation dans le salon où le whip a été déclenché."""
        channel = self._bot.get_channel(payload.channel_id)
        if channel is None:
            return

        # Récupérer le message sur lequel la réaction a été mise
        try:
            message = await channel.fetch_message(payload.message_id)
            task_preview = message.content[:100] + "..." if len(message.content) > 100 else message.content
        except Exception:
            task_preview = "tâche inconnue"

        # Messages humoristiques aléatoires
        import random
        quips = [
            f"🫲 **CLAC !** {member.mention} a donné un coup de fouet à Hermes !\n> *« Au boulot, feignant ! »*\n📋 Tâche relancée : {task_preview}",
            f"🫲 **WHIP !** Hermes se remet au travail sous les ordres de {member.mention} !\n> *« On ne dort pas pendant le shift ! »*",
            f"🫲 **CRACK !** {member.mention} rappelle Hermes à ses devoirs.\n> *« La procrastination, c'est fini. »*\n⚡ /retry envoyé.",
            f"🫲 **FOUET !** Sous l'impulsion musclée de {member.mention}, Hermes reprend du service !\n💪 *Pas de pause café pour les agents IA.*",
        ]

        try:
            await channel.send(random.choice(quips))
        except discord.Forbidden:
            logger.warning("🫲 Permission refusée pour le message de confirmation")
        except Exception as e:
            logger.error("🫲 Erreur message confirmation : %s", e)

    async def _disconnect_after_delay(self, voice_client: discord.VoiceClient,
                                      delay: float):
        """Quitte le VC après un délai, sauf si quelqu'un parle."""
        await asyncio.sleep(delay)

        if voice_client.is_connected():
            # Vérifier si quelqu'un parle (on ne coupe pas une conversation)
            if voice_client.is_playing():
                await asyncio.sleep(2.0)  # Attendre la fin de la lecture si encore en cours

            await voice_client.disconnect()
            logger.debug("🎙️  Déconnecté du VC après le fouet")

    # ------------------------------------------------------------------
    # Vérifications
    # ------------------------------------------------------------------

    def _is_whip_reaction(self, emoji: discord.PartialEmoji) -> bool:
        """Vérifie si l'emoji correspond au fouet configuré."""
        emoji_str = str(emoji)

        # Comparaison exacte
        if emoji_str == self._whip_emoji_str:
            return True

        # Comparaison par nom (pour les emojis custom)
        if emoji.name and emoji.name == self._whip_emoji_str:
            return True

        # Comparaison par ID (pour les emojis custom)
        if emoji.id and str(emoji.id) == self._whip_emoji_str:
            return True

        return False

    async def _is_admin(self, payload: discord.RawReactionActionEvent) -> bool:
        """Vérifie si l'utilisateur a le rôle Admin-Hermes.

        Vérifie d'abord par ID, puis par nom.
        """
        guild = self._bot.get_guild(payload.guild_id)
        if guild is None:
            return False

        member = payload.member or guild.get_member(payload.user_id)
        if member is None:
            return False

        # Vérifier par ID
        admin_role_id = self._config.admin_role_id
        if admin_role_id and admin_role_id != 0:
            if any(role.id == admin_role_id for role in member.roles):
                return True

        # Vérifier par nom (fallback)
        admin_role_name = self._config.admin_role_name
        if admin_role_name:
            if any(role.name.lower() == admin_role_name.lower() for role in member.roles):
                return True

        return False

    def _on_cooldown(self, user_id: int) -> bool:
        """Vérifie si l'utilisateur est en cooldown anti-spam."""
        if user_id not in self._cooldowns:
            return False

        elapsed = time.monotonic() - self._cooldowns[user_id]
        return elapsed < self._cooldown_seconds

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    @property
    def stats(self) -> dict:
        return {
            "whips": self._whip_count,
            "cooldowns": len(self._cooldowns),
            "emoji": self._whip_emoji_str,
        }
