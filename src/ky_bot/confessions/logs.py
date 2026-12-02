"""A single navigation hub for the existing, feature-owned logging settings."""

import base64
from importlib.resources import files

import discord
from discord import app_commands
from discord.ext import commands

from ky_bot.errors import send_private
from ky_bot.services.log_exclusions import CHANNEL_TYPES, LOG_TYPES
from ky_bot.views.media import NoAltMediaGalleryItem
from ky_bot.views.menu_context import defer_menu, display_menu, menu_parent
from ky_bot.views.menu_strips import add_strip, filename
from ky_bot.views.sections import section_dividers

from .cards import uploads
from .command import administrator
from .store import defaults


class Logs(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="logs", description="Open a KY BOT logging menu.")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.choices(
        menu=[
            app_commands.Choice(name="Overview", value="overview"),
            app_commands.Choice(name="Server Activity", value="server"),
            app_commands.Choice(name="Moderation & Safety", value="moderation"),
            app_commands.Choice(name="Community Features", value="community"),
            app_commands.Choice(name="Checklists", value="checklists"),
            app_commands.Choice(name="Tickets", value="tickets"),
            app_commands.Choice(name="Automation", value="automation"),
            app_commands.Choice(name="Channel Exclusions", value="exclusions"),
        ]
    )
    async def logs(self, interaction: discord.Interaction, menu: str = "overview"):
        settings = self.bot.get_cog("ServerSettings")
        if settings is None:
            return await send_private(interaction, "The Logs menu is temporarily unavailable.")
        if menu == "server":
            await defer_menu(interaction)
            await settings.show_settings(interaction, "logging")
            return
        parent = await settings.settings_view(interaction, "overview")
        await self.open_menu(interaction, command_center=parent, category=menu)

    async def open_menu(self, interaction, *, command_center=None, category="overview"):
        command_center = menu_parent(command_center, interaction)
        await administrator(interaction)
        if command_center is not None and hasattr(command_center, "interaction_check"):
            if not await command_center.interaction_check(interaction):
                return
        await defer_menu(interaction, command_center)
        await LogMenu(self, interaction.user.id, interaction.guild_id, command_center).show(
            interaction, category
        )


