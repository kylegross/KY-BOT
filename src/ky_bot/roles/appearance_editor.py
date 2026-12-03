"""Adapt the shared embed editor to a saved role menu’s appearance settings."""

import asyncio
import copy

from ky_bot.custom_embeds.artwork import standard_image
from ky_bot.custom_embeds.model import validate
from ky_bot.custom_embeds.views import Session

from .panels import upgrade


class Store:
    def __init__(self, roles):
        self.roles = roles

    async def get(self, guild, ident):
        revision, config = await self.roles.store.config(guild)
        panel = next((p for p in config["panels"] if p["id"] == ident), None)
        if panel is None:
            raise ValueError("This role menu is no longer available.")
        panel = upgrade(panel)
        data = copy.deepcopy(panel["appearance"])
        data["body"] = panel["description"]
        for kind in ("header", "footer"):
            if panel[kind + "_mode"] == "ky":
                data[kind] = standard_image(kind, data[kind + "_finish"])
        return dict(
            revision=revision,
            draft=data,
            published=None,
            deleted=False,
            message=0,
            channel=0,
            name=panel["name"],
        )

    async def save(self, guild, ident, expected, **changes):
        revision, config = await self.roles.store.config(guild)
        if revision != expected:
            raise ValueError("Role settings changed. Refresh before editing again.")
        data = validate((await self.get(guild, ident))["draft"] | changes)
        panel = next(p for p in config["panels"] if p["id"] == ident)
        for kind in ("header", "footer"):
            if kind in changes:
                panel[kind + "_mode"] = (
                    "none"
                    if changes[kind] is None
                    else (
                        "ky"
                        if changes[kind] == standard_image(kind, data[kind + "_finish"])
                        else "custom"
                    )
                )
            if data[kind] == standard_image(kind, data[kind + "_finish"]):
                data[kind] = None
        if changes.get("footer_image_text"):
            panel["footer_content"] = "text"
        panel["appearance"] = data
        if "body" in changes:
            panel["description"] = changes["body"]
        from .panels import validate as validate_panel

        panel = validate_panel(panel)
        config["panels"] = [panel if item["id"] == ident else item for item in config["panels"]]
        return await self.roles.store.save(guild, expected, config)


async def open_editor(roles_session, i):
    from types import SimpleNamespace

    from ky_bot.views.menu_context import private_parent

    from .panels import render

    await roles_session.save_entry("panels", roles_session.panel)
    locks = {}
    adapter = SimpleNamespace(
        bot=roles_session.cog.bot,
        store=Store(roles_session.cog),
        key=roles_session.panel["id"],
        lock=lambda ident: locks.setdefault(ident, asyncio.Lock()),
    )

    async def return_to(event):
        if not event.response.is_done():
            await event.response.defer()
        roles_session.revision, roles_session.config = await roles_session.cog.store.config(
            roles_session.guild.id
        )
        roles_session.panel = next(
            p for p in roles_session.config["panels"] if p["id"] == adapter.key
        )
        roles_session.parent = (
            private_parent(roles_session.parent, event)
            if getattr(event.message.flags, "ephemeral", False)
            else roles_session.parent
        )
        await roles_session.show(event, "panel")

    async def post(target, data, *, private=False):
        import discord

        _, config = await roles_session.cog.store.config(roles_session.guild.id)
        panel = upgrade(next(p for p in config["panels"] if p["id"] == adapter.key))
        panel["appearance"] = data
        panel["description"] = data["body"]
        view, files = await asyncio.to_thread(render, panel, preview=True)
        for item in view.walk_children():
            if hasattr(item, "disabled"):
                item.disabled = True
            elif hasattr(item, "item"):
                item.item.disabled = True
        back = discord.ui.Button(label="Back")
        back.callback = return_to
        view.add_item(discord.ui.ActionRow(back))
        try:
            await target.send(
                view=view,
                files=files,
                ephemeral=private,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        finally:
            for file in files:
                file.close()

    adapter.post = post
    session = Session(
        adapter,
        roles_session.owner,
        roles_session.guild.id,
        adapter.key,
        parent=roles_session.parent,
        return_to=return_to,
    )
    session.appearance_only = True
    session.return_label = "ROLE MENU SETUP"
    await session.show(i)
