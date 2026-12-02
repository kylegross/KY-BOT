"""Branded Command Center entry point for checklist creation and updates."""

import asyncio
import io

import discord

from ky_bot.checklists.categories import parse_categories
from ky_bot.design.menu_design import default_profile, render_menu
from ky_bot.errors import send_private
from ky_bot.views.media import NoAltMediaGalleryItem
from ky_bot.views.menu_strips import add_strip, category_files
from ky_bot.views.sections import section_dividers

STRIPS = ("CHANNEL & DELIVERY", "SETUP")


async def open_setup(cog, parent, interaction):
    await interaction.response.defer(ephemeral=True, thinking=True)
    view = ChecklistSetup(cog, interaction.user.id, interaction.guild_id)
    profile = default_profile("settings:checklists") | {"_rotated_divider": True}
    header, footer = await asyncio.to_thread(
        render_menu, profile, "COMMAND CENTER 𖥸 CHECKLIST SETUP"
    )
    from ky_bot.design.menu_introductions import with_introduction

    header = await asyncio.to_thread(with_introduction, header, "checklist_setup")
    files = [
        discord.File(io.BytesIO(header), filename="checklist_setup_header.png"),
        discord.File(io.BytesIO(footer), filename="checklist_setup_footer.png"),
        *category_files(STRIPS, profile["style"]),
    ]
    try:
        await interaction.edit_original_response(view=view, attachments=files)
    finally:
        for file in files:
            file.close()
    if parent.panel_manager:
        await parent.panel_manager.reset(parent.guild_id)


class Details(discord.ui.Modal, title="Checklist Details"):
    def __init__(self, setup):
        super().__init__()
        self.setup, self.channel = setup, setup.channel
        self.name = discord.ui.TextInput(
            label="Checklist title",
            default=setup.values.get("name") or "ADMIN CHECKLIST",
            max_length=64,
        )
        self.categories = discord.ui.TextInput(
            label="Categories to add",
            placeholder="Example: Fixes, Updates",
            default=", ".join(setup.categories),
            max_length=500,
            required=False,
        )
        self.add_item(self.name)
        self.add_item(self.categories)

    async def on_submit(self, interaction):
        if not await self.setup.interaction_check(interaction):
            return
        if self.setup.channel != self.channel or self.setup.saving:
            return await send_private(
                interaction, "Reopen checklist details for the selected channel."
            )
        try:
            name = self.name.value.strip()
            if not name:
                raise ValueError("Enter a checklist title.")
            categories = parse_categories(self.categories.value)
        except ValueError as error:
            return await send_private(interaction, str(error))
        self.setup.values["name"] = name
        self.setup.categories = categories
        await self.setup.edit(interaction)


