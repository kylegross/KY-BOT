"""Server settings arranged as inline Components V2 sections."""

import io
from importlib.resources import files

import discord

from ky_bot.admin_functions.settings_repository import GuildSettings
from ky_bot.admin_functions.settings_service import SETTINGS_TITLES, SettingsService
from ky_bot.errors import report_error, send_private
from ky_bot.views.media import NoAltMediaGalleryItem
from ky_bot.views.menu_context import defer_menu, menu_parent
from ky_bot.views.menu_strips import group_sections, strip_files
from ky_bot.views.sections import navigation_item, section_dividers

HEADER_URL = "attachment://ky_settings_header.png"


def settings_title_file(section: str) -> discord.File:
    return discord.File(
        files("ky_bot.design").joinpath("assets", "header", SETTINGS_TITLES[section][1]).open("rb"),
        filename="ky_settings_title.png",
    )


def _base_settings_files(section: str, design=None) -> list[discord.File]:
    if section == "community" and design is None:
        # Reuse the packaged Command Center banner; the Community strip labels this page.
        return _base_settings_files("overview")
    if design is not None:
        from ky_bot.design.menu_design import menu_files

        profile = dict(design)
        if section != "overview":
            subtitle = profile.get("title") or SETTINGS_TITLES[section][0]
            if not subtitle.startswith("COMMAND CENTER 𖥸 "):
                subtitle = "COMMAND CENTER 𖥸 " + subtitle
            profile.update(title=subtitle, _rotated_divider=True)
        attachments = menu_files(
            profile,
            "COMMAND CENTER",
            SETTINGS_TITLES[section][0],
            ("ky_settings_header.png", "ky_settings_footer.png", "ky_settings_title.png"),
        )
        if section == "overview":
            attachments.pop().close()
        return attachments
    # Components V2 media attachments aren't reliably present in Message.attachments.
    attachments = [
        discord.File(
            files("ky_bot.design")
            .joinpath(
                "assets",
                "header",
                "ky_header_command_center.png"
                if section == "overview"
                else f"ky_header_settings_{section}.png",
            )
            .open("rb"),
            filename="ky_settings_header.png",
        ),
        discord.File(
            files("ky_bot.design")
            .joinpath("assets", "footer", "ky_footer_command_center.png")
            .open("rb"),
            filename="ky_settings_footer.png",
        ),
        settings_title_file(section),
    ]
    if section == "overview":
        attachments.pop().close()
    return attachments


def channel_label(channel_id: int | None, guild: discord.Guild) -> str:
    if channel_id is None:
        return "Not configured"
    label = f"<#{channel_id}>"
    return label if guild.get_channel(channel_id) else f"{label} (reselect to verify access)"


