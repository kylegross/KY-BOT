"""Durable configuration and retryable join-role delivery, on SQLite or PostgreSQL."""

import json
import time
import uuid

from ky_bot.askdm.store import Store as Connection

from .model import defaults, validate

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS verification_rule_acceptances (guild BIGINT NOT NULL, "
    "member BIGINT NOT NULL, generation TEXT NOT NULL, joined DOUBLE PRECISION NOT NULL, "
    "accepted DOUBLE PRECISION NOT NULL, state TEXT NOT NULL, "
    "PRIMARY KEY(guild,member,generation,joined))",
    "CREATE TABLE IF NOT EXISTS verification_permission_changes (id TEXT PRIMARY KEY, "
    "guild BIGINT NOT NULL, channel BIGINT NOT NULL, role BIGINT NOT NULL, actor BIGINT, "
    "created DOUBLE PRECISION NOT NULL, before_data TEXT NOT NULL, after_data TEXT, "
    "state TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS verification_dashboard_drafts (guild BIGINT PRIMARY KEY, "
    "revision TEXT NOT NULL, source_revision TEXT, data TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS verification_journey_posts (guild BIGINT PRIMARY KEY, "
    "channel BIGINT NOT NULL, message BIGINT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS verification_settings (guild BIGINT PRIMARY KEY, "
    "revision TEXT NOT NULL, data TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS verification_joins (guild BIGINT NOT NULL, member BIGINT "
    "NOT NULL, joined DOUBLE PRECISION NOT NULL, retry_at DOUBLE PRECISION NOT NULL, "
    "error TEXT NOT NULL DEFAULT '', PRIMARY KEY(guild,member))",
)


class Store(Connection):
    async def rules_acceptance(self, guild, member, generation, joined, *, state=None):
        async with self.lock:
            if state:
                await self.execute(
                    "INSERT INTO verification_rule_acceptances VALUES(?,?,?,?,?,?) "
                    "ON CONFLICT(guild,member,generation,joined) "
                    "DO UPDATE SET state=excluded.state",
                    (guild, member, generation, joined, time.time(), state),
                )
            return await self.execute(
                "SELECT accepted,state FROM verification_rule_acceptances "
                "WHERE guild=? AND member=? AND generation=? AND joined=?",
                (guild, member, generation, joined),
            )

    async def record_permission_change(self, guild, channel, role, actor, before):
        token = uuid.uuid4().hex
        async with self.transaction(guild):
            await self.execute(
                "INSERT INTO verification_permission_changes "
                "(id,guild,channel,role,actor,created,before_data,state) VALUES (?,?,?,?,?,?,?,?)",
                (token, guild, channel, role, actor, time.time(), json.dumps(before), "prepared"),
            )
        return token

    async def finish_permission_change(self, token, after, state):
        async with self.lock:
            await self.execute(
                "UPDATE verification_permission_changes SET after_data=?,state=? WHERE id=?",
                (json.dumps(after), state, token),
            )

    @classmethod
    async def open(cls, path, database_url=None):
        store = await super().open(path, database_url)
        try:
            async with store.transaction(0):
                for sql in SCHEMA:
                    await store.execute(sql)
        except BaseException:
            await store.close()
            raise
        return store

    async def _config(self, guild):
        row = await self.execute(
            "SELECT revision,data FROM verification_settings WHERE guild=?", (guild,)
        )
        return (row[0], defaults() | json.loads(row[1])) if row else (None, defaults())

    async def config(self, guild):
        async with self.lock:
            return await self._config(guild)

    async def save(self, guild, expected, config):
        validate(config)
        async with self.transaction(guild):
            revision, _ = await self._config(guild)
            if revision != expected:
                raise ValueError("Verification settings changed. Refresh before saving again.")
            revision = uuid.uuid4().hex
            await self.execute(
                "INSERT INTO verification_settings VALUES (?,?,?) ON CONFLICT "
                "(guild) DO UPDATE SET revision=excluded.revision,data=excluded.data",
                (guild, revision, json.dumps(config)),
            )
        return revision

    async def enqueue_join(self, member):
        joined = member.joined_at.timestamp() if member.joined_at else time.time()
        async with self.transaction(member.guild.id):
            await self.execute(
                "INSERT INTO verification_joins(guild,member,joined,retry_at) "
                "VALUES (?,?,?,0) ON CONFLICT(guild,member) DO UPDATE SET "
                "joined=excluded.joined,retry_at=0,error=''",
                (member.guild.id, member.id, joined),
            )

    async def dashboard_draft(self, guild):
        async with self.lock:
            source, live = await self._config(guild)
            row = await self.execute(
                "SELECT revision,source_revision,data FROM "
                "verification_dashboard_drafts WHERE guild=?",
                (guild,),
            )
            return (
                (row[0], row[1], defaults() | json.loads(row[2])) if row else (None, source, live)
            )

    async def save_dashboard_draft(self, guild, expected, source, config):
        validate(config)
        async with self.transaction(guild):
            current, _ = await self._config(guild)
            row = await self.execute(
                "SELECT revision FROM verification_dashboard_drafts WHERE guild=?", (guild,)
            )
            if current != source or (row[0] if row else None) != expected:
                raise ValueError("Welcome settings changed. Reload before saving this draft.")
            revision = uuid.uuid4().hex
            await self.execute(
                "INSERT INTO verification_dashboard_drafts VALUES (?,?,?,?) ON CONFLICT(guild) "
                "DO UPDATE SET revision=excluded.revision,source_revision=excluded.source_revision,"
                "data=excluded.data",
                (guild, revision, source, json.dumps(config)),
            )
        return revision

    async def clear_dashboard_draft(self, guild, expected):
        async with self.transaction(guild):
            await self.execute(
                "DELETE FROM verification_dashboard_drafts WHERE guild=? AND revision=?",
                (guild, expected),
            )

    async def pending_join(self, guild, member, joined):
        async with self.lock:
            row = await self.execute(
                "SELECT joined FROM verification_joins WHERE guild=? AND member=?", (guild, member)
            )
            return row is not None and (joined is None or abs(row[0] - joined) < 1)

    async def journey_post(self, guild):
        async with self.lock:
            row = await self.execute(
                "SELECT channel,message FROM verification_journey_posts WHERE guild=?", (guild,)
            )
            return tuple(row) if row else (0, 0)

    async def save_journey_post(self, guild, channel, message):
        async with self.transaction(guild):
            await self.execute(
                "INSERT INTO verification_journey_posts VALUES (?,?,?) ON CONFLICT(guild) "
                "DO UPDATE SET channel=excluded.channel,message=excluded.message",
                (guild, channel, message),
            )

    async def joins(self):
        async with self.lock:
            return await self.execute(
                "SELECT guild,member,joined FROM verification_joins WHERE retry_at<=? LIMIT 50",
                (time.time(),),
                many=True,
            )

    async def finish_join(self, guild, member, *, error=None):
        async with self.transaction(guild):
            if error is None:
                await self.execute(
                    "DELETE FROM verification_joins WHERE guild=? AND member=?", (guild, member)
                )
            else:
                await self.execute(
                    "UPDATE verification_joins SET retry_at=?,error=? WHERE guild=? AND member=?",
                    (time.time() + 60, str(error)[:500], guild, member),
                )
