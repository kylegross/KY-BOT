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

    @app_commands.command(name="configure", description="Open KY BOT server configuration.")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.choices(
        menu=[
            app_commands.Choice(name="Welcome Experience", value="welcome"),
            app_commands.Choice(name="Menu Appearance", value="appearance"),
            app_commands.Choice(name="General Settings", value="general"),
            app_commands.Choice(name="Command Center Channel", value="command_center"),
        ]
    )
    async def configure(self, interaction: discord.Interaction, menu: str) -> None:
        if menu == "appearance":
            view = await self.settings_view(interaction, "general")
            await view.open_embed_design(interaction)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        if menu == "command_center":
            await self.show_settings(interaction, "overview", picker="command_center")
        else:
            await self.show_settings(interaction, menu)

    @app_commands.command(name="community", description="Open a Community Features menu.")
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    @app_commands.checks.has_permissions(administrator=True)
    @app_commands.choices(
        menu=[
            app_commands.Choice(name="Community Overview", value="overview"),
            app_commands.Choice(name="Confessions", value="Confessions"),
            app_commands.Choice(name="Ask for Advice", value="Advice"),
            app_commands.Choice(name="Ask to DM/FR", value="AskDM"),
            app_commands.Choice(name="Leveling", value="Leveling"),
            app_commands.Choice(name="Media Removal", value="MediaRemoval"),
            app_commands.Choice(name="Invite Contest", value="invite_contest"),
            app_commands.Choice(name="Known Issues", value="known_issues"),
            app_commands.Choice(name="Checklist Setup", value="checklist_setup"),
        ]
    )
    async def community(self, interaction: discord.Interaction, menu: str = "overview") -> None:
        if menu == "overview":
            await interaction.response.defer(ephemeral=True, thinking=True)
            await self.show_settings(interaction, "community")
            return
        view = await self.settings_view(interaction, "community")
        direct = {
            "invite_contest": view.open_invite_contest,
            "known_issues": view.open_known_issues,
            "checklist_setup": view.open_checklist_setup,
        }
        if menu in direct:
            await direct[menu](interaction)
        else:
            await view.automation_navigation(menu).callback(interaction)

    async def settings_view(self, interaction, section):
        view = SettingsView(interaction.user.id, interaction.guild_id, self.bot.server_settings)
        view.section = section
        view.settings = await self.bot.server_settings.repository.get(interaction.guild_id)
        view.guild = interaction.guild
        return view

    async def show_settings(self, interaction, section, *, picker=False) -> None:
        view = await self.settings_view(interaction, section)
        _, profiles = await self.bot.server_settings.repository.get_designs(interaction.guild_id)
        from ky_bot.design.menu_design import profile_for

        key = f"settings:{section}"
        if key in profiles:
            view.design = profile_for(profiles, key)
        view.show_section(section, picker=picker)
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
