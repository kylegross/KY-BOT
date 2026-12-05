"""Dashboard settings and adjustments use the real Leveling store and service."""

import io
import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
from aiohttp import ClientTimeout, web
from aiohttp.test_utils import TestClient, TestServer
from multidict import MultiDict
from PIL import Image

from ky_bot.admin_functions.settings_repository import open_settings
from ky_bot.admin_functions.settings_service import SettingsService
from ky_bot.dashboard import ROOT, STATIC
from ky_bot.dashboard.command_center import DashboardCommandCenter
from ky_bot.dashboard.leveling import DashboardLeveling
from ky_bot.leveling.artwork import level_card
from ky_bot.leveling.service import LevelingService
from ky_bot.leveling.store import MAX_XP, LevelStore
from ky_bot.leveling.styling import seed

BASE = ROOT + "manage/1/leveling"
ORIGIN = "https://dashboard.example"
BIG_ROLE = 1570542171608584229


class Role:
    def __init__(self, guild, ident, name, position, *, managed=False, permissions=None):
        self.guild, self.id, self.name, self.position = guild, ident, name, position
        self.managed = managed
        self.permissions = permissions or discord.Permissions.none()

    def is_default(self):
        return self.id == self.guild.id

    def __ge__(self, other):
        return self.position >= other.position


class LevelingDashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.context = open_settings(Path(":memory:"))
        self.repository = await self.context.__aenter__()
        self.store = await LevelStore.open(":memory:")
        self.actor = SimpleNamespace(
            id=50,
            display_name="Administrator",
            bot=False,
            guild_permissions=discord.Permissions.all(),
        )
        self.member = SimpleNamespace(
            id=70,
            display_name="Example member",
            bot=False,
            add_roles=AsyncMock(),
            remove_roles=AsyncMock(),
            get_role=lambda _: None,
            roles=[],
            mention="<@70>",
        )
        self.bot_member = SimpleNamespace(id=71, display_name="Bot", bot=True)
        self.guild = SimpleNamespace(
            id=1,
            name="Example Server",
            icon=None,
            categories=[],
            members=[self.actor, self.member],
            text_channels=[],
            channels=[],
        )
        self.actor.guild = self.member.guild = self.bot_member.guild = self.guild
        self.guild.me = SimpleNamespace(
            id=99,
            guild_permissions=discord.Permissions.all(),
            top_role=SimpleNamespace(position=100),
        )
        self.roles = [
            Role(self.guild, 1, "@everyone", 0),
            Role(self.guild, BIG_ROLE, "Example reward", 10),
            Role(self.guild, 201, "Another reward", 20),
            Role(
                self.guild,
                202,
                "Administrator",
                30,
                permissions=discord.Permissions(administrator=True),
            ),
            Role(self.guild, 203, "Managed role", 5, managed=True),
            Role(self.guild, 204, "Too high", 101),
        ]
        self.guild.roles = self.roles
        self.guild.get_role = lambda ident: next((r for r in self.roles if r.id == ident), None)
        self.channels = []
        for ident, kind in (
            (20, discord.ChannelType.text),
            (21, discord.ChannelType.voice),
            (22, discord.ChannelType.forum),
            (23, discord.ChannelType.stage_voice),
        ):
            channel = Mock(
                spec=discord.TextChannel
                if kind == discord.ChannelType.text
                else discord.VoiceChannel
            )
            channel.id, channel.name, channel.category_id = ident, f"channel-{ident}", None
            channel.type, channel.guild = kind, self.guild
            channel.permissions_for.return_value = discord.Permissions.all()
            channel.send = AsyncMock()
            self.channels.append(channel)
        self.guild.channels = self.channels
        self.guild.text_channels = self.channels[:1]
        self.guild.get_channel = lambda ident: next(
            (c for c in self.channels if c.id == ident), None
        )
        self.guild.get_member = lambda ident: {
            50: self.actor,
            70: self.member,
            71: self.bot_member,
        }.get(ident)
        self.guild.fetch_member = AsyncMock(
            side_effect=discord.NotFound(
                SimpleNamespace(status=404, reason="Not found"), "Unknown member"
            )
        )
        avatar = SimpleNamespace(read=AsyncMock(return_value=None))
        avatar.with_format = lambda _: avatar
        avatar.with_size = lambda _: avatar
        self.actor.display_avatar = self.member.display_avatar = avatar
        self.bot = SimpleNamespace(
            server_settings=SettingsService(self.repository), checklists=None
        )
        self.service = LevelingService(self.bot, self.store)
        self.cog = SimpleNamespace(bot=self.bot, store=self.store, service=self.service)
        self.bot.get_cog = lambda name: self.cog if name == "Leveling" else None
        self.center = DashboardCommandCenter(
            SimpleNamespace(settings=SimpleNamespace(origin=ORIGIN), install_button=lambda **_: ""),
            self.bot,
        )
        self.center.administrator = AsyncMock(return_value=(self.guild, self.actor))
        self.center.selector = Mock(return_value="")
        self.controller = DashboardLeveling(self.center)
        app = web.Application()
        self.controller.register(app.router)

        async def lettering(request):
            from ky_bot.dashboard.styling import lettering

            return web.Response(body=lettering(request.query["text"]), content_type="image/png")

        app.router.add_get(ROOT + "lettering", lettering)
        app.router.add_static(ROOT, STATIC)
        self.client = TestClient(TestServer(app), timeout=ClientTimeout(total=20))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        await self.store.close()
        await self.context.__aexit__(None, None, None)

    async def fields(self, view="setup", **updates):
        _, _, draft, state, source = await self.controller.load(self.guild, self.actor, view)
        config = state["config"]
        values = dict(
            view=view,
            action="apply",
            source=source,
            draft_revision=draft["revision"] if draft else "",
        )
        if view == "setup":
            values.update(
                {
                    key: str(config[key])
                    for key in (
                        "message_min",
                        "message_max",
                        "message_cooldown",
                        "voice_xp",
                        "voice_interval",
                    )
                }
            )
            values.update(
                {
                    key: "on"
                    for key in ("enabled", "message_enabled", "voice_enabled")
                    if config[key]
                }
            )
        elif view == "rewards":
            values["rewards"] = json.dumps(config["rewards"])
        else:
            values.update(
                {
                    key: str(config[key])
                    for key in (
                        "card_title",
                        "announcement_text",
                        "card_height",
                        "title_size",
                        "name_size",
                    )
                }
            )
            values.update(
                styling=json.dumps(seed(config["card_styling"])),
                styling_changed="0",
                announcement_channel=str(config["announcement_channel"] or ""),
            )
            if state["announcements"]:
                values["announcements"] = "on"
        values.update(updates)
        return MultiDict(values)

    async def post(self, fields, *, preview=False, origin=ORIGIN):
        return await self.client.post(
            BASE + ("/preview" if preview else ""),
            data=fields,
            headers={"Origin": origin},
            allow_redirects=False,
        )

    async def review(self, **updates):
        fields = (
            dict(action="review-adjustment", member="70", adjustment="add", amount="100") | updates
        )
        response = await self.post(fields)
        self.assertEqual(response.status, 200, await response.text())
        html = (await response.json())["review_html"]
        return re.search(r'name="review" value="([a-f0-9]{32})"', html)[1]

    async def test_all_five_views_are_read_only(self):
        for view in ("setup", "rewards", "messages", "leaderboard", "members"):
            response = await self.client.get(BASE + "?view=" + view)
            self.assertEqual(response.status, 200, await response.text())
            body = await response.text()
            self.assertIn("leveling.js", body)
            self.assertIn("Members &amp; Invites", body)
            if view == "messages":
                self.assertIn("data:image/png;base64,", body)
                self.assertEqual(body.count("data-styling-editor"), 1)
            elif view == "leaderboard":
                self.assertIn('class="leveling-empty">No XP earned yet.', body)
        self.assertIsNone((await self.store.config(1))[0])
        self.assertEqual((await self.store.leaderboard(1))[1], 0)
        self.member.add_roles.assert_not_awaited()
        self.channels[0].send.assert_not_awaited()

    async def test_setup_draft_then_apply_preserves_xp_and_invalidates_voice(self):
        await self.store.adjust(1, 70, "add", 500, actor=50, operation=1)
        self.service.voice = {(1, 70): "pending", (2, 70): "other server"}
        fields = await self.fields(
            action="draft",
            enabled="",
            voice_enabled="on",
            message_min="10",
            message_max="30",
            voice_xp="7",
        )
        fields.add("excluded_channels", "21")
        fields.add("excluded_channels", "22")
        fields.add("excluded_roles", "201")
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        self.assertTrue((await self.store.config(1))[1]["enabled"])
        fields["action"] = "apply"
        fields["draft_revision"] = (await self.controller.drafts.get(1, 50, "leveling-setup", 0))[
            "revision"
        ]
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        config = (await self.store.config(1))[1]
        self.assertFalse(config["enabled"])
        self.assertEqual(config["excluded_channels"], [21, 22])
        self.assertEqual(config["excluded_roles"], [201])
        self.assertEqual(config["message_max"], 30)
        self.assertEqual(await self.store.member_xp(1, 70), 500)
        self.assertEqual(self.service.voice, {(2, 70): "other server"})
        self.assertIsNone(await self.controller.drafts.get(1, 50, "leveling-setup", 0))

    async def test_stale_live_and_private_drafts_cannot_overwrite(self):
        fields = await self.fields(action="draft")
        self.assertEqual((await self.post(fields)).status, 303)
        self.assertEqual((await self.post(fields)).status, 400)
        fields = await self.fields()
        await self.store.configure(1, None, message_min=20)
        response = await self.post(fields)
        self.assertEqual(response.status, 400)
        fields["action"] = "discard"
        self.assertEqual((await self.post(fields)).status, 303)
        self.assertEqual((await self.store.config(1))[1]["message_min"], 20)

    async def test_reward_ids_remain_exact_and_native_role_guards_apply(self):
        response = await self.post(
            await self.fields("rewards", rewards=json.dumps({"1": str(BIG_ROLE)}))
        )
        self.assertEqual(response.status, 303, await response.text())
        self.assertEqual((await self.store.config(1))[1]["rewards"], {"1": BIG_ROLE})
        html = await (await self.client.get(BASE + "?view=rewards")).text()
        self.assertIn(str(BIG_ROLE), html)
        for role in (202, 203, 204, 999):
            response = await self.post(
                await self.fields("rewards", rewards=json.dumps({"2": role}))
            )
            self.assertEqual(response.status, 400, await response.text())
        response = await self.post(await self.fields("rewards", rewards="{}"))
        self.assertEqual(response.status, 303)
        self.member.remove_roles.assert_not_awaited()

    async def test_message_preview_drafts_and_shared_colors_use_native_card(self):
        style = seed()
        style["overall"] = dict(mode="custom", palette=dict(base="#38AABB", highlight="#F1FFAA"))
        style["overrides"]["accent"] = dict(mode="solid", palette=dict(base="#445566"))
        style["saved"]["Ocean"] = dict(base="#38AABB")
        fields = await self.fields(
            "messages",
            action="draft",
            announcements="on",
            card_title="CONGRATS",
            card_height="300",
            styling_changed="1",
            styling=json.dumps(style),
        )
        response = await self.post(fields, preview=True)
        self.assertEqual(response.status, 200, await response.text())
        self.assertIn("data:image/png;base64,", (await response.json())["html"])
        self.assertIsNone((await self.store.config(1))[0])
        self.assertEqual((await self.post(fields)).status, 303)
        fields = await self.fields("messages", announcements="on", action="apply")
        self.assertEqual((await self.post(fields)).status, 400)
        fields["announcement_channel"] = "20"
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        config = (await self.store.config(1))[1]
        self.assertEqual((config["card_title"], config["card_height"]), ("CONGRATS", 300))
        self.assertEqual(config["card_styling"]["overall"]["palette"]["base"], "#38AABB")
        image = Image.open(io.BytesIO(await self.service.render_card(self.member, 1)))
        self.assertEqual(image.size, (1440, 300))
        self.assertEqual(image.getpixel((9, 50))[:3], (68, 85, 102))
        self.assertIn("Ocean", await self.repository.get_palettes(1))
        self.channels[0].send.assert_not_awaited()

    async def test_disabling_announcements_preserves_earning_and_formatting(self):
        revision, _ = await self.store.configure(
            1, None, announcement_channel=20, card_title="HELLO"
        )
        response = await self.post(await self.fields("messages", announcements=""))
        self.assertEqual(response.status, 303, await response.text())
        config = (await self.store.config(1))[1]
        self.assertIsNone(config["announcement_channel"])
        self.assertTrue(config["enabled"])
        self.assertEqual(config["card_title"], "HELLO")

    async def test_review_and_confirm_once_use_native_reward_path_without_announcement(self):
        await self.store.configure(1, None, rewards={"1": BIG_ROLE}, announcement_channel=20)
        token = await self.review()
        self.assertEqual(await self.store.member_xp(1, 70), 0)
        self.member.add_roles.assert_not_awaited()
        response = await self.post(dict(action="confirm-adjustment", review=token))
        self.assertEqual(response.status, 400)
        response = await self.post(
            dict(
                action="confirm-adjustment",
                review=token,
                confirm="adjust",
                member="71",
                amount="999999",
                adjustment="remove",
            )
        )
        self.assertEqual(response.status, 303, await response.text())
        self.assertEqual(await self.store.member_xp(1, 70), 100)
        self.assertEqual(await self.store.member_xp(1, 71), 0)
        self.member.add_roles.assert_awaited_once()
        self.channels[0].send.assert_not_awaited()
        self.assertEqual(
            (
                await self.post(dict(action="confirm-adjustment", review=token, confirm="adjust"))
            ).status,
            400,
        )

    async def test_changed_xp_or_config_invalidates_review_atomically(self):
        token = await self.review()
        await self.store.adjust(1, 70, "add", 5, actor=50, operation=10)
        response = await self.post(
            dict(action="confirm-adjustment", review=token, confirm="adjust")
        )
        self.assertEqual(response.status, 400, await response.text())
        self.assertEqual(await self.store.member_xp(1, 70), 5)
        token = await self.review()
        await self.store.configure(1, None, message_min=20)
        response = await self.post(
            dict(action="confirm-adjustment", review=token, confirm="adjust")
        )
        self.assertEqual(response.status, 400)
        self.assertEqual(await self.store.member_xp(1, 70), 5)

    async def test_reviews_and_drafts_are_owner_bound_and_expire(self):
        token = await self.review()
        await self.post(await self.fields(action="draft"))
        self.actor.id = 51
        response = await self.post(
            dict(action="confirm-adjustment", review=token, confirm="adjust")
        )
        self.assertEqual(response.status, 400)
        self.assertIsNone((await self.controller.load(self.guild, self.actor, "setup"))[2])
        self.actor.id = 50
        await self.repository.connection.execute("UPDATE automation_cleanup_reviews SET expires=0")
        response = await self.post(
            dict(action="confirm-adjustment", review=token, confirm="adjust")
        )
        self.assertEqual(response.status, 400)
        self.assertIn("expired", (await response.json())["error"])

    async def test_native_remove_and_set_level_work_while_paused(self):
        await self.store.configure(1, None, enabled=False)
        token = await self.review(adjustment="level", amount="3")
        response = await self.post(
            dict(action="confirm-adjustment", review=token, confirm="adjust")
        )
        self.assertEqual(response.status, 303)
        self.assertEqual(await self.store.member_xp(1, 70), 600)
        token = await self.review(adjustment="remove", amount=str(MAX_XP))
        self.assertEqual(
            (
                await self.post(dict(action="confirm-adjustment", review=token, confirm="adjust"))
            ).status,
            303,
        )
        self.assertEqual(await self.store.member_xp(1, 70), 0)
        self.assertFalse((await self.store.config(1))[1]["enabled"])

    async def test_rankings_are_server_scoped_and_paginated(self):
        for member in range(100, 111):
            await self.store.adjust(1, member, "add", member, actor=50, operation=member)
        await self.store.adjust(2, 500, "add", MAX_XP, actor=50, operation=500)
        response = await self.client.get(BASE + "?view=leaderboard&page=1")
        self.assertEqual(response.status, 200, await response.text())
        body = await response.text()
        self.assertIn("11 ranked members", body)
        self.assertIn("Page 2 of 2", body)
        self.assertIn("Member 100", body)
        self.assertNotIn("Member 500", body)

    async def test_permissions_origin_invalid_settings_and_members(self):
        self.assertEqual(
            (await self.post(await self.fields(), origin="https://other.example")).status, 403
        )
        for changes in (
            dict(message_min="1001"),
            dict(message_max="1"),
            dict(message_cooldown="4"),
            dict(voice_interval="29"),
        ):
            self.assertEqual((await self.post(await self.fields(**changes))).status, 400)
        for key, value in (("excluded_channels", "999"), ("excluded_roles", "999")):
            fields = await self.fields()
            fields.add(key, value)
            self.assertEqual((await self.post(fields)).status, 400)
        response = await self.post(
            dict(action="review-adjustment", member="71", adjustment="add", amount="1")
        )
        self.assertEqual(response.status, 400)
        self.channels[0].permissions_for.return_value = discord.Permissions.none()
        response = await self.post(
            await self.fields("messages", announcements="on", announcement_channel="20")
        )
        self.assertEqual(response.status, 400)
        self.center.administrator.side_effect = web.HTTPForbidden
        for method, path in (
            (self.client.get, BASE),
            (self.client.post, BASE),
            (self.client.post, BASE + "/preview"),
        ):
            self.assertEqual((await method(path)).status, 403)

    async def test_legacy_cards_remain_identical_without_palette_configuration(self):
        _, config = await self.store.config(1)
        without = {key: value for key, value in config.items() if key != "card_styling"}
        self.assertEqual(
            level_card("Example", 1, "EXAMPLE", settings=without),
            level_card("Example", 1, "EXAMPLE", settings=config),
        )
