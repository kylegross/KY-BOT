"""Owner-bound automation drafts and one-use cleanup reviews on the settings database."""

import json
import time
import uuid


class Drafts:
    def __init__(self, connection):
        self.connection = connection

    async def ensure(self):
        await self.connection.execute(
            "CREATE TABLE IF NOT EXISTS automation_dashboard_drafts (guild BIGINT NOT NULL, "
            "owner BIGINT NOT NULL, feature TEXT NOT NULL, entry BIGINT NOT NULL, "
            "revision TEXT NOT NULL, source TEXT NOT NULL, data TEXT NOT NULL, "
            "PRIMARY KEY(guild,owner,feature,entry))"
        )
        await self.connection.execute(
            "CREATE TABLE IF NOT EXISTS automation_cleanup_reviews (token TEXT PRIMARY KEY, "
            "guild BIGINT NOT NULL, owner BIGINT NOT NULL, expires DOUBLE PRECISION NOT NULL, "
            "state TEXT NOT NULL, data TEXT NOT NULL)"
        )

    async def get(self, guild, owner, feature, entry):
        await self.ensure()
        async with self.connection.execute(
            "SELECT revision,source,data FROM automation_dashboard_drafts "
            "WHERE guild=? AND owner=? AND feature=? AND entry=?",
            (guild, owner, feature, entry),
        ) as cursor:
            row = await cursor.fetchone()
        return dict(revision=row[0], source=row[1], data=json.loads(row[2])) if row else None

    async def save(self, guild, owner, feature, entry, expected, source, data):
        await self.ensure()
        revision = uuid.uuid4().hex
        values = (guild, owner, feature, entry, revision, source, json.dumps(data))
        if expected:
            sql = (
                "UPDATE automation_dashboard_drafts SET revision=?,source=?,data=? "
                "WHERE guild=? AND owner=? AND feature=? AND entry=? AND revision=? "
                "RETURNING revision"
            )
            values = (revision, source, json.dumps(data), guild, owner, feature, entry, expected)
        else:
            sql = (
                "INSERT INTO automation_dashboard_drafts VALUES(?,?,?,?,?,?,?) "
                "ON CONFLICT(guild,owner,feature,entry) DO NOTHING RETURNING revision"
            )
        async with self.connection.execute(sql, values) as cursor:
            if not await cursor.fetchone():
                raise ValueError("This draft changed. Reload before saving.")
        return revision

    async def delete(self, guild, owner, feature, entry, expected):
        async with self.connection.execute(
            "DELETE FROM automation_dashboard_drafts WHERE guild=? AND owner=? AND feature=? "
            "AND entry=? AND revision=? RETURNING revision",
            (guild, owner, feature, entry, expected),
        ) as cursor:
            if not await cursor.fetchone():
                raise ValueError("This draft changed. Reload before discarding it.")

    async def review(self, guild, owner, data):
        await self.ensure()
        token = uuid.uuid4().hex
        await self.connection.execute(
            "DELETE FROM automation_cleanup_reviews WHERE expires<?", (time.time(),)
        )
        await self.connection.execute(
            "INSERT INTO automation_cleanup_reviews VALUES(?,?,?,?,?,?)",
            (token, guild, owner, time.time() + 600, "pending", json.dumps(data)),
        )
        return token

    async def reviewed(self, token, guild, owner):
        await self.ensure()
        async with self.connection.execute(
            "SELECT data FROM automation_cleanup_reviews WHERE token=? AND guild=? AND owner=? "
            "AND expires>? AND state='pending'",
            (token, guild, owner, time.time()),
        ) as cursor:
            row = await cursor.fetchone()
        if not row:
            raise ValueError("This cleanup review expired or was used. Review the cleanup again.")
        return json.loads(row[0])

    async def claim(self, token, guild, owner):
        async with self.connection.execute(
            "UPDATE automation_cleanup_reviews SET state='running' WHERE token=? AND guild=? "
            "AND owner=? AND expires>? AND state='pending' RETURNING token",
            (token, guild, owner, time.time()),
        ) as cursor:
            if not await cursor.fetchone():
                raise ValueError("This cleanup was already confirmed or expired.")
