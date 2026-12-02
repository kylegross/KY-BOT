"""Async SQLite storage with a versioned schema and guild-scoped atomic writes."""

import json
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

from ky_bot.services.log_exclusions import LOG_TYPES

DEFAULT_WELCOME = "Welcome {member} to {server}!"


@dataclass(frozen=True, slots=True)
class GuildSettings:
    guild_id: int
    log_channel_id: int | None = None
    welcome_channel_id: int | None = None
    welcome_message: str = DEFAULT_WELCOME
    welcome_title: str = "WELCOME"
    welcome_accent: str = "C9DDF0"
    welcome_dim: int = 35
    welcome_custom_background: bool = False
    member_log_channel_id: int | None = None
    command_center_channel_id: int | None = None
    command_center_message_id: int | None = None
    log_excluded_channel_ids: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class WelcomeArtwork:
    background: bytes | None = None
    title: str = "WELCOME"
    accent: str = "C9DDF0"
    dim: int = 35


class SettingsRepository:
    def __init__(self, connection: aiosqlite.Connection) -> None:
        self.connection = connection

    async def command_centers(self):
        async with self.connection.execute(
            "SELECT guild_id, channel_id, message_id FROM command_center_panels"
        ) as cursor:
            return [tuple(int(row[i]) for i in range(3)) for row in await cursor.fetchall()]

    async def save_command_center(self, guild_id, channel_id, message_id):
        await self.connection.execute(
            "INSERT INTO command_center_panels (guild_id, channel_id, message_id) VALUES (?, ?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET channel_id = excluded.channel_id, "
            "message_id = excluded.message_id",
            (str(guild_id), str(channel_id), str(message_id)),
        )

    async def clear_command_center(self, guild_id):
        await self.connection.execute(
            "DELETE FROM command_center_panels WHERE guild_id = ?", (str(guild_id),)
        )

    async def save_member_inviter(self, guild_id, member_id, inviter_id):
        await self.connection.execute(
            "INSERT INTO member_inviters (guild_id, member_id, inviter_id) VALUES (?, ?, ?) "
            "ON CONFLICT(guild_id, member_id) DO UPDATE SET inviter_id = excluded.inviter_id",
            (str(guild_id), str(member_id), str(inviter_id) if inviter_id is not None else None),
        )

    async def get_member_inviter(self, guild_id, member_id):
        async with self.connection.execute(
            "SELECT inviter_id FROM member_inviters WHERE guild_id = ? AND member_id = ?",
            (str(guild_id), str(member_id)),
        ) as cursor:
            row = await cursor.fetchone()
        return int(row[0]) if row and row[0] is not None else None

    async def colors_imported(self, guild_id, signature):
        async with self.connection.execute(
            "SELECT signature FROM server_color_imports WHERE guild_id=? AND signature=?",
            (str(guild_id), signature),
        ) as cursor:
            return await cursor.fetchone() is not None

    async def mark_colors_imported(self, guild_id, signature):
        await self.connection.execute(
            "INSERT INTO server_color_imports(guild_id,signature) VALUES (?,?) "
            "ON CONFLICT(guild_id,signature) DO NOTHING",
            (str(guild_id), signature),
        )

    async def get_colors(self, guild_id):
        async with self.connection.execute(
            "SELECT revision,colors FROM server_custom_colors WHERE guild_id=?", (str(guild_id),)
        ) as cursor:
            row = await cursor.fetchone()
        return (row[0], json.loads(row[1])) if row else (None, {})

    async def get_palettes(self, guild_id):
        async with self.connection.execute(
            "SELECT name, palette FROM server_metallic_palettes WHERE guild_id=? ORDER BY name",
            (str(guild_id),),
        ) as cursor:
            return {name: json.loads(raw) for name, raw in await cursor.fetchall()}

    async def add_palette(self, guild_id, name, palette):
        from ky_bot.design.metallic import parse_palette

        name = " ".join(name.split())
        if not 1 <= len(name) <= 40:
            raise ValueError("Enter a palette name with 1–40 characters.")
        guild_id = str(guild_id)
        async with self.connection.execute(
            "INSERT INTO server_metallic_palettes (guild_id, name_key, name, palette) "
            "SELECT ?,?,?,? WHERE (SELECT COUNT(*) FROM server_metallic_palettes "
            "WHERE guild_id=?) < 19 ON CONFLICT (guild_id,name_key) DO NOTHING RETURNING name",
            (guild_id, name.casefold(), name, json.dumps(parse_palette(palette)), guild_id),
        ) as cursor:
            if await cursor.fetchone() is None:
                raise ValueError("Choose a unique name. Each server can save up to 19 palettes.")

    async def save_colors(self, guild_id, colors, expected):
        from ky_bot.design.saved_colors import validate_colors

        colors = validate_colors(colors, limit=100)
        revision = uuid.uuid4().hex
        if expected is None:
            sql = (
                "INSERT INTO server_custom_colors(guild_id,revision,colors) VALUES (?,?,?) "
                "ON CONFLICT(guild_id) DO NOTHING RETURNING revision"
            )
            values = (str(guild_id), revision, json.dumps(colors))
        else:
            sql = (
                "UPDATE server_custom_colors SET revision=?,colors=? "
                "WHERE guild_id=? AND revision=? RETURNING revision"
            )
            values = (revision, json.dumps(colors), str(guild_id), expected)
        async with self.connection.execute(sql, values) as cursor:
            if not await cursor.fetchone():
                raise ValueError(
                    "Saved colors changed. Reopen Saved colors to load the latest list."
                )
        return revision

    async def get_designs(self, guild_id):
        async with self.connection.execute(
            "SELECT revision, profiles FROM embed_designs WHERE guild_id = ?", (str(guild_id),)
        ) as cursor:
            row = await cursor.fetchone()
        return (row[0], json.loads(row[1])) if row else (None, {})

    async def apply_designs(self, guild_id, profiles, expected):
        """One compare-and-swap updates every selected menu together, across processes."""
        revision = uuid.uuid4().hex
        values = (str(guild_id), revision, json.dumps(profiles))
        if expected is None:
            sql = (
                "INSERT INTO embed_designs(guild_id,revision,profiles) VALUES (?,?,?) "
                "ON CONFLICT(guild_id) DO NOTHING RETURNING revision"
            )
        else:
            sql = (
                "UPDATE embed_designs SET revision=?,profiles=? "
                "WHERE guild_id=? AND revision=? RETURNING revision"
            )
            values = (revision, json.dumps(profiles), str(guild_id), expected)
        async with self.connection.execute(sql, values) as cursor:
            if not await cursor.fetchone():
                raise ValueError("Another administrator changed the designs. Reopen Embed Design.")
        return revision

    async def get(self, guild_id: int) -> GuildSettings:
        async with self.connection.execute(
            "SELECT channel_id, message_id FROM command_center_panels WHERE guild_id = ?",
            (str(guild_id),),
        ) as cursor:
            panel = await cursor.fetchone()
        async with self.connection.execute(
            "SELECT channel_id FROM member_log_settings WHERE guild_id = ?", (str(guild_id),)
        ) as cursor:
            member_log = await cursor.fetchone()
        async with self.connection.execute(
            "SELECT log_channel_id FROM guild_settings WHERE guild_id = ?", (str(guild_id),)
        ) as cursor:
            row = await cursor.fetchone()
        async with self.connection.execute(
            "SELECT channel_id, message FROM welcome_settings WHERE guild_id = ?", (str(guild_id),)
        ) as cursor:
            welcome = await cursor.fetchone()
        async with self.connection.execute(
            "SELECT title, accent, dim, background IS NOT NULL "
            "FROM welcome_artwork WHERE guild_id = ?",
            (str(guild_id),),
        ) as cursor:
            art = await cursor.fetchone()
        return GuildSettings(
            guild_id,
            int(row[0]) if row and row[0] else None,
            int(welcome[0]) if welcome and welcome[0] else None,
            welcome[1] if welcome else DEFAULT_WELCOME,
            art[0] if art else "WELCOME",
            art[1] if art else "C9DDF0",
            art[2] if art else 35,
            bool(art[3]) if art else False,
            int(member_log[0]) if member_log else None,
            int(panel[0]) if panel else None,
            int(panel[1]) if panel else None,
            await self.get_log_exclusions(guild_id),
        )

    async def get_welcome_artwork(self, guild_id: int) -> WelcomeArtwork:
        async with self.connection.execute(
            "SELECT background, title, accent, dim FROM welcome_artwork WHERE guild_id = ?",
            (str(guild_id),),
        ) as cursor:
            row = await cursor.fetchone()
        return WelcomeArtwork(*row) if row else WelcomeArtwork()

    async def set_welcome_background(self, guild_id: int, background: bytes | None) -> None:
        await self.connection.execute(
            "INSERT INTO welcome_artwork (guild_id, background) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET background = excluded.background",
            (str(guild_id), background),
        )

    async def set_welcome_appearance(
        self, guild_id: int, title: str, accent: str, dim: int
    ) -> None:
        await self.connection.execute(
            "INSERT INTO welcome_artwork (guild_id, title, accent, dim) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET title = excluded.title, "
            "accent = excluded.accent, dim = excluded.dim",
            (str(guild_id), title, accent, dim),
        )

    async def set_welcome_channel(self, guild_id: int, channel_id: int | None) -> None:
        await self.connection.execute(
            "INSERT INTO welcome_settings (guild_id, channel_id, message) VALUES (?, ?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET channel_id = excluded.channel_id",
            (str(guild_id), str(channel_id) if channel_id is not None else None, DEFAULT_WELCOME),
        )

    async def set_welcome_message(self, guild_id: int, message: str) -> None:
        await self.connection.execute(
            "INSERT INTO welcome_settings (guild_id, message) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET message = excluded.message",
            (str(guild_id), message),
        )

    async def set_log_channel(self, guild_id: int, channel_id: int) -> None:
        async with self.connection.execute(
            "INSERT INTO guild_settings (guild_id, log_channel_id) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET log_channel_id = excluded.log_channel_id",
            (str(guild_id), str(channel_id)),
        ):
            pass

    async def clear_log_channel(self, guild_id: int) -> None:
        # This is the only setting in schema v1, so clearing it removes the saved row.
        async with self.connection.execute(
            "DELETE FROM guild_settings WHERE guild_id = ?", (str(guild_id),)
        ):
            pass

    async def set_member_log_channel(self, guild_id: int, channel_id: int) -> None:
        await self.connection.execute(
            "INSERT INTO member_log_settings (guild_id, channel_id) VALUES (?, ?) "
            "ON CONFLICT(guild_id) DO UPDATE SET channel_id = excluded.channel_id",
            (str(guild_id), str(channel_id)),
        )

    async def clear_member_log_channel(self, guild_id: int) -> None:
        await self.connection.execute(
            "DELETE FROM member_log_settings WHERE guild_id = ?", (str(guild_id),)
        )

    async def get_log_exclusions(self, guild_id, kind="server"):
        if kind == "server":
            query = "SELECT channels FROM server_log_exclusions WHERE guild_id=?"
            values = (str(guild_id),)
        elif kind in LOG_TYPES:
            query = "SELECT channels FROM feature_log_exclusions WHERE guild_id=? AND kind=?"
            values = (str(guild_id), kind)
        else:
            raise ValueError("Choose a log type.")
        async with self.connection.execute(query, values) as cursor:
            row = await cursor.fetchone()
        return tuple(json.loads(row[0])) if row else ()

    async def set_log_exclusions(self, guild_id, channels, kind="server"):
        channels = sorted(set(channels))
        if len(channels) > 25 or any(type(x) is not int or not 0 < x < 2**64 for x in channels):
            raise ValueError("Choose up to 25 channels or categories in this server.")
        if kind != "server":
            if kind not in LOG_TYPES:
                raise ValueError("Choose a log type.")
            await self.connection.execute(
                "INSERT INTO feature_log_exclusions(guild_id,kind,channels) VALUES (?,?,?) "
                "ON CONFLICT(guild_id,kind) DO UPDATE SET channels=excluded.channels",
                (str(guild_id), kind, json.dumps(channels)),
            )
            return
        await self.connection.execute(
            "INSERT INTO server_log_exclusions(guild_id,channels) VALUES (?,?) "
            "ON CONFLICT(guild_id) DO UPDATE SET channels=excluded.channels",
            (str(guild_id), json.dumps(channels)),
        )

    async def get_steal_destination(self, user_id):
        async with self.connection.execute(
            "SELECT guild_id FROM steal_destinations WHERE user_id=?", (user_id,)
        ) as cursor:
            row = await cursor.fetchone()
        return int(row[0]) if row else None

    async def set_steal_destination(self, user_id, guild_id):
        await self.connection.execute(
            "INSERT INTO steal_destinations(user_id,guild_id) VALUES (?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET guild_id=excluded.guild_id",
            (user_id, guild_id),
        )


