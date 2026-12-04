"""Command Center entry point and persistent role automation lifecycle."""

import asyncio
import copy
import io
import logging
from types import SimpleNamespace

import discord
from discord.ext import commands, tasks

from ky_bot.design.menu_design import default_profile, render_menu
from ky_bot.views.media import NoAltMediaGalleryItem
from ky_bot.views.menu_context import defer_menu, menu_parent

from .panels import RoleButton
from .service import Service
from .store import Store
from .views import PublicRoles, Session

log = logging.getLogger(__name__)


class RoleManagement(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.page_locks = {}

    async def cog_load(self):
        self.store = await Store.open(
            self.bot.settings.database_path, self.bot.settings.database_url
        )
        self.service = Service(self.bot, self.store)
        self.bot.add_dynamic_items(PublicRoles, RoleButton)
        self.work.start()

    async def cog_unload(self):
        self.work.cancel()
        task = self.work.get_task()
        if task:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self.bot.remove_dynamic_items(PublicRoles, RoleButton)
        await self.store.db.close()

    async def open_menu(self, i, *, command_center=None, page="home"):
        parent = menu_parent(command_center, i)
        if parent is None or not await parent.interaction_check(i):
            return
        await defer_menu(i, parent)
        session = Session(self, parent, i)
        session.entry_page = page
        await session.show(i, page)

    @commands.Cog.listener()
    async def on_member_join(self, member):
        await self.service.enqueue_join(member)

    @commands.Cog.listener()
    async def on_member_update(self, before, after):
        if before.pending and not after.pending:
            await self.service.enqueue_join(after, screening_completed=True)

    @tasks.loop(seconds=5)
    async def work(self):
        try:
            job = await self.store.claim()
            if job:
                await self.service.run_batch(job)
            for pending in await self.store.pending():
                await self.service.autorole(pending)
        except Exception:
            log.exception("Role Management background work failed; pending work remains saved")

    @work.before_loop
    async def before_work(self):
        await self.bot.wait_until_ready()

    async def publish(self, session, draft):
        if "categories" in draft:
            return await self.publish_role_menu(session, draft)
        panel = copy.deepcopy(draft)
        roles = await self.service.checked_roles(
            session.guild, session.owner, panel["roles"], public=True
        )
        channel = session.guild.get_channel(panel["channel"])
        if not isinstance(channel, discord.TextChannel):
            raise ValueError("Choose a text channel in this server.")
        permissions = channel.permissions_for(session.guild.me)
        if not all(
            getattr(permissions, key)
            for key in (
                "view_channel",
                "send_messages",
                "embed_links",
                "attach_files",
                "read_message_history",
            )
        ):
            raise ValueError(
                "KY BOT needs View Channel, Send Messages, Embed Links, Attach Files "
                "and Read Message History in the publishing channel."
            )
        profile = default_profile("settings:roles") | dict(title=panel["title"])
        header, footer = await asyncio.to_thread(render_menu, profile, panel["title"])
        view = discord.ui.LayoutView(timeout=None)
        container = discord.ui.Container(accent_colour=0xD6E2F3)
        container.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://self_roles_header.png"))
        )
        container.add_item(
            discord.ui.TextDisplay(
                "Choose one role below." if panel["single"] else "Choose one or more roles below."
            )
        )
        container.add_item(
            discord.ui.TextDisplay(
                "-# Your selection replaces your choices from this menu. Clear the selection "
                "to remove all roles offered here. Other roles are preserved."
            )
        )
        container.add_item(
            discord.ui.ActionRow(
                PublicRoles(
                    panel["id"],
                    single=panel["single"],
                    options=[
                        discord.SelectOption(label=role.name[:100], value=str(role.id))
                        for role in roles
                    ],
                )
            )
        )
        container.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://self_roles_footer.png"))
        )
        view.add_item(container)
        attachments = [
            discord.File(io.BytesIO(header), filename="self_roles_header.png"),
            discord.File(io.BytesIO(footer), filename="self_roles_footer.png"),
        ]
        message, created = None, False
        try:
            revision, config = await self.store.config(session.guild.id)
            if revision != session.revision:
                raise ValueError("Role settings changed. Refresh before publishing this menu.")
            saved = next((p for p in config["panels"] if p["id"] == panel["id"]), None)
            if saved and saved["message"] and saved["channel"] == channel.id:
                try:
                    message = await channel.fetch_message(saved["message"])
                except discord.NotFound:
                    pass
            if message:
                await message.edit(
                    content=None,
                    embeds=[],
                    view=view,
                    attachments=attachments,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            else:
                message = await channel.send(
                    view=view, files=attachments, allowed_mentions=discord.AllowedMentions.none()
                )
                created = True
            panel.update(message=message.id, channel=channel.id, actor=session.owner)
            panel["published"] = dict(
                roles=panel["roles"], single=panel["single"], actor=session.owner
            )
            await session.save_entry("panels", panel)
            session.panel = panel
        except BaseException:
            if created and message:
                try:
                    await message.delete()
                except discord.HTTPException:
                    log.warning("Could not remove inactive role panel %s", message.id)
            raise
        finally:
            for attachment in attachments:
                attachment.close()
            view.stop()

    async def publish_role_menu(self, session, draft):
        from ky_bot.admin_functions.autoreact.service import parse_emojis

        from .panels import render, validate

        panel = validate(draft, publish=True)
        await self.service.checked_roles(session.guild, session.owner, panel["roles"], public=True)
        for key in ("required_roles", "blocked_roles"):
            if any(session.guild.get_role(ident) is None for ident in panel[key]):
                raise ValueError("Choose eligibility roles from this server.")
        for group in panel["categories"]:
            for item in group["choices"]:
                emojis = parse_emojis(item["emoji"], session.guild)
                if len(emojis) != 1:
                    raise ValueError("Choose exactly one emoji for each choice.")
                item["emoji"] = emojis[0]
        channel = session.guild.get_channel(panel["channel"])
        if not isinstance(channel, discord.TextChannel):
            raise ValueError("Choose a text channel in this server.")
        permissions = channel.permissions_for(session.guild.me)
        required = [
            "view_channel",
            "send_messages",
            "embed_links",
            "attach_files",
            "read_message_history",
        ]
        if panel["style"] == "reactions":
            required += ["add_reactions", "manage_messages"]
        if not all(getattr(permissions, key) for key in required):
            raise ValueError(
                "KY BOT needs channel, message, file and history access. "
                "Reaction menus also need Add Reactions and Manage Messages."
            )
        revision, config = await self.store.config(session.guild.id)
        if revision != session.revision:
            raise ValueError("Role settings changed. Refresh before publishing.")
        saved = next((p for p in config["panels"] if p["id"] == panel["id"]), None)
        message, created = None, False
        if saved and saved["message"] and saved["channel"] == channel.id:
            try:
                message = await channel.fetch_message(saved["message"])
            except discord.NotFound:
                pass
        view, files = await asyncio.to_thread(render, panel)
        try:
            if message:
                await message.edit(
                    content=None,
                    embeds=[],
                    view=view,
                    attachments=files,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            else:
                message = await channel.send(
                    view=view, files=files, allowed_mentions=discord.AllowedMentions.none()
                )
                created = True
            # Seed reactions before activating the new snapshot. Ignore setup events.
            previous = (saved or {}).get("published", {})
            if not created and previous.get("style") == "reactions":
                if not permissions.manage_messages:
                    raise ValueError("KY BOT needs Manage Messages to update a reaction menu.")
                await message.clear_reactions()
            if panel["style"] == "reactions":
                wanted = [
                    item["emoji"] for group in panel["categories"] for item in group["choices"]
                ]
                for emoji in wanted:
                    await message.add_reaction(emoji)
            panel.update(message=message.id, actor=session.owner)
            panel["published"] = {
                key: copy.deepcopy(value)
                for key, value in panel.items()
                if key not in {"published", "message", "channel"}
            }
            await session.save_entry("panels", panel)
            session.panel = panel
        except BaseException:
            if created and message:
                await message.delete()
            raise
        finally:
            view.stop()
            for file in files:
                file.close()

    async def role_page(self, interaction, ident, page):
        from .panels import render

        lock = self.page_locks.setdefault((interaction.guild_id, ident), asyncio.Lock())
        async with lock:
            offer = await self.service.role_offer(interaction, ident)
            view, files = await asyncio.to_thread(render, offer, page)
            try:
                await interaction.message.edit(
                    view=view, attachments=files, allowed_mentions=discord.AllowedMentions.none()
                )
            finally:
                view.stop()
                for file in files:
                    file.close()

    async def role_reaction(self, payload, *, assigned):
        from ky_bot.admin_functions.autoreact.service import emoji_key

        if not payload.guild_id or payload.user_id == self.bot.user.id:
            return
        guild = self.bot.get_guild(payload.guild_id)
        if guild is None:
            return
        _, config = await self.store.config(guild.id)
        panel = next(
            (
                p
                for p in config["panels"]
                if p.get("message") == payload.message_id
                and p.get("channel") == payload.channel_id
                and p["enabled"]
            ),
            None,
        )
        if not panel:
            return
        offer = panel.get("published", {})
        if offer.get("style") != "reactions":
            return
        item = next(
            (
                item
                for group in offer["categories"]
                for item in group["choices"]
                if emoji_key(item["emoji"]) == emoji_key(str(payload.emoji))
            ),
            None,
        )
        if item is None:
            return
        try:
            member = await guild.fetch_member(payload.user_id)
            if member.bot:
                return
            context = SimpleNamespace(
                guild=guild,
                user=member,
                message=SimpleNamespace(id=payload.message_id),
                channel_id=payload.channel_id,
            )
            await self.service.role_choice(context, panel["id"], item["id"], desired=assigned)
            if assigned:
                group = next(group for group in offer["categories"] if item in group["choices"])
                if group["single"]:
                    message = guild.get_channel(payload.channel_id).get_partial_message(
                        payload.message_id
                    )
                    for other in group["choices"]:
                        if other["id"] != item["id"]:
                            await message.remove_reaction(other["emoji"], member)
        except (discord.HTTPException, ValueError):
            log.warning("Self-assign reaction could not be applied", exc_info=True)

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        await self.role_reaction(payload, assigned=True)

    @commands.Cog.listener()
    async def on_raw_reaction_remove(self, payload):
        await self.role_reaction(payload, assigned=False)


async def setup(bot):
    await bot.add_cog(RoleManagement(bot))
