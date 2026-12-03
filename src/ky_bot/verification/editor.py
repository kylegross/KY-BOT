"""Use the full shared embed editor for every verification message design."""

import asyncio

import discord

from ky_bot.custom_embeds.artwork import standard_image
from ky_bot.custom_embeds.model import render, validate
from ky_bot.custom_embeds.views import Session
from ky_bot.views.menu_context import private_parent

from .model import design


class Designs:
    def __init__(self, cog):
        self.cog = cog

    async def get(self, guild, key):
        revision, config = await self.cog.store.config(guild)
        panel = design(config, key, published=False)
        data = panel["appearance"]
        for kind in ("header", "footer"):
            if data[kind] is None and panel["use_" + kind]:
                data[kind] = standard_image(kind, data[kind + "_finish"])
        return dict(
            id=key,
            revision=revision,
            draft=data,
            published=None,
            deleted=False,
            message=0,
            channel=0,
            name=data["name"],
        )

    async def save(self, guild, key, expected, **changes):
        async with self.cog.tickets.config_lock:
            return await self._save(guild, key, expected, **changes)

    async def _save(self, guild, key, expected, **changes):
        revision, config = await self.cog.store.config(guild)
        if revision != expected:
            raise ValueError("Verification settings changed. Reopen this editor before saving.")
        panel = design(config, key, published=False)
        data = (await self.get(guild, key))["draft"] | changes
        validate(data, publish=False)
        for kind in ("header", "footer"):
            if kind in changes:
                panel["use_" + kind] = changes[kind] is not None
                panel[kind + "_mode"] = "custom" if changes[kind] is not None else "none"
            if data[kind] == standard_image(kind, data[kind + "_finish"]):
                data[kind] = None
                panel[kind + "_mode"] = "ky"
        panel["appearance"] = data
        if key == "rules" and "body" in changes:
            config["rules_list"] = None
        config["panels"][key] = panel
        return await self.cog.store.save(guild, expected, config)


class EditorAdapter:
    def __init__(self, cog, parent, owner, key):
        self.verification, self.bot, self.parent = cog, cog.bot, parent
        self.store = Designs(cog)
        self.owner, self.key = owner, key
        self.locks = {}

    def lock(self, key):
        return self.locks.setdefault(key, asyncio.Lock())

    async def post(self, target, data, *, private=False):
        view, files = await asyncio.to_thread(render, data)
        back = discord.ui.Button(label="Back")

        async def return_to(i):
            from .views import open_menu

            if i.user.id != self.owner:
                return
            await open_menu(
                self.verification,
                i,
                private_parent(self.parent, i),
                page="design",
                selected=self.key,
            )

        back.callback = return_to
        # Separate preview navigation from the member-facing design.
        view.add_item(discord.ui.ActionRow(back))
        try:
            return await target.send(
                view=view,
                files=files,
                ephemeral=private,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        finally:
            for file in files:
                file.close()


async def open_editor(cog, i, parent, key):
    from .views import open_menu

    adapter = EditorAdapter(cog, parent, i.user.id, key)

    async def return_to(event):
        await open_menu(cog, event, parent, page="design", selected=key)

    session = Session(adapter, i.user.id, i.guild_id, key, parent=parent, return_to=return_to)
    session.appearance_only = True
    session.return_label = "VERIFICATION PANEL SETUP"
    await session.show(i)