@asynccontextmanager
async def open_settings(path: Path, *, database_url: str | None = None):
    if database_url:
        from ky_bot.storage.postgres import open_postgres_settings

        async with open_postgres_settings(database_url) as repository:
            yield repository
        return
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(str(path), isolation_level=None, timeout=10) as connection:
        async with connection.execute("PRAGMA user_version") as cursor:
            version = (await cursor.fetchone())[0]
        if version > 3:
            raise RuntimeError("Database schema is newer than this version of KY BOT.")
        if version == 0:
            await connection.executescript(
                "BEGIN IMMEDIATE;"
                "CREATE TABLE IF NOT EXISTS guild_settings ("
                "guild_id TEXT PRIMARY KEY, log_channel_id TEXT NOT NULL);"
                "PRAGMA user_version = 1;"
                "COMMIT;"
            )
        if version < 2:
            await connection.executescript(
                "BEGIN IMMEDIATE;"
                "CREATE TABLE welcome_settings (guild_id TEXT PRIMARY KEY, "
                "channel_id TEXT, message TEXT NOT NULL);"
                "PRAGMA user_version = 2;"
                "COMMIT;"
            )
        if version < 3:
            await connection.executescript(
                "BEGIN IMMEDIATE;"
                "CREATE TABLE welcome_artwork (guild_id TEXT PRIMARY KEY, background BLOB, "
                "title TEXT NOT NULL DEFAULT 'WELCOME', accent TEXT NOT NULL DEFAULT 'C9DDF0', "
                "dim INTEGER NOT NULL DEFAULT 35);"
                "PRAGMA user_version = 3;COMMIT;"
            )
        await connection.execute(
            "CREATE TABLE IF NOT EXISTS server_color_imports "
            "(guild_id TEXT NOT NULL, signature TEXT NOT NULL, PRIMARY KEY(guild_id,signature))"
        )
        await connection.execute(
            "CREATE TABLE IF NOT EXISTS server_custom_colors "
            "(guild_id TEXT PRIMARY KEY, revision TEXT NOT NULL, colors TEXT NOT NULL)"
        )
        await connection.execute(
            "CREATE TABLE IF NOT EXISTS embed_designs "
            "(guild_id TEXT PRIMARY KEY, revision TEXT NOT NULL, profiles TEXT NOT NULL)"
        )
        await connection.execute(
            "CREATE TABLE IF NOT EXISTS member_log_settings "
            "(guild_id TEXT PRIMARY KEY, channel_id TEXT NOT NULL)"
        )
        await connection.execute(
            "CREATE TABLE IF NOT EXISTS member_inviters "
            "(guild_id TEXT NOT NULL, member_id TEXT NOT NULL, inviter_id TEXT, "
            "PRIMARY KEY(guild_id, member_id))"
        )
        await connection.execute(
            "CREATE TABLE IF NOT EXISTS command_center_panels "
            "(guild_id TEXT PRIMARY KEY, channel_id TEXT NOT NULL, message_id TEXT NOT NULL)"
        )
        await connection.execute(
            "CREATE TABLE IF NOT EXISTS steal_destinations "
            "(user_id BIGINT PRIMARY KEY, guild_id BIGINT NOT NULL)"
        )
        await connection.execute(
            "CREATE TABLE IF NOT EXISTS server_log_exclusions "
            "(guild_id TEXT PRIMARY KEY,channels TEXT NOT NULL)"
        )
        await connection.execute(
            "CREATE TABLE IF NOT EXISTS feature_log_exclusions "
            "(guild_id TEXT NOT NULL,kind TEXT NOT NULL,channels TEXT NOT NULL,"
            "PRIMARY KEY(guild_id,kind))"
        )
        from ky_bot.admin_functions.invite_contest import SCHEMA

        for statement in SCHEMA:
            await connection.execute(statement)
        await connection.execute(
            "CREATE TABLE IF NOT EXISTS server_metallic_palettes "
            "(guild_id TEXT NOT NULL, name_key TEXT NOT NULL, name TEXT NOT NULL, "
            "palette TEXT NOT NULL, PRIMARY KEY (guild_id,name_key))"
        )
        yield SettingsRepository(connection)
