"""Real dashboard forms, native previews, durable drafts and guarded publishing."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from test_dashboard_tickets import Fields

from ky_bot.advice.store import Store as AdviceStore
from ky_bot.askdm.command import AskDM
from ky_bot.askdm.store import Store as AskStore
from ky_bot.confessions.store import Store as ConfessionStore
from ky_bot.dashboard import ROOT, STATIC
from ky_bot.dashboard.command_center import DashboardCommandCenter
from ky_bot.dashboard.community import DashboardCommunity
from ky_bot.dashboard.community_drafts import Drafts
from ky_bot.dashboard.community_editor import FEATURES
from ky_bot.media_removal.store import Store as MediaStore

ORIGIN = "https://dashboard.example"


class CommunityDashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.stores = {
            "confessions": await ConfessionStore.open(":memory:"),
            "advice": await AdviceStore.open(":memory:"),
            "askdm": await AskStore.open(":memory:"),
            "media-removal": await MediaStore.open(":memory:"),
        }
        self.channels = []
        for ident in (20, 21, 22, 23):
            channel = Mock(spec=discord.TextChannel)
            channel.id, channel.name, channel.category_id = ident, f"channel-{ident}", None
            channel.type = discord.ChannelType.text
            channel.permissions_for.return_value = discord.Permissions.all()
            self.channels.append(channel)
        self.roles = [
            SimpleNamespace(
                id=i, name=f"Role {i}", position=i, managed=False, is_default=lambda: False
            )
            for i in (10, 11)
        ]
        self.guild = SimpleNamespace(
            id=1,
            name="Example Server",
            categories=[],
            text_channels=self.channels,
            roles=self.roles,
            emojis=[],
            me=SimpleNamespace(id=100),
            get_channel=lambda ident: next((c for c in self.channels if c.id == ident), None),
            get_role=lambda ident: next((r for r in self.roles if r.id == ident), None),
            fetch_member=AsyncMock(),
        )
        self.actor = SimpleNamespace(id=50, mention="<@50>")
        self.cogs = {}
        for key in FEATURES:
            cog = SimpleNamespace(
                store=self.stores[key],
                publish_panel=AsyncMock(),
                publish=AsyncMock(),
                validate_setup=AsyncMock(),
                channel=AsyncMock(return_value=self.channels[0]),
                check_channel=AsyncMock(),
                open_form=AsyncMock(),
                open_inbox=AsyncMock(),
                apply_access=AsyncMock(),
            )
            self.cogs[key] = cog
        self.bot = SimpleNamespace(
            get_cog=lambda name: next(
                (self.cogs[k] for k, (_, n, _) in FEATURES.items() if n == name), None
            ),
            server_settings=None,
        )
        self.center = DashboardCommandCenter(
            SimpleNamespace(
                settings=SimpleNamespace(origin=ORIGIN), install_button=Mock(return_value="")
            ),
            self.bot,
        )
        self.center.selector = Mock(return_value="")
        self.center.administrator = AsyncMock(return_value=(self.guild, self.actor))
        self.controller = DashboardCommunity(self.center)
        app = web.Application()
        self.controller.register(app.router)
        app.router.add_static(ROOT, STATIC)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        for store in self.stores.values():
            await store.close()

    def path(self, feature):
        return "/dashboard/manage/1/community-" + feature

    async def form(self, feature, entry=0):
        response = await self.client.get(self.path(feature) + f"?entry={entry}")
        self.assertEqual(response.status, 200, await response.text())
        return Fields(await response.text()).data

    async def post(self, feature, fields, *, preview=False, origin=ORIGIN):
        return await self.client.post(
            self.path(feature) + ("/preview" if preview else ""),
            data=fields,
            headers={"Origin": origin},
            allow_redirects=False,
        )

    async def live(self, feature, entry=20):
        store = self.stores[feature]
        return (
            await store.config(1, entry)
            if feature in {"confessions", "advice"}
            else await store.config(1)
        )

    async def test_all_four_forms_and_native_preview_surfaces(self):
        surfaces = {
            "confessions": ["entry", "post", "reply"],
            "advice": ["access", "entry", "post", "response"],
            "askdm": ["entry", "form", "inbox"],
            "media-removal": ["entry", "confirm", "result"],
        }
        for feature, choices in surfaces.items():
            with self.subTest(feature=feature):
                before = await self.live(feature)
                fields = await self.form(feature)
                fields["channel"] = "20"
                for surface in choices:
                    fields["surface"] = surface
                    response = await self.post(feature, fields, preview=True)
                    result = await response.json()
                    self.assertEqual(response.status, 200, result)
                    self.assertEqual(result["html"].count('class="role-message-preview"'), 1)
                    self.assertIn("data:image/png;base64", result["html"])
                    if feature == "askdm" and surface == "entry":
                        self.assertGreaterEqual(result["html"].count("data:image/png;base64"), 5)
                self.assertEqual(await self.live(feature), before)
                self.assertIsNone(
                    await Drafts(self.stores[feature], feature).get(
                        1, 20 if feature in {"confessions", "advice"} else 0
                    )
                )

    async def test_drafts_are_isolated_and_cannot_overwrite_another_tab(self):
        for feature in FEATURES:
            with self.subTest(feature=feature):
                before = await self.live(feature)
                fields = await self.form(feature)
                fields.update(channel="20", action="save")
                response = await self.post(feature, fields)
                self.assertEqual(response.status, 303, await response.text())
                entry = 20 if feature in {"confessions", "advice"} else 0
                draft = await Drafts(self.stores[feature], feature).get(1, entry)
                self.assertIsNotNone(draft)
                self.assertEqual(await self.live(feature), before)
                self.assertIsNone(await Drafts(self.stores[feature], feature).get(2, entry))
                response = await self.post(feature, fields)
                self.assertEqual(response.status, 400)
                self.cogs[feature].publish_panel.assert_not_awaited()
                self.cogs[feature].publish.assert_not_awaited()

    async def test_publish_uses_native_services_and_preserves_permissions(self):
        for feature in FEATURES:
            fields = await self.form(feature)
            fields.update(channel="20", action="publish", enabled="on")
            if feature == "askdm":
                fields["log_channel"] = "23"
            if feature == "advice":
                fields.update(
                    access_channel="21", access_role="10", advice_role="11", publish_target="access"
                )
            response = await self.post(feature, fields)
            self.assertEqual(response.status, 303, await response.text())
            if feature in {"confessions", "advice"}:
                self.cogs[feature].publish_panel.assert_awaited_once()
            else:
                self.cogs[feature].publish.assert_awaited_once()
            entry = 20 if feature in {"confessions", "advice"} else 0
            self.assertIsNone(await Drafts(self.stores[feature], feature).get(1, entry))
        self.assertFalse(self.cogs["advice"].publish_panel.call_args.kwargs["configure_access"])
        self.cogs["advice"].apply_access.assert_not_awaited()
        for channel in self.channels:
            channel.edit.assert_not_called()
            channel.set_permissions.assert_not_called()

    async def test_every_route_requires_origin_and_admin_and_rejects_foreign_ids(self):
        for feature in FEATURES:
            fields = await self.form(feature)
            fields.update(channel="999", action="save")
            self.assertEqual((await self.post(feature, fields)).status, 400)
            for preview in (False, True):
                self.assertEqual(
                    (
                        await self.post(
                            feature, fields, preview=preview, origin="https://other.example"
                        )
                    ).status,
                    403,
                )
        self.center.administrator.side_effect = web.HTTPForbidden
        for feature in FEATURES:
            self.assertEqual((await self.client.get(self.path(feature))).status, 403)

    async def test_request_customization_retains_native_actions_and_authorization(self):
        from ky_bot.askdm.design import customize, defaults
        from ky_bot.askdm.views import PublicPanel

        cog = self.cogs["askdm"]
        design = defaults()
        design.update(request_label="Send a request", description="My introduction")
        panel = PublicPanel(cog)
        files = customize(panel, design)
        try:
            controls = [
                item for item in panel.walk_children() if isinstance(item, discord.ui.Button)
            ]
            self.assertEqual(
                {item.custom_id for item in controls}, {"ky:ask:entry", "ky:ask:inbox"}
            )
            self.assertEqual(controls[0].label, "Send a request")
            self.assertEqual(controls[0].callback, cog.open_form)
            self.assertLessEqual(panel.total_children_count, 40)
            self.assertIn("community_introduction.png", str(panel.to_components()))
        finally:
            panel.stop()
            for file in files:
                file.close()

    async def test_publish_failure_keeps_a_retryable_draft_and_explains_applied_settings(self):
        fields = await self.form("confessions")
        fields.update(channel="20", enabled="on", action="publish")
        self.cogs["confessions"].publish_panel.side_effect = ValueError("Missing Attach Files")
        response = await self.client.post(
            self.path("confessions"),
            data=fields,
            headers={"Origin": ORIGIN, "Accept": "application/json"},
        )
        result = await response.json()
        self.assertEqual(response.status, 400, result)
        self.assertIn("Settings were applied", result["error"])
        self.assertIn("Missing Attach Files", result["error"])
        fields.update(
            entry=str(result["entry"]),
            revision=result["revision"],
            draft_revision=result["draft_revision"],
        )
        self.cogs["confessions"].publish_panel.side_effect = None
        response = await self.post("confessions", fields)
        self.assertEqual(response.status, 303, await response.text())
        self.assertIsNone(await Drafts(self.stores["confessions"], "confessions").get(1, 20))

    async def test_disabled_feature_applies_without_posting_an_unusable_panel(self):
        fields = await self.form("confessions")
        fields.update(channel="20", action="publish")
        response = await self.post("confessions", fields)
        self.assertEqual(response.status, 303, await response.text())
        self.assertIn("Feature+disabled", response.headers["Location"])
        self.cogs["confessions"].publish_panel.assert_not_awaited()
        self.assertFalse((await self.live("confessions"))[1]["enabled"])

    async def test_publish_conflict_requires_reload_instead_of_adopting_new_live_settings(self):
        fields = await self.form("confessions")
        fields.update(channel="20", enabled="on", action="publish")

        async def changed(*args, **kwargs):
            revision, _ = await self.live("confessions")
            await self.stores["confessions"].configure(1, 20, revision, max_length=444)
            raise ValueError("Settings changed during publication")

        self.cogs["confessions"].publish_panel.side_effect = changed
        response = await self.client.post(
            self.path("confessions"),
            data=fields,
            headers={"Origin": ORIGIN, "Accept": "application/json"},
        )
        result = await response.json()
        self.assertEqual(response.status, 400, result)
        self.assertIn("reload before retrying", result["error"])
        self.assertIsNone(result["revision"])
        revision, live = await self.live("confessions")
        self.assertEqual(live["max_length"], 444)
        draft = await Drafts(self.stores["confessions"], "confessions").get(1, 20)
        self.assertNotEqual(draft["base_revision"], revision)

    async def test_saved_channel_drafts_are_discoverable_without_live_configuration(self):
        fields = await self.form("advice")
        fields.update(channel="20", action="save")
        self.assertEqual((await self.post("advice", fields)).status, 303)
        page = await self.client.get(self.path("advice"))
        self.assertIn('value="20"', await page.text())
        self.assertEqual(await self.stores["advice"].channels(1), [])

    async def test_draft_survives_reopening_the_database(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "community.db")
            store = await AskStore.open(path)
            revision, live = await store.config(1)
            drafts = Drafts(store, "askdm")
            await drafts.save(1, 0, None, revision, live | {"channel": 20})
            await store.close()
            store = await AskStore.open(path)
            try:
                self.assertEqual((await Drafts(store, "askdm").get(1, 0))["data"]["channel"], 20)
                self.assertEqual((await store.config(1))[1]["channel"], 0)
            finally:
                await store.close()

    async def test_advice_access_changes_require_explicit_confirmation(self):
        revision, _ = await self.stores["advice"].configure(
            1,
            20,
            None,
            access_role=10,
            advice_role=11,
        )
        fields = {
            "entry": "20",
            "revision": revision,
            "action": "apply-access",
            "access_role": "10",
        }
        self.assertEqual((await self.post("advice", fields)).status, 400)
        self.cogs["advice"].apply_access.assert_not_awaited()
        fields["confirm"] = "yes"
        self.assertEqual((await self.post("advice", fields)).status, 303)
        self.cogs["advice"].apply_access.assert_awaited_once()

    async def test_private_approval_queue_escapes_text_and_rejects_foreign_posts(self):
        store = self.stores["confessions"]
        revision, _ = await store.configure(
            1,
            20,
            None,
            enabled=True,
            approval=True,
            queue_channel=23,
            cooldown=0,
        )
        post = await store.submit(1, 20, 50, [], "<script>private</script>", 100, revision)
        self.cogs["confessions"].moderate = AsyncMock()
        response = await self.client.get(self.path("confessions") + "?entry=20&view=queue")
        markup = await response.text()
        self.assertIn("&lt;script&gt;private&lt;/script&gt;", markup)
        self.assertNotIn("<script>private</script>", markup)
        response = await self.post(
            "confessions",
            {
                "entry": "21",
                "revision": "",
                "post": post["id"],
                "action": "approve",
            },
        )
        self.assertEqual(response.status, 400)
        self.cogs["confessions"].moderate.assert_not_awaited()
        response = await self.post(
            "confessions",
            {
                "entry": "20",
                "revision": revision,
                "post": post["id"],
                "action": "approve",
            },
        )
        self.assertEqual(response.status, 303)
        self.cogs["confessions"].moderate.assert_awaited_once()

    async def test_dashboard_design_is_used_by_native_request_panels(self):
        from ky_bot.askdm.design import customize, defaults
        from ky_bot.askdm.views import Form, PublicPanel

        design = defaults()
        design["request_label"] = "My custom request"
        await self.stores["askdm"].configure(1, None, design=design)
        cog = AskDM(self.bot)
        cog.store = self.stores["askdm"]
        panel = PublicPanel(cog)
        files = await cog.appearance(1, panel)
        try:
            self.assertIn("My custom request", str(panel.to_components()))
            self.assertIn("ky:ask:entry", str(panel.to_components()))
        finally:
            panel.stop()
            for file in files:
                file.close()
        form = Form(cog, self.actor.id, self.guild.id)
        files = customize(form, design)
        try:
            self.assertEqual(form.owner, self.actor.id)
            self.assertEqual(form.guild, self.guild.id)
        finally:
            form.stop()
            for file in files:
                file.close()
