"""Use the full shared embed editor for every verification message design."""

import asyncio

import discord

from ky_bot.custom_embeds.artwork import standard_image
from ky_bot.custom_embeds.model import render, validate
from ky_bot.custom_embeds.views import Session
from ky_bot.views.menu_context import private_parent

from .model import design, rules_body
from .model import validate as validate_verification


class Designs:
    def __init__(self, cog):
        self.cog = cog

    async def get(self, guild, key):
        revision, config = await self.cog.store.config(guild)
        panel = design(config, key, published=False)
        data = panel["appearance"]
        if key in {"rules", "entry_rules"} and rules_body(config) is not None:
            data["body"] = rules_body(config)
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
            rules=config.get("rules_list"),
            rules_style=config.get("rules_list_style", "numbered"),
            rules_marker=config.get("rules_marker", "→"),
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
        if key in {"rules", "entry_rules"} and "body" in changes:
            config["rules_list"] = None
        config["panels"][key] = panel
        return await self.cog.store.save(guild, expected, config)


class EditorAdapter:
    def __init__(self, cog, parent, owner, key):
        self.verification, self.bot, self.parent = cog, cog.bot, parent
        self.store = Designs(cog)
        self.owner, self.key = owner, key
        self.structured_rules = key in {"rules", "entry_rules"}
        self.locks = {}

    def extend_editor(self, view, session):
        if not self.structured_rules or session.page not in {"main", "content"}:
            return
        view.text(
            "**SERVER RULES**\nOne shared rules list for verification and the optional "
            "permanent post. Edit the rules here; artwork controls below style this same panel."
        )

        async def save(i, **changes):
            if not await session.allowed(i):
                return
            async with self.verification.tickets.config_lock:
                revision, config = await self.verification.store.config(session.guild)
                if revision != session.row["revision"]:
                    raise ValueError("Settings changed. Reopen the rules editor before saving.")
                config.update(changes)
                validate_verification(config)
                await self.verification.store.save(session.guild, revision, config)
            await session.show(i, session.page, "Rules list saved as a draft.")

        async def edit(i):
            if not await session.allowed(i):
                return
            rules = session.row["rules"]
            if rules is None:
                rules = session.row["draft"]["body"].splitlines()
            modal = discord.ui.Modal(title="Edit server rules")
            content = discord.ui.TextInput(
                label="One rule per line · numbering is automatic",
                style=discord.TextStyle.paragraph,
                default="\n".join(rules),
                max_length=3000,
            )
            marker = discord.ui.TextInput(
                label="Custom marker · used with Custom format",
                default=session.row["rules_marker"],
                required=False,
                max_length=30,
            )
            modal.add_item(content)
            modal.add_item(marker)

            async def submit(event):
                await event.response.defer()
                await save(
                    event,
                    rules_list=[
                        line.strip() for line in content.value.splitlines() if line.strip()
                    ],
                    rules_marker=marker.value,
                )

            modal.on_submit = submit
            await i.response.send_modal(modal)

        edit_button = discord.ui.Button(label="Edit rules list")
        edit_button.callback = edit
        view.row(
            "**RULES LIST**\nAdd or edit one rule per line, without typing numbers.", edit_button
        )
        formats = discord.ui.Select(
            placeholder="Rules list format",
            options=[
                discord.SelectOption(
                    label=label, value=value, default=session.row["rules_style"] == value
                )
                for value, label in (
                    ("numbered", "Numbered: 1. 2. 3."),
                    ("bullets", "Bullets: •"),
                    ("arrows", "Arrows: →"),
                    ("dashes", "Dashes: —"),
                    ("custom", "Custom marker"),
                    ("plain", "Plain lines"),
                )
            ],
        )

        async def change_format(i):
            await i.response.defer()
            changes = {"rules_list_style": formats.values[0]}
            if session.row["rules"] is None:
                changes["rules_list"] = [
                    line.strip()
                    for line in session.row["draft"]["body"].splitlines()
                    if line.strip()
                ]
            await save(i, **changes)

        formats.callback = change_format
        view.panel.add_item(discord.ui.ActionRow(formats))

    def lock(self, key):
        return self.locks.setdefault(key, asyncio.Lock())

    async def post(self, target, data, *, private=False):
        if (
            self.key in {"rules", "entry_rules", "journey"}
            and getattr(self, "guild", None) is not None
        ):
            from .panels import render_panel

            _, config = await self.verification.store.config(self.guild.id)
            config["panels"][self.key] = design(config, self.key, published=False)
            config["panels"][self.key]["appearance"] = data
            config["published_panels"] = config["panels"]
            view, files = await asyncio.to_thread(render_panel, self.key, config, self.guild)
        else:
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
    adapter.guild = i.guild

    async def return_to(event):
        await open_menu(cog, event, parent, page="design", selected=key)

    session = Session(adapter, i.user.id, i.guild_id, key, parent=parent, return_to=return_to)
    session.appearance_only = True
    session.return_label = (
        "RULES SETUP" if key in {"rules", "entry_rules"} else "WELCOME PANEL DESIGN"
    )
    await session.show(i)
