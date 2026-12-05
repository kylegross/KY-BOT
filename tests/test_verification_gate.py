import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from ky_bot.verification.model import defaults
from ky_bot.verification.permissions import (
    apply_gate,
    permission_snapshot,
    restrict_channel,
    validate_setup,
)
from ky_bot.verification.store import Store


class VerificationGateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = await Store.open(":memory:")
        self.addAsyncCleanup(self.store.close)
        self.guild = SimpleNamespace(id=1, get_member=lambda _: None)
        self.state = SimpleNamespace(http=SimpleNamespace())
        self.guild._state = self.state
        self.roles = {
            ident: discord.Role(
                guild=self.guild,
                state=self.state,
                data={"id": str(ident), "name": str(ident), "permissions": "0"},
            )
            for ident in (1, 10, 11, 12)
        }
        self.guild.default_role = self.roles[1]
        self.guild.get_role = self.roles.get
        self.data = {}
        for ident, kind in ((20, 0), (22, 0), (30, 4)):
            self.data[ident] = dict(
                id=str(ident),
                type=kind,
                name=str(ident),
                position=0,
                parent_id="30" if kind == 0 else None,
                permission_overwrites=[
                    dict(id="1", type=0, allow="0", deny="1024"),
                    dict(id="11", type=0, allow="0", deny="1024"),
                    dict(id="12", type=0, allow="1024", deny="0"),
                    dict(id="991", type=1, allow="1024", deny="0"),
                    dict(id="10", type=0, allow="0", deny="4096"),
                ],
            )

        def channel(ident):
            payload = copy.deepcopy(self.data[ident])
            cls = discord.CategoryChannel if payload["type"] == 4 else discord.TextChannel
            return cls(guild=self.guild, state=self.state, data=payload)

        self.channel = channel
        self.guild.get_channel = channel
        self.guild.fetch_channel = AsyncMock(side_effect=channel)
        self.guild.fetch_channels = AsyncMock(side_effect=lambda: [channel(i) for i in self.data])
        self.state.http.get_all_guild_channels = AsyncMock(
            side_effect=lambda _: copy.deepcopy(list(self.data.values()))
        )
        self.state.http.get_channel = AsyncMock(
            side_effect=lambda ident: copy.deepcopy(self.data[ident])
        )

        async def edit(channel_id, role_id, allow, deny, kind, reason=None):
            self.assertEqual(role_id, 10)
            self.assertEqual(kind, 0)
            self.assertNotEqual(channel_id, 30)
            rows = self.data[channel_id]["permission_overwrites"]
            rows[:] = [row for row in rows if int(row["id"]) != role_id]
            rows.append(dict(id=str(role_id), type=kind, allow=allow, deny=deny))

        self.state.http.edit_channel_permissions = AsyncMock(side_effect=edit)
        self.cog = SimpleNamespace(
            store=self.store,
            roles=SimpleNamespace(
                checked_roles=AsyncMock(return_value=[self.roles[10], self.roles[11]])
            ),
        )
        self.config = defaults() | dict(channel=20, entry_role=10, verified_role=11)

    async def test_real_role_specific_requests_preserve_all_other_overwrites(self):
        before = {i: permission_snapshot(self.data[i]) for i in self.data}
        await apply_gate(self.cog, self.guild, SimpleNamespace(id=50), self.config)
        self.assertEqual(self.state.http.edit_channel_permissions.await_count, 2)
        self.assertEqual(permission_snapshot(self.data[30]), before[30])
        for ident in (20, 22):
            after = permission_snapshot(self.data[ident])
            for target in ("role:1", "role:11", "role:12", "member:991"):
                self.assertEqual(after[target], before[ident][target])
            self.assertEqual(
                self.channel(ident).overwrites_for(self.roles[10]).view_channel, ident == 20
            )
            self.assertFalse(self.channel(ident).overwrites_for(self.roles[10]).send_tts_messages)
        rows = await self.store.execute(
            "SELECT before_data,after_data,state FROM verification_permission_changes", many=True
        )
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row[2] == "verified" for row in rows))
        self.assertTrue(all("member:991" in json.loads(row[0]) for row in rows))

    async def test_unchanged_role_does_not_send_another_request(self):
        await apply_gate(self.cog, self.guild, SimpleNamespace(id=50), self.config)
        self.state.http.edit_channel_permissions.reset_mock()
        await apply_gate(self.cog, self.guild, SimpleNamespace(id=50), self.config)
        self.state.http.edit_channel_permissions.assert_not_awaited()

    async def test_detects_missing_uncached_member_override_and_stops(self):
        original = self.state.http.edit_channel_permissions.side_effect

        async def faulty(*args, **kwargs):
            await original(*args, **kwargs)
            self.data[args[0]]["permission_overwrites"] = [
                r for r in self.data[args[0]]["permission_overwrites"] if r["type"] == 0
            ]

        self.state.http.edit_channel_permissions.side_effect = faulty
        with self.assertRaisesRegex(ValueError, "Stopped further changes"):
            await apply_gate(self.cog, self.guild, SimpleNamespace(id=50), self.config)
        self.assertEqual(self.state.http.edit_channel_permissions.await_count, 1)
        row = await self.store.execute("SELECT state FROM verification_permission_changes")
        self.assertEqual(row[0], "conflict")

    async def test_category_creation_is_not_modified(self):
        await restrict_channel(self.cog, self.guild, 30, self.roles[10], False)
        self.state.http.edit_channel_permissions.assert_not_awaited()

    async def test_unknown_channel_type_is_restricted_and_checked_without_factory(self):
        self.data[40] = copy.deepcopy(self.data[22]) | dict(id="40", type=21)
        self.guild.fetch_channels.side_effect = discord.InvalidData("Unknown channel type 21")
        self.guild.fetch_channel.side_effect = discord.InvalidData("Unknown channel type 21")
        await apply_gate(self.cog, self.guild, SimpleNamespace(id=50), self.config)
        value = permission_snapshot(self.data[40])["role:10"]
        self.assertTrue(discord.Permissions(value[1]).view_channel)
        self.assertEqual(permission_snapshot(self.data[40])["member:991"], [1024, 0])
        with patch(
            "ky_bot.verification.permissions.validate_parent", return_value=self.channel(20)
        ):
            await validate_setup(
                self.cog,
                self.guild,
                SimpleNamespace(id=50),
                self.config | dict(require_rules=False),
            )
        self.guild.fetch_channels.assert_not_awaited()
        self.guild.fetch_channel.assert_not_awaited()

    async def test_unknown_channel_with_inherited_denial_allows_publish(self):
        self.data[40] = copy.deepcopy(self.data[22]) | dict(id="40", type=21)
        self.config["require_rules"] = False
        await apply_gate(self.cog, self.guild, SimpleNamespace(id=50), self.config)
        self.data[40]["permission_overwrites"] = [
            r for r in self.data[40]["permission_overwrites"] if r["id"] != "10"
        ]
        self.state.http.edit_channel_permissions.reset_mock()
        with patch(
            "ky_bot.verification.permissions.validate_parent", return_value=self.channel(20)
        ):
            await validate_setup(self.cog, self.guild, SimpleNamespace(id=50), self.config)
        self.state.http.edit_channel_permissions.assert_not_awaited()

    async def test_rules_only_publish_checks_access_without_changing_overwrites(self):
        config = self.config | dict(require_rules=False, require_staff=False)
        await apply_gate(self.cog, self.guild, SimpleNamespace(id=50), config)
        self.state.http.edit_channel_permissions.reset_mock()
        before = copy.deepcopy(self.data)
        with patch("ky_bot.confessions.command.destination", return_value=self.channel(20)):
            await validate_setup(self.cog, self.guild, SimpleNamespace(id=50), config)
            self.data[22]["permission_overwrites"].append(
                dict(id="10", type=0, allow="1024", deny="0")
            )
            self.data[22]["name"] = "staff-chat"
            with self.assertRaisesRegex(ValueError, "Newcomer access.*outside") as error:
                await validate_setup(self.cog, self.guild, SimpleNamespace(id=50), config)
            self.assertIn("**#staff-chat** (channel ID: 22)", str(error.exception))
        self.state.http.edit_channel_permissions.assert_not_awaited()
        self.assertEqual(before[20], self.data[20])

    async def test_server_hub_is_not_checked_or_edited_as_a_regular_channel(self):
        self.data[40] = dict(id="40", type=20, name="server-hub", permission_overwrites=[])
        config = self.config | dict(require_rules=False)
        await apply_gate(self.cog, self.guild, SimpleNamespace(id=50), config)
        edited = [call.args[0] for call in self.state.http.edit_channel_permissions.call_args_list]
        self.assertNotIn(40, edited)
        with patch(
            "ky_bot.verification.permissions.validate_parent", return_value=self.channel(20)
        ):
            await validate_setup(self.cog, self.guild, SimpleNamespace(id=50), config)
        self.state.http.edit_channel_permissions.reset_mock()
        await restrict_channel(self.cog, self.guild, 40, self.roles[10], False)
        self.state.http.edit_channel_permissions.assert_not_awaited()


