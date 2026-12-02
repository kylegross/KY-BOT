"""Durable role configuration, bulk work, join timers and activity history."""

import json
import time
import uuid

from ky_bot.askdm.store import Store as Connection

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS role_settings (guild BIGINT PRIMARY KEY, "
    "revision TEXT NOT NULL, config TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS role_jobs (id TEXT PRIMARY KEY, guild BIGINT NOT NULL, "
    "actor BIGINT NOT NULL, state TEXT NOT NULL, created DOUBLE PRECISION NOT NULL, "
    "data TEXT NOT NULL, lease TEXT NOT NULL, lease_until DOUBLE PRECISION NOT NULL)",
    "CREATE UNIQUE INDEX IF NOT EXISTS role_jobs_active ON role_jobs(guild) WHERE state='running'",
    "CREATE TABLE IF NOT EXISTS role_pending (guild BIGINT NOT NULL, member BIGINT NOT NULL, "
    "rule TEXT NOT NULL, joined DOUBLE PRECISION NOT NULL, due DOUBLE PRECISION NOT NULL, "
    "PRIMARY KEY(guild,member,rule))",
    "CREATE TABLE IF NOT EXISTS role_history (id TEXT PRIMARY KEY, guild BIGINT NOT NULL, "
    "actor BIGINT NOT NULL, created DOUBLE PRECISION NOT NULL, "
    "kind TEXT NOT NULL, data TEXT NOT NULL)",
    "CREATE INDEX IF NOT EXISTS role_history_guild ON role_history(guild,created)",
)


def defaults():
    return dict(autoroles=[], panels=[])


class Store(Connection):
    @classmethod
    async def open(cls, path, database_url=None):
        connection = await Connection.open(path, database_url)
        store = cls(connection.db, connection.postgres)
        try:
            async with store.transaction(0):
                for sql in SCHEMA:
                    await store.execute(sql)
        except BaseException:
            await store.db.close()
            raise
        return store

    async def config(self, guild):
        async with self.lock:
            return await self._config(guild)

    async def _config(self, guild):
        row = await self.execute(
            "SELECT revision,config FROM role_settings WHERE guild=?", (guild,)
        )
        return (row[0], defaults() | json.loads(row[1])) if row else (None, defaults())

    async def save(self, guild, expected, config):
        async with self.transaction(guild):
            revision, _ = await self._config(guild)
            if revision != expected:
                raise ValueError("Role settings changed. Refresh this menu and try again.")
            revision = uuid.uuid4().hex
            await self.execute(
                "INSERT INTO role_settings VALUES (?,?,?) ON CONFLICT(guild) DO UPDATE "
                "SET revision=excluded.revision,config=excluded.config",
                (guild, revision, json.dumps(config)),
            )
        return revision

    async def history(self, guild, actor, kind, data):
        async with self.lock:
            await self.execute(
                "INSERT INTO role_history VALUES (?,?,?,?,?,?)",
                (uuid.uuid4().hex, guild, actor, time.time(), kind, json.dumps(data)),
            )

    async def recent(self, guild, offset=0):
        async with self.lock:
            rows = await self.execute(
                "SELECT actor,created,kind,data FROM role_history WHERE guild=? "
                "ORDER BY created DESC,id DESC LIMIT 4 OFFSET ?",
                (guild, offset),
                many=True,
            )
            jobs = await self.execute(
                "SELECT id,actor,state,created,data FROM role_jobs WHERE guild=? "
                "ORDER BY created DESC,id DESC LIMIT 4 OFFSET ?",
                (guild, offset),
                many=True,
            )
        return rows, jobs

    async def create_job(self, guild, actor, data):
        token = uuid.uuid4().hex
        async with self.transaction(guild):
            if await self.execute(
                "SELECT id FROM role_jobs WHERE guild=? AND state='running'", (guild,)
            ):
                raise ValueError(
                    "A role operation is already running. Open Role History to review it."
                )
            await self.execute(
                "INSERT INTO role_jobs VALUES (?,?,?,?,?,?,?,?)",
                (token, guild, actor, "running", time.time(), json.dumps(data), "", 0),
            )
        return token

    async def job(self, guild, token):
        async with self.lock:
            row = await self.execute(
                "SELECT actor,state,data FROM role_jobs WHERE guild=? AND id=?", (guild, token)
            )
        return (row[0], row[1], json.loads(row[2])) if row else None

    async def cancel(self, guild, token):
        async with self.lock:
            await self.execute(
                "UPDATE role_jobs SET state='cancelled' WHERE guild=? AND id=? AND state='running'",
                (guild, token),
            )

    async def owns(self, token, lease):
        async with self.lock:
            return bool(
                await self.execute(
                    "SELECT id FROM role_jobs WHERE id=? AND lease=? AND state='running'",
                    (token, lease),
                )
            )

    async def clear_rule(self, guild, rule):
        async with self.lock:
            await self.execute("DELETE FROM role_pending WHERE guild=? AND rule=?", (guild, rule))

    async def claim(self):
        now = time.time()
        async with self.transaction(0):
            row = await self.execute(
                "SELECT id,guild,actor,data FROM role_jobs WHERE state='running' "
                "AND lease_until<? ORDER BY lease_until,created LIMIT 1",
                (now,),
            )
            if row is None:
                return None
            lease = uuid.uuid4().hex
            await self.execute(
                "UPDATE role_jobs SET lease=?,lease_until=? WHERE id=?",
                (lease, now + 300, row[0]),
            )
        return row[0], row[1], row[2], json.loads(row[3]), lease

    async def progress(self, token, lease, data, *, done=False, release=False):
        async with self.lock:
            # Cancellation is never overwritten by a worker finishing an in-flight request.
            await self.execute(
                "UPDATE role_jobs SET data=?,state=CASE WHEN state='running' THEN ? "
                "ELSE state END, "
                "lease_until=? WHERE id=? AND lease=?",
                (
                    json.dumps(data),
                    "complete" if done else "running",
                    0 if done else time.time() if release else time.time() + 300,
                    token,
                    lease,
                ),
            )

    async def pending(self):
        async with self.lock:
            return await self.execute(
                "SELECT guild,member,rule,joined,due FROM role_pending "
                "WHERE ABS(due)<=? ORDER BY ABS(due) LIMIT 25",
                (time.time(),),
                many=True,
            )

    async def schedule(self, guild, member, rule, joined, due):
        async with self.lock:
            await self.execute(
                "INSERT INTO role_pending VALUES (?,?,?,?,?) ON CONFLICT(guild,member,rule) "
                "DO UPDATE SET joined=excluded.joined,due=excluded.due",
                (guild, member, rule, joined, due),
            )

    async def forget(self, guild, member, rule):
        async with self.lock:
            await self.execute(
                "DELETE FROM role_pending WHERE guild=? AND member=? AND rule=?",
                (guild, member, rule),
            )
