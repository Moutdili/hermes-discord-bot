"""
Commandes slash Discord — passerelle vers l'agent Hermes.

Version simplifiée : enregistrement direct via l'API Discord pour
contourner les problèmes de sync avec discord.py 2.7.1 sur Python 3.14.
"""

import asyncio
import logging
import time
from typing import Optional, Dict

import aiohttp

logger = logging.getLogger(__name__)

DISCORD_API = "https://discord.com/api/v10"
RESPONSE_TIMEOUT = 300


class SlashCommandManager:
    """Gestionnaire de commandes slash via API HTTP directe."""

    def __init__(self, bot, config, hermes_session,
                 voice_manager=None, log_dispatcher=None):
        self._bot = bot
        self._config = config
        self._hermes = hermes_session
        self._voice = voice_manager
        self._logs = log_dispatcher
        self._http = None
        self._command_count: Dict[str, int] = {}
        self._registered = False

    COMMANDS = [
        {"name": "ask", "description": "📨 Envoie une instruction à Hermes (DeepSeek V3 Pro)",
         "options": [{"name": "message", "description": "Instruction ou question", "type": 3, "required": True}]},
        {"name": "reset", "description": "🔄 Réinitialise la session Hermes"},
        {"name": "status", "description": "📊 Statut de la session et des composants"},
        {"name": "stop", "description": "🛑 Arrête la tâche en cours"},
        {"name": "goal", "description": "🎯 Définit un objectif permanent",
         "options": [{"name": "objective", "description": "Objectif à poursuivre", "type": 3, "required": True}]},
        {"name": "retry", "description": "⚡ Relance la dernière commande"},
        {"name": "handoff", "description": "🧵 Transfère la session vers une autre plateforme (cli, telegram...)",
         "options": [{"name": "platform", "description": "Plateforme cible (cli, discord, telegram...)", "type": 3, "required": False}]},
        {"name": "join_vc", "description": "🎙️ Rejoins ton salon vocal"},
        {"name": "leave_vc", "description": "🚪 Quitte le salon vocal"},
        {"name": "voice_status", "description": "🎤 Statut de la capture vocale"},
    ]

    async def register_and_sync(self, guild):
        """Enregistre les commandes via l'API HTTP et les sync."""
        if self._registered:
            return

        token = self._config.discord_token
        app_id = self._config.discord_client_id
        guild_id = guild.id

        headers = {"Authorization": f"Bot {token}", "Content-Type": "application/json"}

        async with aiohttp.ClientSession() as session:
            # Supprimer les commandes existantes
            url = f"{DISCORD_API}/applications/{app_id}/guilds/{guild_id}/commands"
            async with session.get(url, headers=headers) as resp:
                existing = await resp.json()
                for cmd in existing:
                    del_url = f"{url}/{cmd['id']}"
                    await session.delete(del_url, headers=headers)

            # Créer les nouvelles commandes
            count = 0
            for cmd_def in self.COMMANDS:
                async with session.post(url, headers=headers, json=cmd_def) as resp:
                    if resp.status in (200, 201):
                        count += 1
                    else:
                        text = await resp.text()
                        logger.warning(f"⚠️  Échec création /{cmd_def['name']}: {resp.status} {text}")

            logger.info(f"📋 {count}/{len(self.COMMANDS)} commandes slash créées pour {guild.name}")

        self._registered = True

        # Enregistrer le handler d'interaction
        self._register_handler()

    def _register_handler(self):
        """Enregistre le handler d'interaction Discord."""
        bot = self._bot

        @bot.event
        async def on_interaction(interaction):
            if interaction.type.name != "application_command":
                return

            cmd_name = interaction.data.get("name", "")

            # Vérifier admin
            admin_role_id = self._config.admin_role_id
            if admin_role_id and admin_role_id != 0:
                if not any(role.id == admin_role_id for role in interaction.user.roles):
                    await interaction.response.send_message(
                        "🚫 Réservé au rôle Admin-Hermes", ephemeral=True
                    )
                    return

            self._command_count[cmd_name] = self._command_count.get(cmd_name, 0) + 1
            logger.info(f"📨 /{cmd_name} de {interaction.user.display_name}")

            handler = getattr(self, f"_handle_{cmd_name}", None)
            if handler:
                await handler(interaction)
            else:
                await interaction.response.send_message(f"❓ Commande inconnue: /{cmd_name}", ephemeral=True)

    # --- Handlers ---

    async def _handle_ask(self, interaction):
        msg = interaction.data["options"][0]["value"]
        await interaction.response.defer(thinking=True)
        try:
            resp = await asyncio.wait_for(self._hermes.send_command(msg), timeout=RESPONSE_TIMEOUT)
            await interaction.followup.send(resp[:2000] if resp else "✅ Fait.")
        except asyncio.TimeoutError:
            await interaction.followup.send("⏰ Timeout (5 min)")

    async def _handle_reset(self, interaction):
        await interaction.response.defer(thinking=True)
        await self._hermes.send_async("/reset")
        await interaction.followup.send("🔄 Session réinitialisée.")

    async def _handle_status(self, interaction):
        await interaction.response.defer(thinking=True)
        alive = self._hermes.is_alive
        uptime = self._hermes.uptime
        mins = int(uptime // 60)
        secs = int(uptime % 60)
        await interaction.followup.send(
            f"📊 **Statut**\n"
            f"🤖 Hermes: {'🟢 Online' if alive else '🔴 Offline'} (uptime: {mins}m{secs}s)\n"
            f"🎙️ Vocal: {'🟢' if self._voice and self._voice.stats['connected'] else '🔴'}\n"
            f"📋 Commandes: {sum(self._command_count.values())}"
        )

    async def _handle_stop(self, interaction):
        await interaction.response.defer(thinking=True)
        await self._hermes.send_async("/stop")
        await interaction.followup.send("🛑 Tâche interrompue.")

    async def _handle_goal(self, interaction):
        objective = interaction.data["options"][0]["value"]
        await interaction.response.defer(thinking=True)
        await self._hermes.send_async(f"/goal {objective}")
        await interaction.followup.send(f"🎯 Objectif: {objective}")

    async def _handle_retry(self, interaction):
        await interaction.response.defer(thinking=True)
        await self._hermes.send_async("/retry")
        await interaction.followup.send("⚡ /retry envoyé.")

    async def _handle_handoff(self, interaction):
        """Hand off this Discord session to another platform."""
        await interaction.response.defer(thinking=True)
        platform = ""
        try:
            opts = interaction.data.get("options", [])
            if opts:
                platform = opts[0].get("value", "")
        except Exception:
            pass

        if not platform:
            await interaction.followup.send(
                "**Usage**: `/handoff <platform>`\n"
                "Transfer this session to another platform.\n"
                "Examples:\n"
                "  `/handoff cli` — Resume on the CLI with `/resume`\n"
                "  `/handoff discord` — Transfer to another Discord channel (via gateway)\n"
                "  `/handoff telegram` — Transfer to Telegram (via gateway)"
            )
            return

        # Send the /handoff command through Hermes (PTY-based)
        await self._hermes.send_async(f"/handoff {platform}")
        try:
            resp = await asyncio.wait_for(
                self._hermes.send_command(f"/handoff {platform}"),
                timeout=30.0,
            )
            # Clean ANSI escapes
            import re
            resp = re.sub(r'\x1b\[[0-9;]*m', '', resp)
            resp = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f]', '', resp)
            await interaction.followup.send(resp[:2000] if resp else "✅ Handoff initiated.")
        except asyncio.TimeoutError:
            await interaction.followup.send("⏰ Handoff timed out. Check CLI for status.")

    async def _handle_join_vc(self, interaction):
        await interaction.response.defer(thinking=True)
        member = interaction.guild.get_member(interaction.user.id)
        if not member or not member.voice:
            await interaction.followup.send("🎙️ Rejoins d'abord un salon vocal.")
            return
        if self._voice:
            ok = await self._voice.join_channel(member.voice.channel)
            await interaction.followup.send(
                f"🎙️ Connecté à **{member.voice.channel.name}**" if ok else "❌ Échec connexion."
            )

    async def _handle_leave_vc(self, interaction):
        await interaction.response.defer(thinking=True)
        if self._voice:
            await self._voice.leave_channel(interaction.guild_id)
        await interaction.followup.send("🚪 Déconnecté.")

    async def _handle_voice_status(self, interaction):
        await interaction.response.defer(thinking=True)
        if self._voice:
            s = self._voice.stats
            await interaction.followup.send(
                f"🎤 **Statut Vocal**\n"
                f"Connecté: {'🟢' if s['connected'] else '🔴'}\n"
                f"Utterances: {s['utterances']}\n"
                f"Transcriptions: {s['transcriptions']}"
            )
        else:
            await interaction.followup.send("❌ Module vocal non initialisé.")

    @property
    def stats(self) -> dict:
        return {"commands": dict(self._command_count), "total": sum(self._command_count.values())}
