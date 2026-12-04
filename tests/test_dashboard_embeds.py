import json
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from ky_bot.custom_embeds.command import CustomEmbeds
from ky_bot.custom_embeds.model import render
from ky_bot.custom_embeds.store import Store
from ky_bot.dashboard.command_center import DashboardCommandCenter
from ky_bot.dashboard.custom_embeds import DashboardEmbeds, new_data
from ky_bot.dashboard.styling import initial
from ky_bot.design.embed_styling import appearance, resolve, validate

ORIGIN = "https://ky.example"
BASE = "/dashboard/manage/1/custom-embeds"


class DashboardEmbedTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = await Store.open(":memory:")
        self.actor = SimpleNamespace(id=50, guild_permissions=SimpleNamespace(administrator=True))
        self.guild = SimpleNamespace(
            id=1,
            name="Example",
            icon=None,
            text_channels=[],
            categories=[],
            fetch_member=AsyncMock(return_value=self.actor),
        )
        self.channel = SimpleNamespace(
            id=100, name="embeds", category_id=0, fetch_message=AsyncMock()
        )
        self.guild.text_channels = [self.channel]
        self.bot = SimpleNamespace()
        self.cog = CustomEmbeds(self.bot)
        self.cog.store = self.store
        self.cog.channel = AsyncMock(return_value=self.channel)
        self.message = SimpleNamespace(id=200, delete=AsyncMock())
        self.cog.post = AsyncMock(return_value=self.message)
        self.bot.get_cog = lambda name: self.cog if name == "CustomEmbeds" else None
        self.center = DashboardCommandCenter(
            SimpleNamespace(settings=SimpleNamespace(origin=ORIGIN)), self.bot
        )
        self.center.administrator = AsyncMock(return_value=(self.guild, self.actor))
        self.center.selector = Mock(return_value="")
        self.center.server_sidebar = Mock(return_value="")
        self.controller = DashboardEmbeds(self.center)
        app = web.Application()
        self.controller.register(app.router)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        await self.store.close()

    def fields(self, **changes):
        data = new_data()
        return dict(
            name="My embed",
            title="Hello",
            body="Welcome",
            channel="100",
            header_mode="ky",
            footer_mode="ky",
            header_frame="on",
            footer_frame="on",
            footer_content="emblem",
            sections="[]",
            action="save",
            styling=json.dumps(initial(data)),
            **changes,
        )

    async def post(self, data, *, path=BASE, origin=ORIGIN):
        return await self.client.post(
            path, data=data, headers={"Origin": origin}, allow_redirects=False
        )

    async def test_editor_get_and_preview_do_not_create_drafts(self):
        self.assertEqual(new_data()["title_style"], "decorative")
        response = await self.client.get(BASE)
        self.assertEqual(response.status, 200)
        html = await response.text()
        self.assertEqual(html.count("data-styling-editor"), 1)
        self.assertNotIn('name="header_text_color"', html)
        self.assertLess(html.index("data-embed-preview"), html.index('<form method="post"'))
        preview = await self.post(self.fields(), path=BASE + "/preview")
        self.assertEqual(preview.status, 200, await preview.text())
        html = (await preview.json())["html"]
        self.assertIn("data:image/png;base64,", html)
        self.assertIn("Welcome", html)
        self.assertEqual(await self.store.listing(1), [])
        self.cog.post.assert_not_awaited()

    async def test_save_reopen_publish_and_stale_write_protection(self):
        fields = self.fields()
        fields.update(sticky="on", sticky_every="5")
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        ident = re.search("entry=([a-f0-9]{32})", response.headers["Location"])[1]
        row = await self.store.get(1, ident)
        self.assertEqual(row["draft"]["sticky_every"], 5)
        self.assertEqual(row["message"], 0)
        fields.update(entry=ident, revision=row["revision"], action="publish")
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        self.assertEqual((await self.store.get(1, ident))["message"], 200)
        self.cog.post.assert_awaited_once()
        response = await self.post(fields)
        self.assertEqual(response.status, 400)
        self.cog.post.assert_awaited_once()
        page = await self.client.get(BASE + "?view=sticky")
        self.assertIn("My embed", await page.text())

    async def test_origin_and_guild_boundaries_are_enforced(self):
        denied = await self.post(self.fields(), origin="https://other.example")
        self.assertEqual(denied.status, 403)
        other = await self.store.create(2)
        denied = await self.post(self.fields(entry=other, revision="wrong"))
        self.assertEqual(denied.status, 400)
        self.assertEqual(await self.store.listing(1), [])
        self.cog.post.assert_not_awaited()

    async def test_deny_member_even_for_preview(self):
        self.center.administrator.side_effect = web.HTTPForbidden
        self.assertEqual((await self.client.get(BASE)).status, 403)
        self.assertEqual((await self.post(self.fields(), path=BASE + "/preview")).status, 403)

    async def test_inherited_palette_and_override_round_trip(self):
        fields = self.fields()
        style = initial(new_data())
        style["overall"] = dict(
            mode="custom",
            palette={
                "base": "#AA4477",
                "highlight": None,
                "shadow": "#220011",
                "accent": "#CC99DD",
            },
        )
        style["overrides"]["footer"] = dict(mode="gold", palette=None)
        style["colors"] = {"Rose": "#AA4477"}
        style["saved"] = {"Custom": style["overall"]["palette"]}
        fields["styling"] = json.dumps(style)
        response = await self.post(fields)
        self.assertEqual(response.status, 303)
        ident = re.search("entry=([a-f0-9]{32})", response.headers["Location"])[1]
        data = (await self.store.get(1, ident))["draft"]
        projected = appearance(data)
        self.assertEqual(projected["header_palette"]["base"], "#AA4477")
        self.assertEqual(projected["footer_finish"], "gold")
        self.assertEqual(projected["header_text_color"], "#AA4477")
        self.assertEqual(data["styling"]["colors"]["Rose"], "#AA4477")
        style["overrides"]["footer"]["mode"] = "inherit"
        self.assertEqual(resolve(validate(style), "footer")[2], "#AA4477")

    async def test_invalid_palette_does_not_save_or_publish(self):
        fields = self.fields()
        style = initial(new_data())
        style["overall"] = dict(mode="custom", palette={"base": "bad"})
        fields.update(styling=json.dumps(style), action="publish")
        response = await self.post(fields)
        self.assertEqual(response.status, 400)
        self.assertEqual(await self.store.listing(1), [])
        self.cog.post.assert_not_awaited()

    async def test_confirmed_delete_removes_published_copy_and_saved_entry(self):
        fields = self.fields()
        fields["action"] = "publish"
        response = await self.post(fields)
        self.assertEqual(response.status, 303)
        ident = re.search("entry=([a-f0-9]{32})", response.headers["Location"])[1]
        row = await self.store.get(1, ident)
        self.channel.get_partial_message = Mock(return_value=self.message)
        response = await self.post(dict(entry=ident, revision=row["revision"], action="delete"))
        self.assertEqual(response.status, 303)
        self.message.delete.assert_awaited_once()
        self.assertEqual(await self.store.listing(1), [])

    async def test_render_changes_only_the_overridden_element(self):
        import asyncio
        import copy

        data = new_data()
        data.update(
            title="TITLE",
            title_style="decorative",
            body="MESSAGE",
            body_style="decorative",
            styling=initial(data),
        )

        async def images(value):
            view, files = await asyncio.to_thread(render, value)
            try:
                return {file.filename: file.fp.getvalue() for file in files}
            finally:
                view.stop()
                for file in files:
                    file.close()

        original = await images(data)
        changed = copy.deepcopy(data)
        changed["styling"]["overrides"]["footer"] = dict(mode="gold", palette=None)
        changed["styling"]["overrides"]["body"] = dict(mode="solid", palette={"base": "#CC4499"})
        updated = await images(changed)
        self.assertEqual(original["custom_header.png"], updated["custom_header.png"])
        self.assertEqual(original["custom_title.png"], updated["custom_title.png"])
        self.assertNotEqual(original["custom_footer.png"], updated["custom_footer.png"])
        self.assertNotEqual(original["custom_body.png"], updated["custom_body.png"])
