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
        command = cog.community
        self.assertEqual(command.qualified_name, "community")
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
        view.show_section.assert_called_once_with("community", picker=False)
        files.assert_called_once_with("community", view.design)
        interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
        self.assertIs(interaction.edit_original_response.await_args.kwargs["view"], view)
        attachment.close.assert_called_once()

    async def test_ticket_dropdown_keeps_setup_admin_only_and_manage_available(self):
        from ky_bot.tickets.command import Tickets

        cog = SimpleNamespace(
            store=SimpleNamespace(by_channel=AsyncMock(return_value={"id": "test-ticket"})),
            admin=AsyncMock(),
            action=AsyncMock(),
        )
        interaction = SimpleNamespace(
            permissions=discord.Permissions.none(),
            guild_id=10,
            channel_id=30,
            response=SimpleNamespace(defer=AsyncMock()),
        )
        command = Tickets.ticket
        self.assertEqual(command.qualified_name, "ticket")
        self.assertIn("manage", [choice.value for choice in command.parameters[0].choices])
        with self.assertRaises(discord.app_commands.MissingPermissions):
            await command.callback(cog, interaction, "panels")
        cog.admin.assert_not_awaited()
        cog.store.by_channel.assert_not_awaited()

        await command.callback(cog, interaction, "manage")
        cog.action.assert_awaited_once_with(interaction, "test-ticket", "manage")
        interaction.permissions = discord.Permissions(administrator=True)
        with patch("ky_bot.tickets.command.private_admin_parent", new_callable=AsyncMock) as parent:
            await command.callback(cog, interaction, "panels")
        cog.admin.assert_awaited_once_with(interaction, parent.return_value, page="panels")
        interaction.response.defer.assert_awaited_once_with(ephemeral=True, thinking=True)
