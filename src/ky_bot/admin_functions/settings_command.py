import io
import logging
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from ky_bot.admin_functions.settings_view import SettingsView, settings_files

if TYPE_CHECKING:
    from ky_bot.bot import KYBot


class ServerSettings(commands.Cog):
    community = app_commands.Group(
        name="community",
        description="Manage KY BOT community features.",
        guild_only=True,
        default_permissions=discord.Permissions(administrator=True),
    )

    def __init__(self, bot: "KYBot") -> None:
        self.bot = bot
        from ky_bot.admin_functions.command_center import CommandCenterPanels

        self.panels = CommandCenterPanels(bot)
        bot.server_settings.command_center_panels = self.panels

    async def cog_load(self):
        self.panels.start()

    async def cog_unload(self):
        self.panels.close()

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        settings = await self.bot.server_settings.repository.get(member.guild.id)
        if settings.welcome_channel_id is None:
            return
        try:
            channel = await self.bot.server_settings.validate_channel(
                member.guild, settings.welcome_channel_id
            )
            # Replace only supported tokens; braces in custom prose remain literal.
            import re

            values = {"member": member.mention, "server": member.guild.name}
            content = re.sub(
                r"\{(member|server)\}", lambda match: values[match[1]], settings.welcome_message
            )
            image = None
            if channel.permissions_for(member.guild.me).attach_files:
                try:
                    image = await self.bot.server_settings.render_welcome_card(member)
                except (ValueError, discord.HTTPException):
                    logging.getLogger(__name__).warning(
                        "Welcome image unavailable in server %s; sending greeting text",
                        member.guild.id,
                    )
            file_options = (
                {"file": discord.File(io.BytesIO(image), filename="welcome.png")} if image else {}
            )
            await channel.send(
                content[:2000],
                allowed_mentions=discord.AllowedMentions(
                    everyone=False, roles=False, users=[member], replied_user=False
                ),
                **file_options,
            )
        except (ValueError, discord.HTTPException):
            logging.getLogger(__name__).warning(
                "Could not send welcome in server %s channel %s",
                member.guild.id,
                settings.welcome_channel_id,
            )

    @app_commands.command(name="settings", description="Configure KY BOT for this server.")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    async def settings_command(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        existing = self.panels.entries.get(interaction.guild_id)
        if existing:
            from ky_bot.admin_functions.command_center import command_center_link

            await interaction.edit_original_response(
                view=command_center_link(existing.message),
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        await self.show_settings(interaction, "overview")

    @community.command(name="settings", description="Open the Community Features settings.")
    @app_commands.checks.has_permissions(administrator=True)
    async def community_settings(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        await self.show_settings(interaction, "community")

    async def show_settings(self, interaction: discord.Interaction, section: str) -> None:
        view = SettingsView(interaction.user.id, interaction.guild_id, self.bot.server_settings)
        view.settings = await self.bot.server_settings.repository.get(interaction.guild_id)
        view.guild = interaction.guild
        _, profiles = await self.bot.server_settings.repository.get_designs(interaction.guild_id)
        from ky_bot.design.menu_design import profile_for

        key = f"settings:{section}"
        if key in profiles:
            view.design = profile_for(profiles, key)
        view.show_section(section)
        attachments = settings_files(section, view.design)
        try:
            view.message = await interaction.edit_original_response(
                view=view,
                allowed_mentions=discord.AllowedMentions.none(),
                attachments=attachments,
            )
        finally:
            for attachment in attachments:
                attachment.close()


async def setup(bot: "KYBot") -> None:
    await bot.add_cog(ServerSettings(bot))