class ChecklistSetup(discord.ui.LayoutView):
    def __init__(self, cog, owner, guild):
        super().__init__(timeout=600)
        self.cog, self.owner, self.guild = cog, owner, guild
        self.channel = None
        self.values = {}
        self.categories = []
        self.existing = self.saving = False
        self.build()

    async def interaction_check(self, interaction):
        return (
            interaction.user.id == self.owner
            and interaction.guild_id == self.guild
            and interaction.permissions.administrator
        )

    async def edit(self, interaction, notice=None):
        self.build(notice)
        await interaction.response.edit_message(
            view=self, allowed_mentions=discord.AllowedMentions.none()
        )

    def build(self, notice=None):
        self.clear_items()
        panel = discord.ui.Container(accent_colour=0xD6E2F3)
        panel.add_item(
            discord.ui.MediaGallery(
                NoAltMediaGalleryItem("attachment://checklist_setup_header.png")
            )
        )
        if notice:
            panel.add_item(discord.ui.TextDisplay(notice))
        add_strip(panel, "CHANNEL & DELIVERY")
        panel.add_item(
            discord.ui.TextDisplay(
                "**CHECKLIST CHANNEL**\n-# Choose where members will add and manage tasks."
            )
        )
        channel = discord.ui.ChannelSelect(
            placeholder="Choose a checklist channel",
            channel_types=[discord.ChannelType.text],
            default_values=[discord.Object(id=self.channel, type=discord.TextChannel)]
            if self.channel
            else [],
        )

        async def choose(interaction):
            if self.saving:
                return await send_private(interaction, "A checklist save is already in progress.")
            self.channel = channel.values[0].id
            board = self.cog.service.store.board(self.channel)
            self.existing = bool(board)
            self.values = dict(
                log_channel=board["log_channel"] or 0 if board else 0,
                role_id=board.get("role_id") if board else None,
            )
            if board:
                self.values["name"] = board["name"]
            self.categories = []
            await self.edit(interaction)

        channel.callback = choose
        panel.add_item(discord.ui.ActionRow(channel))
        if self.channel:
            panel.add_item(
                discord.ui.TextDisplay(
                    "**CHECKLIST LOG**\n-# Choose a separate log channel, or clear it to turn off."
                )
            )
            log_id = self.values["log_channel"]
            log = discord.ui.ChannelSelect(
                placeholder="Choose or clear the log channel",
                min_values=0,
                channel_types=[discord.ChannelType.text],
                default_values=[discord.Object(id=log_id, type=discord.TextChannel)]
                if log_id
                else [],
            )

            async def choose_log(interaction):
                if self.saving:
                    return await send_private(
                        interaction, "A checklist save is already in progress."
                    )
                channel_id = log.values[0].id if log.values else 0
                if channel_id == self.channel:
                    return await send_private(
                        interaction, "Choose a separate checklist log channel."
                    )
                self.values["log_channel"] = channel_id
                await self.edit(interaction)

            log.callback = choose_log
            panel.add_item(discord.ui.ActionRow(log))
            add_strip(panel, "SETUP")
            panel.add_item(
                discord.ui.TextDisplay(
                    "**AUTHORIZED ROLE**\n-# Optional role that can manage tasks."
                )
            )
            role_id = self.values.get("role_id")
            roles = discord.ui.RoleSelect(
                placeholder="Choose or clear the authorized role",
                min_values=0,
                default_values=[discord.Object(id=role_id, type=discord.Role)] if role_id else [],
            )

            async def choose_role(interaction):
                if self.saving:
                    return await send_private(
                        interaction, "A checklist save is already in progress."
                    )
                self.values["role_id"] = roles.values[0].id if roles.values else None
                await self.edit(interaction)

            roles.callback = choose_role
            panel.add_item(discord.ui.ActionRow(roles))
            details = discord.ui.Button(label="Edit details")

            async def edit_details(interaction):
                await interaction.response.send_modal(Details(self))

            details.callback = edit_details
            panel.add_item(
                discord.ui.Section(
                    "**TITLE & CATEGORIES**\n-# Set the header title and add categories.",
                    accessory=details,
                )
            )
            publish = discord.ui.Button(
                label="Update Checklist" if self.existing else "Create Checklist"
            )
            publish.callback = self.publish
            panel.add_item(
                discord.ui.Section(
                    "**CHECKLIST PANEL**\n-# Save and publish in the selected channel.",
                    accessory=publish,
                )
            )
        home = discord.ui.Button(label="Home")
        home.callback = self.close
        panel.add_item(
            discord.ui.Section(
                "**COMMAND CENTER**\n-# Return to the main Command Center.", accessory=home
            )
        )
        panel.add_item(
            discord.ui.MediaGallery(
                NoAltMediaGalleryItem("attachment://checklist_setup_footer.png")
            )
        )
        section_dividers(panel)
        self.add_item(panel)

    async def publish(self, interaction):
        if self.saving:
            return await send_private(interaction, "A checklist save is already in progress.")
        self.saving = True
        try:
            await interaction.response.defer()
            log_id = self.values["log_channel"]
            if log_id:
                log = await self.cog.service.channel(log_id)
                if log.guild.id != self.guild or log.id == self.channel:
                    raise ValueError("Choose a separate checklist log channel in this server.")
                self.cog.service.check_permissions(log, logs=True)
            summary = await self.cog.apply_setup(
                self.channel, self.guild, dict(self.values), self.categories
            )
            self.existing = True
            self.categories = []
            self.build(summary)
            await interaction.edit_original_response(
                view=self, allowed_mentions=discord.AllowedMentions.none()
            )
        except (ValueError, discord.HTTPException) as error:
            await send_private(interaction, str(error)[:1500])
        finally:
            self.saving = False

    async def close(self, interaction):
        view = discord.ui.LayoutView(timeout=1)
        view.add_item(discord.ui.TextDisplay("Checklist setup closed."))
        await interaction.response.edit_message(view=view, attachments=[])
        self.stop()