class SettingsView(discord.ui.LayoutView):
    def __init__(
        self,
        owner_id: int | None,
        guild_id: int,
        service: SettingsService,
        *,
        panel_manager=None,
        panel_token=None,
    ) -> None:
        super().__init__(timeout=None if panel_manager else 180)
        self.panel_manager, self.panel_token = panel_manager, panel_token
        self.owner_id = owner_id
        self.guild_id = guild_id
        self.service = service
        self.message: discord.InteractionMessage | None = None
        self.settings = GuildSettings(guild_id)
        self.guild: discord.Guild | None = None
        self.section = "overview"
        self.home_page = 1
        self.picker = False
        self.design = None
        self.back_menu = None
        self.show_section("overview")

    def button(self, label: str, callback) -> discord.ui.Button:
        button = discord.ui.Button(label=label, style=discord.ButtonStyle.secondary)
        button.callback = callback
        return button

    def navigation(self, label: str, target: str, *, picker: bool = False) -> discord.ui.Button:
        async def callback(interaction: discord.Interaction) -> None:
            await interaction.response.defer()
            if self.panel_manager and target == "overview" and not picker:
                await self.panel_manager.reset(self.guild_id)
                return
            self.section, self.picker = target, picker
            if target == "overview":
                self.home_page = 1
            await self.refresh(interaction)

        return self.button(label, callback)

    def automation_navigation(
        self, cog_name: str, *, label="Manage", page=None
    ) -> discord.ui.Button:
        async def callback(interaction: discord.Interaction) -> None:
            if not await self.interaction_check(interaction):
                return
            cog = interaction.client.get_cog(cog_name)
            if cog is None:
                await send_private(
                    interaction, "This menu is unavailable right now. Please try again later."
                )
                return
            self.back_menu = None
            if page is None:
                await cog.open_menu(interaction, command_center=self)
            else:
                await cog.open_menu(interaction, command_center=self, page=page)
            self.stop()

        return self.button(label, callback)

    def show_section(
        self, section: str, *, picker: bool = False, notice: str | None = None, home_page: int = 1
    ) -> None:
        self.section, self.picker = section, picker
        self.home_page = home_page if section == "overview" else 1
        self.clear_items()
        from ky_bot.design.collection import COLOURS

        colour = int(COLOURS[self.design["style"]][1:], 16) if self.design else 0xD6E2F3
        panel = discord.ui.Container(accent_colour=colour)
        panel.add_item(
            discord.ui.MediaGallery(
                NoAltMediaGalleryItem(
                    HEADER_URL,
                )
            )
        )
        if notice:
            panel.add_item(discord.ui.TextDisplay(notice))

        def row(text: str, button: discord.ui.Button) -> None:
            panel.add_item(discord.ui.Section(text, accessory=button))

        def separator() -> None:
            panel.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.large))

        def space() -> None:
            panel.add_item(
                discord.ui.Separator(visible=False, spacing=discord.SeparatorSpacing.small)
            )

        def channel(channel_id: int | None) -> str:
            if self.guild is None:
                return f"<#{channel_id}>" if channel_id else "Not configured"
            return channel_label(channel_id, self.guild)

        if section == "overview" and self.home_page == 1:
            row(
                "**COMMAND CENTER CHANNEL**\n-# "
                + channel(self.settings.command_center_channel_id)
                + " · Keep this panel in a server channel.",
                self.navigation("Set channel", "overview", picker="command_center"),
            )
            if picker == "command_center":
                heading = panel.children[-1]
                panel.remove_item(heading)
                panel.add_item(discord.ui.TextDisplay(heading.children[0].content))
                self.command_center_channel = discord.ui.ChannelSelect(
                    channel_types=[discord.ChannelType.text],
                    placeholder="Choose the permanent Command Center channel…",
                    min_values=1,
                    max_values=1,
                )
                self.command_center_channel.callback = self.publish_command_center
                panel.add_item(discord.ui.ActionRow(self.command_center_channel))
            separator()
            status = "Enabled" if self.settings.welcome_channel_id else "Disabled"
            row(
                f"**WELCOME EXPERIENCE**\n-# Personal greetings for new members · {status}",
                self.navigation("Manage", "welcome"),
            )
            separator()
            row(
                "**GENERAL SETTINGS**\n-# Member roles, autoroles, self-assign roles "
                "and server automation.",
                self.navigation("Manage", "general"),
            )
            separator()
            row(
                "**MODERATION**\n-# Kick or ban members and apply custom-duration timeouts.",
                self.automation_navigation("Moderation"),
            )
            separator()
            row(
                "**TICKETS**\n-# Private support panels, teams, ticket types and logs.",
                self.automation_navigation("Tickets"),
            )
            separator()
            row(
                "**LOGS**\n-# Server activity and other feature logs in one place.",
                self.automation_navigation("Logs"),
            )
            separator()
            row(
                "**MANAGE EMBEDS**\n-# Custom posts, images, formatting and sticky messages.",
                self.automation_navigation("CustomEmbeds", label="Manage"),
            )
        elif section == "community" or (section == "overview" and self.home_page == 2):
            for title, description, cog in (
                ("LEVELING", "XP, rewards and member rankings.", "Leveling"),
                ("CONFESSIONS", "Anonymous posts, replies, approvals and styling.", "Confessions"),
                (
                    "MEDIA REMOVAL",
                    "Member-requested removal of their own uploaded images and videos.",
                    "MediaRemoval",
                ),
                (
                    "ASK FOR ADVICE",
                    "Anonymous questions, advice roles and response approvals.",
                    "Advice",
                ),
                (
                    "ASK TO DM/FR",
                    "Consent requests, role restrictions, channels and logs.",
                    "AskDM",
                ),
            ):
                row(f"**{title}**\n-# {description}", self.automation_navigation(cog))
                separator()
            row(
                "**SERVER INVITE CONTEST**\n-# Configure scoring, dates and the leaderboard.",
                self.button("Manage", self.open_invite_contest),
            )
            row(
                "**KNOWN ISSUES**\n-# View active KY BOT issues and publish them in this server.",
                self.button("View", self.open_known_issues),
            )
            row(
                "**CHECKLIST SETUP**\n-# Create or update a checklist, its categories and logs.",
                self.button("Set up", self.open_checklist_setup),
            )
        elif section == "general":
            for index, (title, description, cog_name) in enumerate(
                (
                    (
                        "AUTODELETE",
                        "Timed channel cleanup rules and optional activity logs.",
                        "AutoDelete",
                    ),
                    (
                        "AUTOTHREAD",
                        "Create discussion threads automatically from new posts.",
                        "AutoThread",
                    ),
                    ("AUTOREACT", "Add selected emoji reactions to matching posts.", "AutoReact"),
                )
            ):
                if index:
                    separator()
                row(f"**{title}**\n-# {description}", self.automation_navigation(cog_name))
            separator()
            for title, description, page in (
                (
                    "MEMBER ROLES",
                    "Assign or remove roles for everyone or selected members.",
                    "member_roles",
                ),
                ("AUTOROLES", "Assign roles automatically when new members join.", "autoroles"),
                (
                    "SELF-ASSIGN ROLES",
                    "Create menus where members choose their own roles.",
                    "self_assign",
                ),
                ("ROLE HISTORY", "Review role changes, progress and results.", "history"),
            ):
                row(
                    f"**{title}**\n-# {description}",
                    self.automation_navigation("RoleManagement", page=page),
                )
            separator()
            row(
                "**MENU APPEARANCE**\n**CUSTOMIZATIONS**\n"
                "-# Customize KY BOT menus together, preview, then apply.",
                self.button("Manage", self.open_embed_design),
            )
        elif section == "welcome":
            row(
                "**WELCOME & VERIFICATION**\n-# Entry roles, rules checks and private "
                "newcomer tickets.",
                self.automation_navigation("Verification"),
            )
            row(
                f"**DESTINATION**\n-# {channel(self.settings.welcome_channel_id)}",
                self.navigation("Choose channel", section, picker=True),
            )
            if picker:
                self.welcome_channel = discord.ui.ChannelSelect(
                    channel_types=[discord.ChannelType.text],
                    placeholder="Choose a welcome channel…",
                    min_values=1,
                    max_values=1,
                )
                self.welcome_channel.callback = self.save_welcome_channel
                panel.add_item(discord.ui.ActionRow(self.welcome_channel))
            separator()
            # Escape user-authored Markdown in the configuration display only.
            text = discord.utils.escape_markdown(self.settings.welcome_message).replace(
                "\n", "\n-# "
            )
            self.edit_welcome = self.button("Edit message", self.open_welcome_editor)
            row(f"**WELCOME MESSAGE**\n-# {text}", self.edit_welcome)
            panel.add_item(
                discord.ui.TextDisplay(
                    "-# Use {member} to mention the new member and {server} for the server name."
                )
            )
            separator()
            self.disable_welcome = self.button("Disable", self.turn_off_welcomes)
            self.disable_welcome.disabled = self.settings.welcome_channel_id is None
            row(
                "**DELIVERY**\n-# "
                + (
                    "Enabled — sent when someone joins."
                    if self.settings.welcome_channel_id
                    else "Disabled — choose a channel to enable."
                ),
                self.disable_welcome,
            )
            row(
                "**APPEARANCE**\n-# Welcome card background and typography.",
                self.navigation("Manage", "welcome_design"),
            )
        elif section == "welcome_design":
            background = (
                "Your uploaded image"
                if self.settings.welcome_custom_background
                else "Silver floral"
            )
            row(
                f"**BACKGROUND**\n-# {background}",
                self.button("Upload image", self.upload_welcome_background),
            )
            separator()
            row(
                f"**APPEARANCE**\n-# {self.settings.welcome_title} · "
                f"#{self.settings.welcome_accent} · Darkening {self.settings.welcome_dim}%",
                self.button("Edit style", self.edit_welcome_style),
            )
            from ky_bot.design.color_review import swatch_row

            panel.add_item(swatch_row())
            separator()
            row(
                "**DEFAULT BACKGROUND**\n-# Restore the silver floral artwork.",
                self.button("Restore", self.reset_welcome_background),
            )
        else:
            panel.add_item(
                discord.ui.TextDisplay(
                    "-# Track messages, members, roles, bans and invites in this server."
                )
            )
            separator()
            row(
                f"**SERVER EVENTS**\n-# {channel(self.settings.log_channel_id)}",
                self.navigation("Choose channel", section, picker=True),
            )
            if picker and picker not in {"members", "exclusions"}:
                self.log_channel = discord.ui.ChannelSelect(
                    channel_types=[discord.ChannelType.text],
                    placeholder="Choose a log channel…",
                    min_values=1,
                    max_values=1,
                )
                self.log_channel.callback = self.save_log_channel
                panel.add_item(discord.ui.ActionRow(self.log_channel))
            space()
            self.clear_channel = self.button("Clear channel", self.clear_log_channel)
            self.clear_channel.disabled = self.settings.log_channel_id is None
            row(
                "**SERVER LOG DELIVERY**\n-# Clear to disable server event logs.",
                self.clear_channel,
            )
            space()
            panel.add_item(
                discord.ui.TextDisplay(
                    "**TRACKED EVENTS**\n"
                    "-# ✧ Message edits & deletions\n"
                    "-# ✧ Role changes, bans & unbans"
                )
            )
            panel.add_item(
                discord.ui.TextDisplay(
                    "**EXCLUDED CHANNELS**\nChoose channels or categories to omit "
                    "from Server Events. "
                    "Threads inherit their parent/category exclusion. "
                    "Clear the selection to include all. "
                    "This does not disable separately configured NSFW Flash Logs."
                )
            )
            excluded = discord.ui.ChannelSelect(
                channel_types=[
                    discord.ChannelType.text,
                    discord.ChannelType.category,
                    discord.ChannelType.forum,
                    discord.ChannelType.voice,
                    discord.ChannelType.stage_voice,
                ],
                placeholder="Exclude channels or categories from server events",
                min_values=0,
                max_values=25,
                default_values=[
                    discord.Object(id=value) for value in self.settings.log_excluded_channel_ids
                ],
            )

            async def save_exclusions(interaction):
                await interaction.response.defer()
                values = []
                for selected in excluded.values:
                    channel = interaction.guild.get_channel(selected.id)
                    if channel is None:
                        raise ValueError("Choose channels or categories in this server.")
                    values.append(channel.id)
                await self.service.repository.set_log_exclusions(self.guild_id, values)
                await self.refresh(interaction, "Server-event channel exclusions saved.")

            excluded.callback = save_exclusions
            panel.add_item(discord.ui.ActionRow(excluded))
            separator()
            row(
                f"**MEMBERS & INVITES**\n-# {channel(self.settings.member_log_channel_id)}",
                self.navigation("Choose channel", section, picker="members"),
            )
            if picker == "members":
                self.member_log_channel = discord.ui.ChannelSelect(
                    channel_types=[discord.ChannelType.text],
                    placeholder="Choose a member & invite log channel…",
                    min_values=1,
                    max_values=1,
                )
                self.member_log_channel.callback = self.save_member_log_channel
                panel.add_item(discord.ui.ActionRow(self.member_log_channel))
            space()
            clear_members = self.button("Clear channel", self.clear_member_log_channel)
            clear_members.disabled = self.settings.member_log_channel_id is None
            row("**MEMBER LOG DELIVERY**\n-# Clear to disable member & invite logs.", clear_members)
            row(
                "**SERVER INVITE CONTEST**\n"
                "-# Schedule a contest, customize rankings, and set prizes.",
                self.button("Contest settings", self.open_invite_contest),
            )
            space()
            panel.add_item(
                discord.ui.TextDisplay(
                    "**TRACKED EVENTS**\n"
                    "-# ✧ Member joins & departures\n"
                    "-# ✧ Who invited each member, shown on join & leave cards"
                )
            )
            separator()
            panel.add_item(
                discord.ui.TextDisplay(
                    "**REQUIRED KY BOT PERMISSIONS**\n"
                    "-# ✧ **Manage Server** → match invite uses to new members\n"
                    "-# ✧ **Manage Channels** → track invite changes behind the scenes\n"
                    "-# ✧ **Message Content Intent** → include message text\n"
                    "-# Some invites cannot be matched; older uncached text may be unavailable."
                )
            )

        separator()
        controls = discord.ui.ActionRow()
        if section == "logging" and self.back_menu is not None:

            async def back_to_logs(interaction):
                await defer_menu(interaction, self)
                await self.back_menu.return_to(interaction)
                self.stop()

            row(
                "**LOGS**\nReturn to the log categories.", self.button("Back to Logs", back_to_logs)
            )
        elif section == "welcome_design":
            row(
                "**WELCOME SETTINGS**\nReturn to welcome delivery and message settings.",
                self.navigation("Back to Welcome", "welcome"),
            )
        if section in {"welcome", "welcome_design"}:
            controls.add_item(self.button("Preview", self.preview_welcome))
        if section == "overview":

            async def turn_page(interaction: discord.Interaction) -> None:
                await interaction.response.defer()
                self.home_page = 3 - home_page
                self.picker = False
                await self.refresh(interaction)

            pager = (
                ("Next page", "Page 1 of 2 · Community Features")
                if home_page == 1
                else ("Previous page", "Page 2 of 2 · Server Setup and Administration")
            )
            row(f"**COMMAND CENTER**\n-# {pager[1]}", self.button(pager[0], turn_page))
            controls.add_item(self.button("Refresh", self.reload_settings))
        if self.panel_manager:
            if section != "overview":
                controls.add_item(self.button("Home", self.close_menu))
        elif section == "overview":
            controls.add_item(self.button("Close", self.close_menu))
        else:
            controls.add_item(self.navigation("Home", "overview"))
        panel.add_item(
            discord.ui.MediaGallery(
                NoAltMediaGalleryItem(
                    "attachment://ky_settings_footer.png",
                )
            )
        )
        panel.add_item(controls)
        group_sections(panel, settings_group(section, self.home_page))
        from ky_bot.views.admin_style import normalize_navigation

        normalize_navigation(panel)
        section_dividers(panel)
        if section == "overview":
            for child in reversed(panel.children):
                if panel._total_count <= 40:
                    break
                if isinstance(child, discord.ui.Separator):
                    index = list(panel.children).index(child)
                    if index + 1 < len(panel.children) and navigation_item(
                        panel.children[index + 1]
                    ):
                        continue
                    panel.remove_item(child)
        self.add_item(panel)

    async def open_invite_contest(self, interaction: discord.Interaction) -> None:
        from ky_bot.admin_functions.invite_contest import open_contest

        await open_contest(interaction)

    async def open_checklist_setup(self, interaction: discord.Interaction) -> None:
        from ky_bot.checklists.setup_menu import open_setup

        cog = interaction.client.get_cog("Checklists")
        if cog is None:
            return await send_private(interaction, "Checklist setup is unavailable right now.")
        await open_setup(cog, self, interaction)

    async def open_known_issues(self, interaction: discord.Interaction) -> None:
        cog = interaction.client.get_cog("BugReports")
        if cog is None:
            await send_private(interaction, "Known Issues is unavailable right now.")
            return
        await cog.open_known(interaction, self)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if self.panel_manager:
            return await self.panel_manager.allowed(self, interaction)
        if (
            interaction.user.id != self.owner_id
            or interaction.guild_id != self.guild_id
            or interaction.guild is None
            or not interaction.permissions.administrator
        ):
            await send_private(
                interaction,
                "Only the administrator who opened this menu can use it. "
                "Run `/settings` to open your own menu.",
            )
            return False
        return True

    async def refresh(self, interaction: discord.Interaction, notice: str | None = None) -> None:
        parent = menu_parent(self, interaction)
        if parent is not self:
            parent.back_menu = None
            return await parent.refresh(interaction, notice)
        replacement = SettingsView(
            self.owner_id,
            self.guild_id,
            self.service,
            panel_manager=self.panel_manager,
            panel_token=self.panel_token,
        )
        replacement.back_menu = self.back_menu
        replacement.settings = await self.service.repository.get(self.guild_id)
        replacement.guild = interaction.guild
        _, profiles = await self.service.repository.get_designs(self.guild_id)
        from ky_bot.design.menu_design import profile_for

        key = "settings:" + self.section
        replacement.design = profile_for(profiles, key) if key in profiles else None
        replacement.show_section(
            self.section, picker=self.picker, notice=notice, home_page=self.home_page
        )
        attachments = settings_files(self.section, replacement.design, home_page=self.home_page)
        try:
            if self.panel_manager:
                replacement.message = await self.panel_manager.edit(
                    self, interaction, replacement, attachments
                )
            else:
                replacement.message = await interaction.edit_original_response(
                    view=replacement,
                    allowed_mentions=discord.AllowedMentions.none(),
                    attachments=attachments,
                )
        except Exception:
            replacement.stop()
            raise
        finally:
            for attachment in attachments:
                attachment.close()
        # Retire old callbacks only after Discord has registered the replacement.
        self.stop()

    async def open_embed_design(self, interaction):
        from ky_bot.design.editor import DesignSession

        parent = menu_parent(self, interaction)
        await defer_menu(interaction, parent)
        session = await DesignSession.create(interaction, self.service)
        session.command_center = parent
        await session.show(interaction)
        self.stop()

    async def publish_command_center(self, interaction):
        await interaction.response.defer()
        manager = self.service.command_center_panels
        try:
            message = await manager.publish(
                interaction.guild, self.command_center_channel.values[0].id
            )
        except ValueError as error:
            await send_private(interaction, str(error))
            return
        self.picker = False
        notice = f"Command Center posted in <#{message.channel.id}>."
        if self.panel_manager:
            await send_private(interaction, notice)
        else:
            from ky_bot.admin_functions.command_center import command_center_link

            await interaction.edit_original_response(
                view=command_center_link(message),
                attachments=[],
                allowed_mentions=discord.AllowedMentions.none(),
            )
            self.stop()

    async def save_log_channel(self, interaction: discord.Interaction) -> None:
        await self.save_channel(interaction, welcome=False)

    async def save_member_log_channel(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        try:
            await self.service.set_member_log_channel(
                interaction.guild, self.member_log_channel.values[0].id
            )
        except ValueError as error:
            await send_private(interaction, str(error))
            return
        self.picker = False
        await self.refresh(interaction, "Member & invite log channel saved.")

    async def clear_member_log_channel(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        await self.service.repository.clear_member_log_channel(self.guild_id)
        await self.refresh(interaction, "Member & invite logs disabled.")

    async def save_welcome_channel(self, interaction: discord.Interaction) -> None:
        await self.save_channel(interaction, welcome=True)

    async def save_channel(self, interaction: discord.Interaction, *, welcome: bool) -> None:
        await interaction.response.defer()
        select = self.welcome_channel if welcome else self.log_channel
        setter = self.service.set_welcome_channel if welcome else self.service.set_log_channel
        try:
            await setter(interaction.guild, select.values[0].id)
        except ValueError as error:
            await send_private(interaction, str(error))
            return
        self.picker = False
        await self.refresh(
            interaction,
            "Welcome channel saved. Welcome messages are enabled."
            if welcome
            else "Log channel saved. Server activity logging is enabled.",
        )

    async def clear_log_channel(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        await self.service.repository.clear_log_channel(self.guild_id)
        await self.refresh(interaction, "Log channel cleared.")

    async def reload_settings(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        await self.refresh(interaction)

    async def close_menu(self, interaction: discord.Interaction) -> None:
        parent = menu_parent(self, interaction)
        if parent is not self:
            return await parent.close_menu(interaction)
        if self.panel_manager:
            await interaction.response.defer()
            await self.panel_manager.reset(self.guild_id)
            return
        self.clear_items()
        self.add_item(discord.ui.TextDisplay("Settings closed. Use `/settings` to reopen."))
        await interaction.response.edit_message(view=self, attachments=[])
        self.stop()

    async def open_welcome_editor(self, interaction: discord.Interaction) -> None:
        settings = await self.service.repository.get(self.guild_id)
        await interaction.response.send_modal(WelcomeModal(self, settings.welcome_message))

    async def turn_off_welcomes(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        await self.service.repository.set_welcome_channel(self.guild_id, None)
        await self.refresh(interaction, "Welcome messages disabled. Your message is saved.")

    async def upload_welcome_background(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(WelcomeBackgroundModal(self))

    async def edit_welcome_style(self, interaction: discord.Interaction) -> None:
        settings = await self.service.repository.get(self.guild_id)
        await interaction.response.send_modal(WelcomeStyleModal(self, settings))

    async def reset_welcome_background(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        await self.service.repository.set_welcome_background(self.guild_id, None)
        await self.refresh(interaction, "Silver floral background restored.")

    async def preview_welcome(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        image = await self.service.render_welcome_card(interaction.user)
        await interaction.followup.send(
            "Preview using your profile; new members will see their own avatar and name.",
            file=discord.File(io.BytesIO(image), filename="welcome-preview.png"),
            ephemeral=True,
        )

    async def on_timeout(self) -> None:
        for item in self.walk_children():
            if isinstance(item, (discord.ui.Button, discord.ui.ChannelSelect)):
                item.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass

    async def on_error(self, interaction: discord.Interaction, error: Exception, item) -> None:
        await report_error(interaction, error)


class WelcomeModal(discord.ui.Modal, title="Edit welcome message"):
    def __init__(self, menu: SettingsView, message: str) -> None:
        super().__init__(timeout=180)
        self.menu = menu
        self.message_input = discord.ui.TextInput(
            label="Message ({member} and {server} supported)",
            style=discord.TextStyle.paragraph,
            default=message,
            max_length=1500,
        )
        self.add_item(self.message_input)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await self.menu.interaction_check(interaction)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        try:
            await self.menu.service.set_welcome_message(
                self.menu.guild_id, str(self.message_input.value)
            )
        except ValueError as error:
            await send_private(interaction, str(error))
            return
        await self.menu.refresh(interaction, "Welcome message saved.")

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await report_error(interaction, error)


class WelcomeDesignModal(discord.ui.Modal):
    def __init__(self, menu: SettingsView, *, title: str) -> None:
        super().__init__(title=title, timeout=180)
        self.menu = menu

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        return await self.menu.interaction_check(interaction)

    async def on_error(self, interaction: discord.Interaction, error: Exception) -> None:
        await report_error(interaction, error)


class WelcomeBackgroundModal(WelcomeDesignModal):
    def __init__(self, menu: SettingsView) -> None:
        super().__init__(menu, title="Upload welcome background")
        self.upload = discord.ui.FileUpload(min_values=1, max_values=1)
        self.add_item(
            discord.ui.Label(
                text="Background image",
                description="Still PNG, JPEG or WebP · Up to 8 MB",
                component=self.upload,
            )
        )

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        from ky_bot.design.footers import MAX_UPLOAD

        attachment = self.upload.values[0]
        if attachment.size > MAX_UPLOAD:
            await send_private(interaction, "Use an image under 8 MB.")
            return
        try:
            await self.menu.service.set_welcome_background(
                self.menu.guild_id, await attachment.read()
            )
        except ValueError as error:
            await send_private(interaction, str(error))
            return
        await self.menu.refresh(
            interaction, "Background saved. Use Preview to see your welcome card."
        )


class WelcomeStyleModal(WelcomeDesignModal):
    def __init__(self, menu: SettingsView, settings: GuildSettings) -> None:
        super().__init__(menu, title="Welcome image appearance")
        self.heading = discord.ui.TextInput(
            label="Title",
            default=settings.welcome_title,
            max_length=48,
        )
        self.accent = discord.ui.TextInput(
            label="Accent color (hex)",
            default="#" + settings.welcome_accent,
            max_length=7,
        )
        self.darkening = discord.ui.TextInput(
            label="Background darkening (0–80)",
            default=str(settings.welcome_dim),
            max_length=2,
        )
        for field in (self.heading, self.accent, self.darkening):
            self.add_item(field)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer()
        try:
            from ky_bot.design.color_review import preview_hex

            async def save(event):
                if not event.response.is_done():
                    if not event.permissions.administrator or event.guild_id != self.menu.guild_id:
                        raise ValueError("Administrator access is required.")
                    await event.response.defer()
                await self.menu.service.set_welcome_appearance(
                    self.menu.guild_id, self.heading.value, self.accent.value, self.darkening.value
                )
                await self.menu.refresh(event, "Welcome appearance saved.")

            if not await preview_hex(interaction, {"accent": self.accent.value}, save):
                await save(interaction)
        except ValueError as error:
            await send_private(interaction, str(error))


def settings_group(section: str, home_page: int) -> str:
    return (
        "settings:community" if section == "overview" and home_page == 2 else "settings:" + section
    )


def settings_files(section: str, design=None, *, home_page: int = 1):
    from ky_bot.design.menu_introductions import introduce_files

    attachments = _base_settings_files(section, design) + strip_files(
        settings_group(section, home_page),
        (design or {}).get("style", "silver_neon"),
        (design or {}).get("text_color"),
    )
    key = "logs" if section == "logging" else "settings:" + section
    return introduce_files(attachments, key)
