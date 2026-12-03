import asyncio
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from ky_bot.admin_functions.invite_contest import (
    ContestPrizes,
    InviteContests,
    ViewPrizes,
    defaults,
    leaderboard,
    prize_label,
)
from ky_bot.admin_functions.invite_prizes import Customize, InvitePrizes
from ky_bot.admin_functions.settings_repository import open_settings
from ky_bot.dashboard.invite_contest import award, save_prize


class Role:
    def __init__(self, ident, name="Prize"):
        self.id, self.name, self.position, self.managed = ident, name, 1, False
        self.permissions = discord.Permissions.none()
        self.edits = []

    def is_default(self):
        return False

    def __ge__(self, other):
        return self.position >= other.position

    async def edit(self, **kwargs):
        self.edits.append(kwargs)
        self.name = kwargs["name"]
        return self


class InvitePrizeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.context = open_settings(Path(":memory:"))
        self.repository = await self.context.__aenter__()
        self.member = SimpleNamespace(id=50, send=AsyncMock(), add_roles=AsyncMock())
        self.bot_member = SimpleNamespace(
            guild_permissions=SimpleNamespace(manage_roles=True), top_role=Role(999)
        )
        self.bot_member.top_role.position = 100
        self.created = []

        async def create(**kwargs):
            role = Role(200 + len(self.created), kwargs["name"])
            self.created.append(role)
            return role

        self.guild = SimpleNamespace(
            id=1,
            name="Prize Server",
            emojis=[],
            features=["ROLE_ICONS"],
            fetch_member=AsyncMock(
                side_effect=lambda user: self.bot_member if user == 999 else self.member
            ),
            fetch_roles=AsyncMock(side_effect=lambda: self.created),
            create_role=AsyncMock(side_effect=create),
        )
        self.bot = SimpleNamespace(
            server_settings=SimpleNamespace(repository=self.repository),
            user=SimpleNamespace(id=999),
            get_guild=lambda _: self.guild,
        )
        self.service = InviteContests(self.bot)
        self.cog = InvitePrizes(self.bot)
        self.bot.get_cog = lambda name: (
            SimpleNamespace(contests=self.service)
            if name == "Activity"
            else self.cog
            if name == "InvitePrizes"
            else None
        )
        self.contest = dict(token="a" * 32, ends=time.time() - 1, config=defaults())
        self.prize = dict(id="b" * 32, place=1, kind="gradient")

    async def asyncTearDown(self):
        await self.context.__aexit__(None, None, None)

    async def offer(self):
        return await self.cog.offer(self.guild, self.contest, self.prize, 50)

    async def claim(self, token, owner=50, **kwargs):
        return await self.cog.claim(
            owner,
            token,
            kwargs.get("name", "My prize"),
            "🌸",
            kwargs.get("primary", "#123456"),
            "#ABCDEF",
        )

    async def test_admin_selects_prize_type_without_preselecting_role_or_colors(self):
        config = defaults()
        save_prize(self.guild, config, dict(index="0", place="1", kind="gradient"))
        prize = config["prizes"][0]
        self.assertTrue(prize["winner_customizes"])
        self.assertEqual((prize["role"], prize["primary"], prize["secondary"]), ("", "", ""))
        self.assertNotIn("<@&", prize_label(prize))

    async def test_winner_gets_a_separate_permissionless_role_with_their_choices(self):
        first = await self.offer()
        second = await self.offer()
        self.assertEqual(first["token"], second["token"])
        self.member.send.assert_awaited_once()
        role = await self.claim(first["token"])
        self.assertEqual(role.name, "My prize")
        self.assertEqual(role.edits[0]["colour"], 0x123456)
        self.assertEqual(role.edits[0]["secondary_colour"], 0xABCDEF)
        self.assertEqual(self.guild.create_role.call_args.kwargs["permissions"].value, 0)
        self.member.add_roles.assert_awaited_once()
        self.assertEqual((await self.cog.get(first["token"]))["state"], "claimed")
        with self.assertRaisesRegex(ValueError, "already"):
            await self.claim(first["token"])
        self.guild.create_role.assert_awaited_once()

    async def test_only_the_winner_can_claim_and_invalid_colors_do_not_create_roles(self):
        claim = await self.offer()
        with self.assertRaisesRegex(ValueError, "winner"):
            await self.claim(claim["token"], owner=51)
        with self.assertRaisesRegex(ValueError, "HEX"):
            await self.claim(claim["token"], primary="wrong")
        self.guild.create_role.assert_not_awaited()

    async def test_concurrent_claims_create_and_grant_only_one_role(self):
        claim = await self.offer()
        results = await asyncio.gather(
            self.claim(claim["token"]), self.claim(claim["token"]), return_exceptions=True
        )
        self.assertEqual(sum(isinstance(result, ValueError) for result in results), 1)
        self.guild.create_role.assert_awaited_once()
        self.member.add_roles.assert_awaited_once()

    async def test_failed_assignment_reuses_same_role_after_restart(self):
        claim = await self.offer()
        self.member.add_roles.side_effect = RuntimeError("Temporary delivery error")
        with self.assertRaises(RuntimeError):
            await self.claim(claim["token"])
        self.member.add_roles.side_effect = None
        self.cog = InvitePrizes(self.bot)
        await self.claim(claim["token"])
        self.guild.create_role.assert_awaited_once()

    async def test_closed_dms_keep_claim_available_and_creation_permission_is_rechecked(self):
        self.member.send.side_effect = discord.Forbidden(
            SimpleNamespace(status=403, reason="Forbidden"), "Closed DMs"
        )
        claim = await self.offer()
        self.assertEqual(claim["state"], "ready")
        self.bot_member.guild_permissions.manage_roles = False
        with self.assertRaisesRegex(ValueError, "Manage Roles"):
            await self.claim(claim["token"])
        self.guild.create_role.assert_not_awaited()

    async def test_awarding_role_prizes_offers_claims_without_changing_shared_roles(self):
        self.service.standings = AsyncMock(return_value=[(50, 10, 0, 0)])
        self.contest["config"]["prizes"] = [self.prize]
        await award(self.bot, self.guild, self.service, self.contest)
        self.member.send.assert_awaited_once()
        self.guild.create_role.assert_not_awaited()
        self.member.add_roles.assert_not_awaited()
        modal = Customize(self.cog, "a" * 32, "gradient")
        self.assertEqual(len(modal.children), 3)

    async def test_native_menu_shares_types_and_keeps_role_icons_separate(self):
        self.contest["config"]["prizes"] = [self.prize]
        setup = SimpleNamespace(
            service=self.service, interaction_check=AsyncMock(return_value=True)
        )
        view = ContestPrizes(setup, self.contest)
        self.assertEqual(
            {o.value for o in view.types.options}, {"xp", "custom", "role", "gradient", "emoji"}
        )
        self.assertLessEqual(view.total_children_count, 40)
        self.assertEqual(len(Customize(self.cog, "a" * 32, "role").children), 2)
        self.assertEqual(len(Customize(self.cog, "a" * 32, "emoji").children), 1)
        self.prize["kind"] = "role"
        claim = await self.offer()
        role = await self.claim(claim["token"])
        self.assertEqual(role.name, "My prize")
        self.assertNotIn("display_icon", role.edits[0])
        self.assertNotIn("secondary_colour", role.edits[0])

    async def test_name_emoji_prize_uses_role_icon_without_changing_name_or_color(self):
        self.prize["kind"] = "emoji"
        claim = await self.offer()
        role = await self.cog.claim(50, claim["token"], "", "🌸", "", "")
        self.assertEqual(role.edits[0]["display_icon"], "🌸")
        self.assertNotIn("colour", role.edits[0])
        self.assertEqual(role.edits[0]["position"], 99)
        self.assertEqual(len(Customize(self.cog, claim["token"], "emoji").children), 1)

    async def test_placements_receive_only_their_configured_prizes(self):
        self.service.standings = AsyncMock(return_value=[(50, 10, 0, 0), (51, 8, 0, 0)])
        self.cog.offer = AsyncMock()
        first = dict(self.prize, id="first-role", place=1, kind="role")
        extra = dict(self.prize, id="first-icon", place=1, kind="emoji")
        second = dict(self.prize, id="second-gradient", place=2, kind="gradient")
        self.contest["config"]["prizes"] = [first, extra, second]
        await award(self.bot, self.guild, self.service, self.contest)
        self.assertEqual(
            [(call.args[2]["id"], call.args[3]) for call in self.cog.offer.await_args_list],
            [("first-role", 50), ("first-icon", 50), ("second-gradient", 51)],
        )

    async def test_native_editor_saves_separate_prizes_for_the_same_place(self):
        now = time.time()
        await self.service.save(1, now + 60, now + 3600, defaults())
        setup = SimpleNamespace(
            service=self.service, interaction_check=AsyncMock(return_value=True)
        )
        interaction = SimpleNamespace(
            guild_id=1,
            guild=self.guild,
            response=SimpleNamespace(edit_message=AsyncMock(), send_message=AsyncMock()),
        )
        for kind in ("role", "emoji"):
            view = ContestPrizes(setup, await self.service.get(1))
            view.kind = kind
            await view.persist(interaction)
        interaction.response.send_message.assert_not_awaited()
        prizes = (await self.service.get(1))["config"]["prizes"]
        self.assertEqual([(p["place"], p["kind"]) for p in prizes], [(1, "role"), (1, "emoji")])

    async def test_public_leaderboard_has_prize_button_instead_of_reward_list(self):
        self.contest["starts"] = time.time() - 100
        self.contest["config"]["prizes"] = [
            dict(self.prize, kind="custom", custom="Special reward")
        ]
        files, view = await leaderboard(self.guild, self.contest, [], "Live standings")
        self.addCleanup(view.stop)
        for file in files:
            self.addCleanup(file.close)
        texts = [
            item.content
            for item in view.walk_children()
            if isinstance(item, discord.ui.TextDisplay)
        ]
        self.assertNotIn("Special reward", "\n".join(texts))
        self.assertTrue(any(isinstance(item, ViewPrizes) for item in view.walk_children()))
        self.assertTrue(any("Starts" in text and "Ends" in text for text in texts))

    async def test_prize_popup_is_private_and_groups_rewards_by_placement(self):
        self.contest["config"]["prizes"] = [
            dict(self.prize, place=2, kind="emoji"),
            dict(self.prize, place=1, kind="custom", custom="Discord bundle"),
            dict(self.prize, place=2, kind="gradient"),
            dict(self.prize, place=3, kind="role"),
        ]
        activity = SimpleNamespace(
            contests=SimpleNamespace(get=AsyncMock(return_value=self.contest))
        )
        interaction = SimpleNamespace(
            guild_id=1,
            client=SimpleNamespace(get_cog=lambda _: activity),
            response=SimpleNamespace(defer=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        await ViewPrizes(self.contest["token"]).callback(interaction)
        result = interaction.followup.send.call_args.kwargs
        self.assertTrue(result["ephemeral"])
        view = result["view"]
        self.addCleanup(view.stop)
        texts = [
            item.content
            for item in view.walk_children()
            if isinstance(item, discord.ui.TextDisplay)
        ]
        self.assertEqual(
            texts, ["• Discord bundle", "• Custom role icon\n• Custom gradient", "• Custom role"]
        )
        self.assertEqual(len(result["files"]), 5)

    async def test_emoji_claim_stays_available_when_server_has_no_role_icon_support(self):
        self.guild.features = []
        self.prize["kind"] = "emoji"
        claim = await self.offer()
        with self.assertRaisesRegex(ValueError, "role-icon support"):
            await self.cog.claim(50, claim["token"], "", "🌸", "", "")
        self.guild.create_role.assert_not_awaited()
        self.assertEqual((await self.cog.get(claim["token"]))["state"], "ready")
