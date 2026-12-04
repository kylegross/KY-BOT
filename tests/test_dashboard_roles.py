import json
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from test_roles import environment

from ky_bot.dashboard import STATIC
from ky_bot.dashboard.command_center import DashboardCommandCenter
from ky_bot.dashboard.roles import MENUS, DashboardRoles
from ky_bot.roles.service import Service
from ky_bot.roles.store import Store, defaults

ORIGIN = "https://ky.example"
BASE = "/dashboard/manage/1/roles/"


class DashboardRoleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = await Store.open(":memory:")
        self.guild, self.members, self.roles = environment()
        self.guild.roles = self.roles
        self.guild.members = list(self.members.values())
        self.guild.get_member = self.members.get
        self.guild.get_channel = lambda key: SimpleNamespace(id=100) if key == 100 else None
        self.guild.text_channels = []
        for member in self.members.values():
            member.display_name = "Member " + str(member.id)
        self.actor = self.members[50]
        self.bot = SimpleNamespace(get_guild=lambda _: self.guild)
        self.cog = SimpleNamespace(
            store=self.store, service=Service(self.bot, self.store), publish=AsyncMock()
        )
        self.bot.get_cog = lambda _: self.cog
        dashboard = SimpleNamespace(
            settings=SimpleNamespace(origin=ORIGIN), install_button=Mock(return_value="")
        )
        self.center = DashboardCommandCenter(dashboard, self.bot)
        self.center.selector = Mock(return_value="")
        self.center.administrator = AsyncMock(return_value=(self.guild, self.actor))
        self.controller = DashboardRoles(self.center)
        app = web.Application()
        self.controller.register(app.router)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        await self.store.db.close()

    async def post(self, menu, data, *, origin=ORIGIN):
        return await self.client.post(
            BASE + menu, data=data, headers={"Origin": origin}, allow_redirects=False
        )

    async def reviewed(self, menu="assign"):
        response = await self.post(menu, dict(action="roles", roles="10", reason="Example"))
        self.assertEqual(response.status, 303)
        token = parse_qs(urlsplit(response.headers["Location"]).query)["draft"][0]
        response = await self.post(
            menu, dict(action="members", draft=token, scope="selected", kind="humans", members="60")
        )
        self.assertEqual(response.status, 303)
        return token

    async def new_entry(self, menu):
        response = await self.client.get(BASE + menu + "?new=1")
        self.assertEqual(response.status, 200)
        return re.search(r'name="entry" value="([a-f0-9]{32})"', await response.text())[1]

    async def test_all_submenus_reuse_standard_dashboard_header_and_introduction(self):
        for menu, (_, intro) in MENUS.items():
            response = await self.client.get(BASE + menu)
            text = await response.text()
            self.assertEqual(response.status, 200, menu)
            self.assertIn('<header class="settings-heading">', text)
            self.assertIn(f"art/settings-roles-{menu}.png", text)
            self.assertIn('class="submenu-introduction"', text)
            self.assertLess(text.index("</header>"), text.index('class="submenu-introduction"'))
            self.assertIn("intro-" + intro.replace("_", "-") + ".png", text)
            self.assertIn('class="role-rail"', text)
            self.assertNotIn("roles_header.png", text)
            self.assertTrue((STATIC / "art" / f"settings-roles-{menu}.png").is_file())
        self.assertEqual(await self.store.config(1), (None, defaults()))
        self.assertIsNone(await self.store.execute("SELECT id FROM role_jobs LIMIT 1"))

    async def test_guided_operation_only_queues_after_confirmation_and_is_single_use(self):
        token = await self.reviewed()
        self.members[60].add_roles.assert_not_awaited()
        self.assertIsNone(await self.store.execute("SELECT id FROM role_jobs LIMIT 1"))
        review_page = await self.client.get(BASE + "assign?draft=" + token + "&step=3")
        self.assertIn("Matching members", await review_page.text())
        response = await self.post(
            "assign", dict(action="confirm", draft=token, roles="20", members="99")
        )
        self.assertEqual(response.status, 303)
        job = parse_qs(urlsplit(response.headers["Location"]).query)["job"][0]
        actor, state, data = await self.store.job(1, job)
        self.assertEqual(
            (actor, state, data["roles"], data["targets"]), (50, "running", [10], [60])
        )
        response = await self.post("assign", dict(action="confirm", draft=token))
        self.assertEqual(response.status, 400)
        self.assertEqual(len(await self.store.execute("SELECT id FROM role_jobs", many=True)), 1)

    async def test_drafts_are_scoped_to_admin_server_action_and_expire(self):
        token = await self.reviewed()
        response = await self.post("remove", dict(action="confirm", draft=token))
        self.assertEqual(response.status, 403)
        self.center.administrator.return_value = (self.guild, SimpleNamespace(id=51))
        response = await self.post("assign", dict(action="confirm", draft=token))
        self.assertEqual(response.status, 403)
        self.center.administrator.return_value = (SimpleNamespace(id=2), self.actor)
        response = await self.post("assign", dict(action="confirm", draft=token))
        self.assertEqual(response.status, 403)
        self.center.administrator.return_value = (self.guild, self.actor)
        self.controller.drafts[token]["expires"] = 0
        response = await self.post("assign", dict(action="confirm", draft=token))
        self.assertEqual(response.status, 400)
        self.assertIsNone(await self.store.execute("SELECT id FROM role_jobs LIMIT 1"))

    async def test_live_permissions_are_rechecked_before_confirmation(self):
        token = await self.reviewed()
        self.roles[2].permissions.administrator = False
        response = await self.post("assign", dict(action="confirm", draft=token))
        self.assertEqual(response.status, 400)
        self.assertIsNone(await self.store.execute("SELECT id FROM role_jobs LIMIT 1"))

    async def test_origin_and_authentication_are_required(self):
        response = await self.post(
            "assign", dict(action="roles", roles="10"), origin="https://evil.example"
        )
        self.assertEqual(response.status, 403)
        self.center.administrator.side_effect = web.HTTPForbidden
        response = await self.client.get(BASE + "history")
        self.assertEqual(response.status, 403)
        response = await self.post("autoroles", dict(action="save"))
        self.assertEqual(response.status, 403)

    async def test_invalid_filters_and_skipping_review_cannot_change_roles(self):
        response = await self.post("assign", dict(action="confirm"))
        self.assertEqual(response.status, 400)
        response = await self.post("assign", dict(action="roles", roles="10"))
        token = parse_qs(urlsplit(response.headers["Location"]).query)["draft"][0]
        response = await self.post(
            "assign",
            dict(
                action="members",
                draft=token,
                scope="everyone",
                kind="humans",
                exclude_roles="123456",
            ),
        )
        self.assertEqual(response.status, 400)
        self.assertIsNone(await self.store.execute("SELECT id FROM role_jobs LIMIT 1"))

    async def test_autorole_save_revision_pause_and_delete_share_command_center_storage(self):
        token = await self.new_entry("autoroles")
        payload = dict(
            action="save",
            entry=token,
            revision="",
            roles="10",
            kind="humans",
            delay="5",
            screening="1",
            enabled="1",
        )
        response = await self.post("autoroles", payload)
        self.assertEqual(response.status, 303)
        revision, config = await self.store.config(1)
        self.assertEqual(config["autoroles"][0]["delay"], 300)
        response = await self.post("autoroles", payload)
        self.assertEqual(response.status, 400)
        await self.store.schedule(1, 60, token, 0, 0)
        response = await self.post(
            "autoroles", dict(action="pause", entry=token, revision=revision)
        )
        self.assertEqual(response.status, 303)
        self.assertEqual(await self.store.pending(), [])
        revision, _ = await self.store.config(1)
        response = await self.post(
            "autoroles", dict(action="delete", entry=token, revision=revision)
        )
        self.assertEqual(response.status, 400)
        response = await self.post(
            "autoroles", dict(action="delete", entry=token, revision=revision, confirm="1")
        )
        self.assertEqual(response.status, 303)
        self.assertEqual((await self.store.config(1))[1]["autoroles"], [])

    async def test_self_assign_drafts_are_saved_and_publish_uses_existing_role_cog(self):
        token = await self.new_entry("self-assign")
        response = await self.post(
            "self-assign",
            dict(
                action="save",
                entry=token,
                revision="",
                roles="10",
                title="<Example & menu>",
                channel="100",
                enabled="1",
            ),
        )
        self.assertEqual(response.status, 303)
        self.cog.publish.assert_not_awaited()
        revision, config = await self.store.config(1)
        self.assertEqual(config["panels"][0]["title"], "<Example & menu>")
        response = await self.client.get(BASE + "self-assign")
        self.assertIn("&lt;Example &amp; menu&gt;", await response.text())
        response = await self.post(
            "self-assign",
            dict(
                action="publish",
                entry=token,
                revision=revision,
                roles="10",
                title="Role menu",
                channel="100",
                enabled="1",
            ),
        )
        self.assertEqual(response.status, 303)
        self.cog.publish.assert_awaited_once()
        context, draft = self.cog.publish.call_args.args
        self.assertEqual((context.guild.id, context.owner, draft["channel"]), (1, 50, 100))

    async def test_advanced_editor_uses_shared_options_and_preview_above_settings(self):
        response = await self.client.get(BASE + "self-assign?new=1")
        text = await response.text()
        self.assertEqual(response.status, 200)
        self.assertIn("Centered Lettering with Side Rules", text)
        self.assertIn("Strikethrough", text)
        self.assertIn('data-styling-swatch="accent"', text)
        self.assertEqual(text.count("data-styling-editor"), 1)
        self.assertNotIn('name="menu.appearance.header_text_color"', text)
        self.assertLess(text.index("role-preview-explanation"), text.index("data-role-preview>"))
        self.assertIn('name="role-settings"', text)
        self.assertIn("data-role-add-category", text)

    async def test_advanced_preview_renders_real_art_without_saving(self):
        from test_role_menus import menu

        value = menu()
        value["categories"] = value["categories"][:1]
        value["categories"][0]["choices"] = value["categories"][0]["choices"][:1]
        response = await self.post("self-assign/preview", dict(role_menu=json.dumps(value)))
        data = await response.json()
        self.assertEqual(response.status, 200, data)
        self.assertIn("data:image/png;base64,", data["html"])
        self.assertEqual(await self.store.config(1), (None, defaults()))
        response = await self.post(
            "self-assign/preview", dict(role_menu=json.dumps(value)), origin="https://evil.example"
        )
        self.assertEqual(response.status, 403)

    async def test_advanced_draft_and_publish_preserve_categories(self):
        from test_role_menus import menu

        value = menu()
        value["categories"] = value["categories"][:1]
        value["categories"][0]["choices"] = value["categories"][0]["choices"][:1]
        response = await self.post(
            "self-assign", dict(action="save", entry=value["id"], role_menu=json.dumps(value))
        )
        self.assertEqual(response.status, 303)
        revision, config = await self.store.config(1)
        self.assertEqual(config["panels"][0]["categories"][0]["name"], "Any custom category")
        self.cog.publish.assert_not_awaited()
        response = await self.post(
            "self-assign",
            dict(
                action="publish", entry=value["id"], revision=revision, role_menu=json.dumps(value)
            ),
        )
        self.assertEqual(response.status, 303)
        self.assertEqual(
            self.cog.publish.call_args.args[1]["categories"][0]["choices"][0]["role"], 10
        )

    async def test_role_image_upload_is_validated_and_admin_only(self):
        import io

        import aiohttp
        from PIL import Image

        image = io.BytesIO()
        Image.new("RGB", (80, 30), "silver").save(image, "PNG")
        payload = aiohttp.FormData()
        payload.add_field(
            "image", image.getvalue(), filename="header.png", content_type="image/png"
        )
        response = await self.client.post(
            BASE + "self-assign/image", data=payload, headers={"Origin": ORIGIN}
        )
        self.assertEqual(response.status, 200)
        self.assertTrue((await response.json())["image"])
        self.center.administrator.side_effect = web.HTTPForbidden()
        response = await self.post("self-assign/preview", dict(role_menu="{}"))
        self.assertEqual(response.status, 403)

    async def test_self_assign_rejects_foreign_channels_and_privileged_roles(self):
        token = await self.new_entry("self-assign")
        response = await self.post(
            "self-assign",
            dict(
                action="publish",
                entry=token,
                roles="10",
                title="Role menu",
                channel="999",
                enabled="1",
            ),
        )
        self.assertEqual(response.status, 400)
        self.roles[1].permissions.manage_roles = True
        response = await self.post(
            "self-assign",
            dict(
                action="publish",
                entry=token,
                roles="10",
                title="Role menu",
                channel="100",
                enabled="1",
            ),
        )
        self.assertEqual(response.status, 400)
        self.cog.publish.assert_not_awaited()

    async def test_history_stop_is_guild_scoped_and_retry_requires_review(self):
        token = await self.reviewed()
        response = await self.post("assign", dict(action="confirm", draft=token))
        job = parse_qs(urlsplit(response.headers["Location"]).query)["job"][0]
        response = await self.client.get(BASE + "history?job=" + job)
        self.assertIn("Stop remaining work", await response.text())
        self.center.administrator.return_value = (SimpleNamespace(id=2), self.actor)
        response = await self.post("history", dict(action="stop", job=job))
        self.assertEqual(response.status, 400)
        self.assertEqual((await self.store.job(1, job))[1], "running")
        self.center.administrator.return_value = (self.guild, self.actor)
        claimed = await self.store.claim()
        data = claimed[3] | dict(cursor=1, failed=1, failures=[60])
        await self.store.progress(job, claimed[-1], data, done=True)
        response = await self.post("history", dict(action="retry", job=job))
        self.assertEqual(response.status, 303)
        self.assertIn("step=3", response.headers["Location"])
        self.assertEqual(len(await self.store.execute("SELECT id FROM role_jobs", many=True)), 1)