class LogMenu(discord.ui.LayoutView):
    def __init__(self, cog, owner, guild, parent):
        super().__init__(timeout=600)
        self.cog, self.owner, self.guild, self.parent = cog, owner, guild, parent
        self.exclusion_kind = None
        self.category = "overview"

    async def interaction_check(self, i):
        self.parent = menu_parent(self.parent, i)
        if self.parent is not None and hasattr(self.parent, "interaction_check"):
            if not await self.parent.interaction_check(i):
                return False
        if i.user.id != self.owner or i.guild_id != self.guild:
            await send_private(i, "Open your own Logs menu.")
            return False
        try:
            await administrator(i)
            return True
        except ValueError as error:
            await send_private(i, str(error))
            return False

    async def return_to(self, i):
        replacement = LogMenu(self.cog, self.owner, self.guild, menu_parent(self.parent, i))
        await replacement.show(i, self.category)

    async def show(self, i, category="overview"):
        self.parent = menu_parent(self.parent, i)
        self.category = category
        strip_titles = []
        self.clear_items()
        config = defaults()
        config["header"] = base64.b64encode(
            files("ky_bot.confessions").joinpath("assets", "logs.png").read_bytes()
        ).decode("ascii")
        panel = discord.ui.Container(accent_colour=int(config["color"], 16))
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://confession_header.png"))
        )
        panel.add_item(discord.ui.TextDisplay("Manage destinations and delivery for all logs."))

        def button(label, callback):
            item = discord.ui.Button(label=label)
            item.callback = callback
            return item

        def strip(title):
            strip_titles.append(title)
            add_strip(panel, title)

        def row(title, text, callback, *, group="automation"):
            if category not in {"overview", group}:
                return
            panel.add_item(
                discord.ui.Section(
                    "**" + title + "**\n-# " + text, accessory=button("Manage", callback)
                )
            )

        def feature(name, **kwargs):
            async def open_feature(event):
                self.parent = menu_parent(self.parent, event)
                await administrator(event)
                cog = self.cog.bot.get_cog(name)
                if not cog:
                    return await send_private(event, "This feature is temporarily unavailable.")
                if self.parent is not None:
                    self.parent.back_menu = self
                await cog.open_menu(event, command_center=self.parent, **kwargs)

            return open_feature

        async def server_activity(event):
            await administrator(event)
            await defer_menu(event, self.parent)
            self.parent = menu_parent(self.parent, event)
            self.parent.section = "logging"
            self.parent.back_menu = self
            await self.parent.refresh(event)
            self.stop()

        async def checklist_logs(event):
            from .checklist_logs import ChecklistLogs

            await administrator(event)
            cog = self.cog.bot.get_cog("Checklists")
            if not cog:
                return await send_private(event, "Checklists are temporarily unavailable.")
            self.parent = menu_parent(self.parent, event)
            view = ChecklistLogs(
                cog.service, event.user.id, event.guild_id, parent=self.parent, back_menu=self
            )
            await view.show(event)
            self.stop()

        async def automation_menu(event):
            await defer_menu(event, self.parent)
            await self.show(event, "automation")

        if self.exclusion_kind:
            kind = self.exclusion_kind
            repo = self.cog.bot.server_settings.repository
            selected = await repo.get_log_exclusions(self.guild, kind)
            panel.add_item(
                discord.ui.TextDisplay(
                    f"**{LOG_TYPES[kind]}**\nExclude source channels or categories. "
                    "Threads inherit exclusions from their parent and category."
                    + (
                        "\nOnly joins with an identifiable invite have a source channel."
                        if kind == "members"
                        else ""
                    )
                )
            )
            channel_picker = discord.ui.ChannelSelect(
                placeholder="Choose excluded sources",
                channel_types=list(CHANNEL_TYPES),
                min_values=0,
                max_values=25,
                default_values=[
                    channel for cid in selected if (channel := i.guild.get_channel(cid)) is not None
                ],
            )

            async def save(event):
                await defer_menu(event, self.parent)
                selected = [
                    event.guild.get_channel(channel.id) for channel in channel_picker.values
                ]
                if any(
                    channel is None or channel.type not in CHANNEL_TYPES for channel in selected
                ):
                    return await send_private(event, "Choose a channel or category in this server.")
                await repo.set_log_exclusions(
                    self.guild, [channel.id for channel in selected], kind
                )
                await self.show(event, category)
                await send_private(event, f"{LOG_TYPES[kind]} exclusions saved.")

            channel_picker.callback = save
            panel.add_item(discord.ui.ActionRow(channel_picker))
        elif category == "automation":
            strip("ACTIVITY LOGS")
            for title, name in (
                ("AUTODELETE", "AutoDelete"),
                ("AUTOTHREAD", "AutoThread"),
                ("AUTOREACT", "AutoReact"),
            ):
                row(
                    title,
                    "Open the feature’s activity-log destination and delivery settings.",
                    feature(name),
                )
        elif category != "exclusions":
            if category == "overview":
                strip("SERVER ACTIVITY")
            row(
                "SERVER EVENTS & MEMBERS",
                "Messages, members, roles, bans and invites.",
                server_activity,
                group="server",
            )
            strip("OTHER LOGS")
            row(
                "NSFW FLASH LOGS",
                "Age restriction, optional spoilers and private text-only channel logs.",
                feature("NSFWFlashLogs"),
                group="moderation",
            )
            row(
                "CONFESSIONS",
                "Author logs, approvals and reports.",
                feature("Confessions", logs=True),
                group="community",
            )
            row(
                "ASK FOR ADVICE",
                "Author logs and approval destinations.",
                feature("Advice"),
                group="community",
            )
            row(
                "ASK TO DM/FR",
                "Request outcomes and private staff logs.",
                feature("AskDM"),
                group="community",
            )
            row(
                "CHECKLISTS",
                "Completion logs for each existing checklist.",
                checklist_logs,
                group="checklists",
            )
            row(
                "TICKETS",
                "Multiple activity logs, transcripts and ticket-specific routing.",
                feature("Tickets", page="destinations"),
                group="tickets",
            )
            row(
                "AUTOMATION", "Autodelete, autothread and autoreact activity logs.", automation_menu
            )

        if not self.exclusion_kind and category in {"overview", "automation", "exclusions"}:
            kind_picker = discord.ui.Select(
                placeholder="Choose a log to edit channel exclusions",
                options=[
                    discord.SelectOption(label=label, value=key) for key, label in LOG_TYPES.items()
                ],
            )

            async def open_exclusions(event):
                await defer_menu(event, self.parent)
                self.exclusion_kind = kind_picker.values[0]
                await self.show(event, category)

            kind_picker.callback = open_exclusions
            panel.add_item(discord.ui.ActionRow(kind_picker))

        async def home(event):
            self.parent = menu_parent(self.parent, event)
            await defer_menu(event, self.parent)
            if self.parent is not None and getattr(self.parent, "panel_manager", None):
                await self.parent.panel_manager.reset(self.guild)
            elif self.parent is not None and hasattr(self.parent, "refresh"):
                self.parent.section = "overview"
                self.parent.back_menu = None
                await self.parent.refresh(event)
            else:
                closed = discord.ui.LayoutView(timeout=1)
                closed.add_item(discord.ui.TextDisplay("Logs menu closed."))
                await event.edit_original_response(content=None, view=closed, attachments=[])
                closed.stop()
            self.stop()

        async def back(event):
            await defer_menu(event, self.parent)
            target = category if self.exclusion_kind else "overview"
            self.exclusion_kind = None
            await self.show(event, target)

        navigation = (
            [button("Back", back)] if category != "overview" or self.exclusion_kind else []
        ) + [button("Home" if self.parent is not None else "Close", home)]
        panel.add_item(discord.ui.ActionRow(*navigation))
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://confession_footer.png"))
        )
        section_dividers(panel)
        self.add_item(panel)
        attachments = uploads(config)
        from ky_bot.design.menu_introductions import introduce_files

        introduce_files(attachments, "logs")
        import io

        attachments.extend(
            discord.File(
                io.BytesIO(
                    files("ky_bot.design")
                    .joinpath("assets", "strips", "silver_neon_" + filename(title))
                    .read_bytes()
                ),
                filename=filename(title),
            )
            for title in strip_titles
        )
        try:
            await display_menu(i, self, attachments, self.parent)
        finally:
            for file in attachments:
                file.close()
