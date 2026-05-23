"""
Configuration du bot via variables d'environnement (.env).

Charge et valide toutes les variables requises au démarrage.
"""

import os
import sys
import logging
from pathlib import Path
from dataclasses import dataclass, field
from typing import Optional, Set

import dotenv

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Chemins par défaut
# ---------------------------------------------------------------------------

DEFAULT_HERMES_HOME = Path.home() / ".hermes"
DEFAULT_AUDIO_DIR = Path(__file__).resolve().parents[1] / "audio"


# ---------------------------------------------------------------------------
# Modèle de config
# ---------------------------------------------------------------------------

@dataclass
class BotConfig:
    """Configuration complète du bot, chargée depuis .env."""

    # --- Discord ---
    discord_token: str = ""
    discord_client_id: str = ""  # Pour l'enregistrement des slash commands

    # --- OpenAI Whisper ---
    openai_api_key: str = ""
    whisper_model: str = "whisper-1"  # Modèle Whisper (whisper-1 pour l'API)

    # --- Hermes ---
    hermes_home: Path = field(default_factory=lambda: DEFAULT_HERMES_HOME)
    hermes_binary: str = "hermes"  # Commande hermes (doit être dans le PATH)

    # --- Salons de logs ---
    channel_general: int = 0       # #logs-general
    channel_errors: int = 0        # #logs-erreurs
    channel_tasks: int = 0         # #statut-taches

    # --- Rôles ---
    admin_role_id: int = 0         # Rôle "Admin-Hermes"
    admin_role_name: str = "Admin-Hermes"  # Fallback par nom

    # --- Fouet ---
    whip_emoji: str = ""           # Emoji custom (nom ou ID)
    whip_audio_path: Path = field(default_factory=lambda: DEFAULT_AUDIO_DIR / "fouet.mp3")

    # --- Vocal ---
    voice_auto_join: bool = True   # Rejoindre automatiquement le VC d'un admin

    # --- Avancé ---
    log_level: str = "INFO"
    max_concurrent_whisper_calls: int = 3
    hermes_restart_on_crash: bool = True


# ---------------------------------------------------------------------------
# Chargement & validation
# ---------------------------------------------------------------------------

def load_config(env_path: Optional[Path] = None) -> BotConfig:
    """Charge la configuration depuis le fichier .env.

    Cherche .env dans l'ordre :
    1. Le chemin passé en argument
    2. Le dossier du projet (../.env depuis src/)
    3. Le working directory

    Lève SystemExit si des variables critiques sont manquantes.
    """
    # Déterminer le chemin du .env
    if env_path is None:
        candidates = [
            Path(__file__).resolve().parents[1] / ".env",  # Projet
            Path.cwd() / ".env",                            # CWD
        ]
        for candidate in candidates:
            if candidate.exists():
                env_path = candidate
                break
        else:
            env_path = candidates[0]  # Sera utilisé pour le message d'erreur

    # Charger .env
    if env_path.exists():
        dotenv.load_dotenv(env_path)
        logger.info("✅ Configuration chargée depuis %s", env_path)
    else:
        logger.warning("⚠️  Fichier .env introuvable à %s — utilisation des variables d'environnement système", env_path)

    config = BotConfig()

    # --- Discord ---
    config.discord_token = _require("DISCORD_TOKEN")
    config.discord_client_id = os.getenv("DISCORD_CLIENT_ID", "")

    # --- OpenAI ---
    config.openai_api_key = _require("OPENAI_API_KEY")
    config.whisper_model = os.getenv("WHISPER_MODEL", "whisper-1")

    # --- Hermes ---
    hermes_home_str = os.getenv("HERMES_HOME", str(DEFAULT_HERMES_HOME))
    config.hermes_home = Path(hermes_home_str).expanduser().resolve()
    config.hermes_binary = os.getenv("HERMES_BINARY", "hermes")

    # --- Salons de logs ---
    config.channel_general = _require_int("LOG_CHANNEL_GENERAL")
    config.channel_errors = _require_int("LOG_CHANNEL_ERRORS")
    config.channel_tasks = _require_int("LOG_CHANNEL_TASKS")

    # --- Rôles ---
    config.admin_role_id = int(os.getenv("ADMIN_ROLE_ID", "0"))
    config.admin_role_name = os.getenv("ADMIN_ROLE_NAME", "Admin-Hermes")

    # --- Fouet ---
    config.whip_emoji = os.getenv("WHIP_EMOJI", "")
    whip_path_str = os.getenv("WHIP_AUDIO_PATH", str(DEFAULT_AUDIO_DIR / "fouet.mp3"))
    config.whip_audio_path = Path(whip_path_str).expanduser().resolve()

    # --- Vocal ---
    config.voice_auto_join = os.getenv("VOICE_AUTO_JOIN", "true").lower() in ("true", "1", "yes")

    # --- Avancé ---
    config.log_level = os.getenv("LOG_LEVEL", "INFO").upper()
    config.max_concurrent_whisper_calls = int(os.getenv("MAX_CONCURRENT_WHISPER", "3"))
    config.hermes_restart_on_crash = os.getenv("HERMES_RESTART_ON_CRASH", "true").lower() in ("true", "1", "yes")

    # Validation avancée
    _validate_paths(config)
    _log_config(config)

    return config


def _require(key: str) -> str:
    """Récupère une variable d'environnement requise. Lève SystemExit si absente."""
    value = os.getenv(key, "").strip()
    if not value:
        logger.error("🚫 Variable d'environnement requise manquante : %s", key)
        logger.error("   Ajoutez-la dans votre fichier .env : %s=votre_valeur", key)
        sys.exit(1)
    return value


def _require_int(key: str) -> int:
    """Récupère une variable d'environnement requise en tant qu'entier."""
    value = _require(key)
    try:
        return int(value)
    except ValueError:
        logger.error("🚫 %s doit être un entier (ID de salon Discord), reçu : %s", key, value)
        sys.exit(1)


def _validate_paths(config: BotConfig) -> None:
    """Vérifie que les chemins critiques existent."""
    # Hermes home
    if not config.hermes_home.exists():
        logger.warning("⚠️  HERMES_HOME introuvable : %s", config.hermes_home)

    # Audio whip
    if not config.whip_audio_path.exists():
        logger.warning("⚠️  Fichier audio fouet introuvable : %s", config.whip_audio_path)
        logger.warning("   Le coup de fouet ne pourra pas jouer d'audio.")

    # Hermes binaire
    import shutil
    if not shutil.which(config.hermes_binary):
        logger.warning("⚠️  Binaire Hermes introuvable dans le PATH : %s", config.hermes_binary)


def _log_config(config: BotConfig) -> None:
    """Affiche un résumé de la configuration (sans les secrets)."""
    logger.info("📋 Configuration :")
    logger.info("   Discord token    : %s...", config.discord_token[:8] if config.discord_token else "NON")
    logger.info("   OpenAI key       : %s...", config.openai_api_key[:8] if config.openai_api_key else "NON")
    logger.info("   Whisper model    : %s", config.whisper_model)
    logger.info("   Hermes home      : %s", config.hermes_home)
    logger.info("   Salons logs      : general=%s errors=%s tasks=%s",
                config.channel_general, config.channel_errors, config.channel_tasks)
    logger.info("   Rôle admin       : id=%s name='%s'", config.admin_role_id, config.admin_role_name)
    logger.info("   Whip emoji       : %s", config.whip_emoji or "NON CONFIGURÉ")
    logger.info("   Whip audio       : %s", config.whip_audio_path)