class EffectiveEntryAccessTests(unittest.TestCase):
    def test_member_audit_skips_hub_but_still_rejects_visible_regular_channels(self):
        from discord.enums import try_enum

        from ky_bot.verification.permissions import audit_member

        hub = SimpleNamespace(id=40, type=try_enum(discord.ChannelType, 20))
        member = SimpleNamespace(guild=SimpleNamespace(channels=[hub]))
        audit_member(member, defaults())
        member.guild.channels.append(
            SimpleNamespace(
                id=22,
                type=discord.ChannelType.text,
                permissions_for=lambda _: SimpleNamespace(view_channel=True),
            )
        )
        with self.assertRaisesRegex(ValueError, "overrides"):
            audit_member(member, defaults())

    def test_effective_visibility_respects_everyone_and_entry_only(self):
        from ky_bot.verification.permissions import entry_can_view

        guild = SimpleNamespace(
            id=1, default_role=SimpleNamespace(permissions=discord.Permissions(0))
        )
        entry = SimpleNamespace(id=10, permissions=discord.Permissions(0))
        channel = dict(id="20", type=0, permission_overwrites=[])
        self.assertFalse(entry_can_view(channel, guild, entry))
        channel["permission_overwrites"] = [dict(id="1", type=0, allow="1024", deny="0")]
        self.assertTrue(entry_can_view(channel, guild, entry))
        channel["permission_overwrites"].append(dict(id="10", type=0, allow="0", deny="1024"))
        self.assertFalse(entry_can_view(channel, guild, entry))
        channel["permission_overwrites"] = [dict(id="10", type=0, allow="1024", deny="0")]
        self.assertTrue(entry_can_view(channel, guild, entry))
        channel["permission_overwrites"] = [dict(id="99", type=0, allow="1024", deny="0")]
        self.assertFalse(entry_can_view(channel, guild, entry))
