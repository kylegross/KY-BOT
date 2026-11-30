import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import discord

from ky_bot.admin_functions.settings_command import ServerSettings


class CommunityCommandTests(unittest.IsolatedAsyncioTestCase):
    async def test_community_settings_opens_the_submenu_with_a_published_command_center(self):
        settings = object()
        repository = SimpleNamespace(
            get=AsyncMock(return_value=settings), get_designs=AsyncMock(return_value=(0, {}))
        )
        service = SimpleNamespace(repository=repository)
        cog = ServerSettings(SimpleNamespace(server_settings=service))
        cog.panels.entries[10] = object()
        interaction = SimpleNamespace(
            guild_id=10,
            guild=object(),
            user=SimpleNamespace(id=20),
            permissions=discord.Permissions(administrator=True),
            response=SimpleNamespace(defer=AsyncMock()),
            edit_original_response=AsyncMock(),
        )
        command = cog.community.get_command("settings")
        self.assertEqual(command.qualified_name, "community settings")
        self.assertTrue(cog.community.guild_only)
        self.assertTrue(cog.community.default_permissions.administrator)
        self.assertTrue(command.checks[0](interaction))
        interaction.permissions = discord.Permissions.none()
        with self.assertRaises(discord.app_commands.MissingPermissions):
            command.checks[0](interaction)
        interaction.permissions = discord.Permissions(administrator=True)

        attachment = Mock()
        with (
            patch("ky_bot.admin_functions.settings_command.SettingsView") as view_type,
            patch(
                "ky_bot.admin_functions.settings_command.settings_files", return_value=[attachment]
            ) as files,
        ):
            await command.callback(cog, interaction)

        view_type.assert_called_once_with(20, 10, service)
        view = view_type.return_value
        self.assertIs(view.settings, settings)
        view.show_section.assert_called_once_with("community")
        files.assert_called_once_with("community", view.design)
        interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        self.assertIs(interaction.edit_original_response.await_args.kwargs["view"], view)
        attachment.close.assert_called_once()
