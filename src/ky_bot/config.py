"""Validated environment configuration; environment values override .env."""

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv


class ConfigurationError(ValueError):
    """A safe-to-display configuration error (never includes secret values)."""


@dataclass(frozen=True, slots=True)
class DashboardSettings:
    origin: str
    client_id: str
    client_secret: str = field(repr=False)
    port: int

    @classmethod
    def from_env(cls) -> "DashboardSettings | None":
        origin = os.getenv("KY_DASHBOARD_ORIGIN", "").strip()
        client_id = os.getenv("KY_DASHBOARD_CLIENT_ID", "").strip()
        secret = os.getenv("KY_DASHBOARD_CLIENT_SECRET", "").strip()
        if not any((origin, client_id, secret)):
            return None
        if not all((origin, client_id, secret)):
            raise ConfigurationError("Set all three KY_DASHBOARD variables to enable sign-in.")
        try:
            parsed = urlsplit(origin)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or not re.fullmatch(r"https://[a-z0-9.-]+(?::[0-9]+)?", origin)
                or parsed.port == 0
            ):
                raise ValueError
        except ValueError:
            raise ConfigurationError("KY_DASHBOARD_ORIGIN must be an HTTPS origin.") from None
        if not re.fullmatch(r"[0-9]{17,20}", client_id):
            raise ConfigurationError("KY_DASHBOARD_CLIENT_ID must be a Discord application ID.")
        try:
            port = int(os.getenv("PORT", "8080"))
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            raise ConfigurationError("PORT must be a whole number from 1 to 65535.") from None
        return cls(origin, client_id, secret, port)


@dataclass(frozen=True, slots=True)
class Settings:
    token: str = field(repr=False)
    command_sync: str = "none"
    dev_guild_id: int | None = None
    log_level: str = "INFO"
    log_dir: Path = Path("logs")
    database_path: Path = Path("data/ky-bot.sqlite3")
    footer_font_path: Path | None = None
    database_url: str | None = field(default=None, repr=False)
    dashboard: DashboardSettings | None = None

    @classmethod
    def from_env(cls, env_file: Path = Path(".env")) -> "Settings":
        load_dotenv(env_file, override=False)
        token = os.getenv("DISCORD_TOKEN", "").strip()
        if not token or token.lower() in {"your_token_here", "paste_token_here"}:
            raise ConfigurationError("Set DISCORD_TOKEN in your local .env file.")
        mode = os.getenv("COMMAND_SYNC", "none").strip().lower()
        if mode not in {"none", "guild", "global"}:
            raise ConfigurationError("COMMAND_SYNC must be none, guild, or global.")
        raw_id = os.getenv("DEV_GUILD_ID", "").strip()
        guild_id = None
        if raw_id:
            try:
                guild_id = int(raw_id)
            except ValueError:
                raise ConfigurationError("DEV_GUILD_ID must be a positive server ID.") from None
            if guild_id <= 0 or guild_id >= 2**64:
                raise ConfigurationError("DEV_GUILD_ID must be a positive server ID.")
        if mode == "guild" and guild_id is None:
            raise ConfigurationError("Guild sync requires DEV_GUILD_ID.")
        level = os.getenv("LOG_LEVEL", "INFO").strip().upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ConfigurationError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL.")
        database_path = os.getenv("DATABASE_PATH", "data/ky-bot.sqlite3").strip()
        if not database_path:
            raise ConfigurationError("DATABASE_PATH must be a database file path.")
        font_path = os.getenv("FOOTER_FONT_PATH", "").strip()
        database_url = os.getenv("DATABASE_URL", "").strip()
        if database_url and not database_url.startswith(("postgresql://", "postgres://")):
            raise ConfigurationError("DATABASE_URL must be a PostgreSQL connection URL.")
        return cls(
            token,
            mode,
            guild_id,
            level,
            Path(os.getenv("LOG_DIR", "logs")),
            Path(database_path),
            Path(font_path) if font_path else None,
            database_url or None,
            DashboardSettings.from_env(),
        )
