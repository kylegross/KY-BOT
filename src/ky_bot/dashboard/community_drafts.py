"""Persistent dashboard drafts, kept separate from live feature configuration."""

import json
import uuid

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS community_dashboard_drafts (guild BIGINT NOT NULL, "
    "feature TEXT NOT NULL, entry BIGINT NOT NULL, revision TEXT NOT NULL, "
    "base_revision TEXT, data TEXT NOT NULL, PRIMARY KEY(guild,feature,entry))"
)


class Drafts:
    def __init__(self, store, feature):
        self.store, self.feature = store, feature

    async def ensure(self):
        async with self.store.lock:
            await self.store.execute(SCHEMA)

    async def get(self, guild, entry):
        await self.ensure()
        async with self.store.lock:
            row = await self.store.execute(
                "SELECT revision,base_revision,data FROM community_dashboard_drafts "
                "WHERE guild=? AND feature=? AND entry=?",
                (guild, self.feature, entry),
            )
        return dict(revision=row[0], base_revision=row[1], data=json.loads(row[2])) if row else None

    async def entries(self, guild):
        await self.ensure()
        async with self.store.lock:
            rows = await self.store.execute(
                "SELECT entry FROM community_dashboard_drafts WHERE guild=? AND feature=?",
                (guild, self.feature),
                many=True,
            )
        return [row[0] for row in rows]

    async def save(self, guild, entry, expected, base_revision, data):
        await self.ensure()
        transaction = (
            self.store.transaction()
            if self.feature in {"confessions", "advice"}
            else self.store.transaction(guild)
        )
        async with transaction:
            live = (
                await self.store._config(guild, entry)
                if self.feature in {"confessions", "advice"}
                else await self.store._config(guild)
            )
            if live[0] != base_revision:
                raise ValueError("Live settings changed. Reload and review before saving.")
            row = await self.store.execute(
                "SELECT revision FROM community_dashboard_drafts "
                "WHERE guild=? AND feature=? AND entry=?",
                (guild, self.feature, entry),
            )
            if (row[0] if row else None) != expected:
                raise ValueError("This draft changed. Reload before saving again.")
            revision = uuid.uuid4().hex
            await self.store.execute(
                "INSERT INTO community_dashboard_drafts "
                "(guild,feature,entry,revision,base_revision,data) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(guild,feature,entry) DO UPDATE SET revision=excluded.revision, "
                "base_revision=excluded.base_revision,data=excluded.data",
                (guild, self.feature, entry, revision, base_revision, json.dumps(data)),
            )
        return revision

    async def delete(self, guild, entry, revision):
        async with self.store.lock:
            await self.store.execute(
                "DELETE FROM community_dashboard_drafts WHERE guild=? AND feature=? "
                "AND entry=? AND revision=?",
                (guild, self.feature, entry, revision),
            )
