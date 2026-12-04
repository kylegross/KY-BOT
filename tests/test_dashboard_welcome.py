import asyncio
import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from ky_bot.dashboard import ROOT, STATIC
from ky_bot.dashboard.command_center import DashboardCommandCenter
from ky_bot.dashboard.welcome import DashboardWelcome, editable
from ky_bot.verification.model import defaults
from ky_bot.verification.store import Store

BASE = "/dashboard/manage/1/welcome-setup"
ORIGIN = "https://dashboard.example"


class WelcomeDashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = await Store.open(":memory:")
        channels = []
        for number in (20, 21, 22, 23):
            channel = Mock(spec=discord.TextChannel)
            channel.id, channel.name, channel.category_id = number, f"channel-{number}", None
            channels.append(channel)
        roles = []
        for number in (10, 11, 12):
            role = SimpleNamespace(
                id=number,
                name=f"Role {number}",
                position=number,
                managed=False,
                is_default=lambda: False,
            )
            roles.append(role)
        self.guild = SimpleNamespace(
            id=1,
            name="Test Server",
            text_channels=channels,
            categories=[],
            roles=roles,
            emojis=[],
            get_channel=lambda key: next((c for c in channels if c.id == key), None),
            get_role=lambda key: next((r for r in roles if r.id == key), None),
        )
        self.actor = SimpleNamespace(id=50)
        self.config = defaults() | dict(
            channel=20,
            initial_channel=21,
            role_channel=22,
            entry_role=10,
            verified_role=11,
            staff_roles=[12],
        )
        self.source = await self.store.save(1, None, self.config)
        self.cog = SimpleNamespace(
            store=self.store,
            tickets=SimpleNamespace(
                config_lock=asyncio.Lock(), store=SimpleNamespace(listed=AsyncMock(return_value=[]))
            ),
            publish=AsyncMock(),
        )
        self.bot = SimpleNamespace(
            get_cog=lambda name: self.cog if name == "Verification" else None
        )
        dashboard = SimpleNamespace(
            settings=SimpleNamespace(origin=ORIGIN), install_button=Mock(return_value="")
        )
        self.center = DashboardCommandCenter(dashboard, self.bot)
        self.center.selector = Mock(return_value="")
        self.center.administrator = AsyncMock(return_value=(self.guild, self.actor))
        self.controller = DashboardWelcome(self.center)
        app = web.Application()
        self.controller.register(app.router)
        app.router.add_static(ROOT, STATIC)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        await self.store.close()

    async def post(
        self,
        *,
        data=None,
        revision="",
        source=None,
        action="save",
        suffix="",
        origin=ORIGIN,
        panel="journey",
    ):
        return await self.client.post(
            BASE + suffix,
            headers={"Origin": origin},
            data=dict(
                welcome_config=json.dumps(data if data is not None else editable(self.config)),
                revision=revision,
                source_revision=self.source if source is None else source,
                action=action,
                panel=panel,
            ),
        )

    async def test_page_matches_dashboard_and_has_five_guided_steps(self):
        response = await self.client.get(BASE)
        text = await response.text()
        self.assertEqual(response.status, 200)
        for token in (
            'class="settings-heading"',
            'class="submenu-introduction"',
            "welcome-setup.js",
            'data-step="4"',
            "data-publish hidden",
            "data-question",
            'data-panel-template="approved"',
        ):
            self.assertIn(token, text)
        self.assertNotIn("Ready to publish", text)
        self.assertNotIn("Review &amp; Enable", text)
        self.assertNotIn("Back to Welcome Experience", text)
        self.assertNotIn('data-panel-template="log"', text)
        self.assertEqual(await self.store.config(1), (self.source, self.config))

    async def test_save_draft_is_durable_and_does_not_change_live_settings(self):
        data = editable(self.config)
        data.update(questions=["Why join?"], rules_list=["One", "Two"], rules_list_style="numbered")
        response = await self.post(data=data)
        result = await response.json()
        self.assertEqual(response.status, 200, result)
        revision, source, draft = await self.store.dashboard_draft(1)
        self.assertEqual((revision, source), (result["revision"], self.source))
        self.assertEqual(draft["questions"], ["Why join?"])
        self.assertEqual(await self.store.config(1), (self.source, self.config))
        self.cog.publish.assert_not_awaited()
        response = await self.client.get(BASE)
        self.assertIn("Why join?", await response.text())

    async def test_rules_can_be_off_with_staff_off_and_onboarding_can_be_paused(self):
        self.config = self.config | {"enabled": True}
        self.source = await self.store.save(1, self.source, self.config)
        data = editable(self.config)
        data.update(require_rules=False, require_staff=False)
        response = await self.post(data=data, suffix="/preview", panel="journey")
        result = await response.json()
        self.assertEqual(response.status, 200, result)
        self.assertIn("Enter the server", result["html"])
        self.assertNotIn("Staff approval", result["html"])
        self.assertNotIn("Read the rules", result["html"])
        response = await self.post(data=data)
        self.assertEqual(response.status, 200, await response.json())
        revision, _, draft = await self.store.dashboard_draft(1)
        self.assertFalse(draft["require_rules"])
        self.assertFalse(draft["require_staff"])
        response = await self.post(data=data, revision=revision, action="disable")
        self.assertEqual(response.status, 200, await response.json())
        _, live = await self.store.config(1)
        self.assertFalse(live["enabled"])
        self.assertEqual(live["entry_role"], self.config["entry_role"])
        self.assertEqual(live["channel"], self.config["channel"])
        self.cog.publish.assert_not_awaited()

    async def test_origin_and_administrator_checks_guard_every_route(self):
        for suffix in ("", "/preview", "/image"):
            response = await self.post(suffix=suffix, origin="https://elsewhere.example")
            self.assertEqual(response.status, 403)
        self.center.administrator.side_effect = web.HTTPForbidden
        for suffix in ("", "/preview", "/image"):
            response = await self.post(suffix=suffix)
            self.assertEqual(response.status, 403)
        self.assertEqual((await self.client.get(BASE)).status, 403)
        self.assertEqual((await self.client.get("/dashboard/manage/1/welcome-active")).status, 403)
        self.cog.publish.assert_not_awaited()

    async def test_preview_uses_real_panels_and_roles_only_after_approval(self):
        page = await self.client.get(BASE)
        markup = await page.text()
        self.assertNotIn('class="role-message-preview" data-welcome-preview', markup)
        for panel in ("journey", "welcome", "onboarding", "approved"):
            response = await self.post(suffix="/preview", panel=panel)
            result = await response.json()
            self.assertEqual(response.status, 200, result)
            self.assertEqual("Choose your roles" in result["html"], panel == "approved")
            self.assertEqual(result["html"].count('class="role-message-preview"'), 1)
        self.assertEqual(await self.store.config(1), (self.source, self.config))
        self.assertIsNone((await self.store.dashboard_draft(1))[0])

    async def test_rules_and_five_intake_questions_render_and_reject_six(self):
        data = editable(self.config)
        data.update(
            rules_list=["First rule", "Second rule"],
            rules_list_style="numbered",
            questions=[f"Question {i}" for i in range(5)],
        )
        response = await self.post(data=data, suffix="/preview", panel="rules")
        self.assertIn("1. First rule", (await response.json())["html"])
        response = await self.post(data=data, suffix="/preview", panel="onboarding")
        result = await response.json()
        self.assertEqual(response.status, 200, result)
        self.assertEqual(result["html"].count("data:image/png;base64"), 8)
        data["questions"].append("One too many")
        response = await self.post(data=data)
        self.assertEqual(response.status, 400)
        self.assertIsNone((await self.store.dashboard_draft(1))[0])

    async def test_permanent_rules_preview_has_no_acceptance_button(self):
        data = editable(self.config)
        data["rules_list"] = ["Be kind", "Respect privacy"]
        response = await self.post(data=data, suffix="/preview", panel="rules")
        result = await response.json()
        self.assertEqual(response.status, 200, result)
        self.assertIn("1. Be kind", result["html"])
        self.assertNotIn("I have read and agree", result["html"])

    async def test_rules_only_draft_and_preview_do_not_require_a_ticket(self):
        data = editable(self.config)
        data.update(require_staff=False, require_rules=True, staff_roles=[])
        response = await self.post(data=data, suffix="/preview", panel="welcome")
        result = await response.json()
        self.assertEqual(response.status, 200, result)
        self.assertIn("Read rules &amp; enter", result["html"])
        response = await self.post(data=data)
        self.assertEqual(response.status, 200, await response.json())
        self.assertFalse((await self.store.dashboard_draft(1))[2]["require_staff"])
        self.assertEqual(await self.store.config(1), (self.source, self.config))

    async def test_foreign_ids_and_editable_log_design_are_rejected(self):
        for change in ({"channel": "999"}, {"staff_roles": ["999"]}, {"panels": {"log": {}}}):
            data = editable(self.config)
            data.update(change)
            self.assertEqual((await self.post(data=data)).status, 400)

    async def test_publication_bindings_cannot_be_forged_and_stale_revision_is_not_adopted(self):
        data = editable(self.config)
        data.update(enabled=True, panel=999, journey_routes={"channel": 999})
        response = await self.post(data=data)
        result = await response.json()
        _, _, draft = await self.store.dashboard_draft(1)
        self.assertFalse(draft["enabled"])
        self.assertEqual(draft["panel"], 0)
        response = await self.post(data=data)
        self.assertEqual(response.status, 400)
        self.assertNotIn("revision", await response.json())
        response = await self.post(data=data, revision=result["revision"])
        self.assertEqual(response.status, 200)

    async def test_publish_calls_existing_service_and_clears_draft_only_on_success(self):
        async def publish(guild, actor, source, config):
            self.assertEqual((guild, actor, source), (self.guild, self.actor, self.source))
            await self.store.save(guild.id, source, config | dict(enabled=True))

        self.cog.publish.side_effect = publish
        response = await self.post(action="publish")
        result = await response.json()
        self.assertEqual(response.status, 200, result)
        self.assertIsNone((await self.store.dashboard_draft(1))[0])
        self.assertTrue((await self.store.config(1))[1]["enabled"])

    async def test_permission_failure_preserves_draft_and_allows_retry(self):
        self.cog.publish.side_effect = ValueError("Apply access first")
        response = await self.post(action="publish")
        result = await response.json()
        self.assertEqual(response.status, 400)
        self.assertEqual(result["revision"], (await self.store.dashboard_draft(1))[0])
        self.assertEqual(await self.store.config(1), (self.source, self.config))

    async def test_publish_respects_explicit_onboarding_off_choice(self):
        async def publish(guild, actor, source, config, *, enable=True):
            await self.store.save(guild.id, source, config | {"enabled": enable})

        self.cog.publish.side_effect = publish
        response = await self.client.post(
            BASE,
            headers={"Origin": ORIGIN},
            data={
                "welcome_config": json.dumps(editable(self.config)),
                "revision": "",
                "source_revision": self.source,
                "action": "publish",
                "onboarding_enabled": "off",
            },
        )
        result = await response.json()
        self.assertEqual(response.status, 200, result)
        self.assertFalse((await self.store.config(1))[1]["enabled"])
        self.assertFalse(self.cog.publish.call_args.kwargs["enable"])
        self.assertIn("Off", result["message"])

    async def test_command_center_changes_block_stale_dashboard_publication(self):
        response = await self.post()
        revision = (await response.json())["revision"]
        await self.store.save(1, self.source, copy.deepcopy(self.config) | dict(reminder_hours=6))
        response = await self.post(revision=revision, action="publish")
        self.assertEqual(response.status, 400)
        self.cog.publish.assert_not_awaited()
