"""Menu Appearance writes the real shared profiles, never live configuration or permissions."""

import base64
import io
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
from aiohttp import ClientTimeout, FormData, web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from ky_bot.admin_functions.settings_repository import open_settings
from ky_bot.admin_functions.settings_service import SettingsService
from ky_bot.dashboard import ROOT, STATIC
from ky_bot.dashboard.command_center import DashboardCommandCenter
from ky_bot.dashboard.menu_appearance import DashboardAppearance, colors
from ky_bot.design.menu_design import default_profile

ORIGIN = "https://dashboard.example"
BASE = ROOT + "manage/1/menu-appearance"


class AppearanceDashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.context = open_settings(Path(":memory:"))
        self.repository = await self.context.__aenter__()
        self.service = SettingsService(self.repository)
        self.actor = SimpleNamespace(id=50, guild_permissions=discord.Permissions.all())
        self.guild = SimpleNamespace(id=1, name="Example", icon=None, get_channel=lambda _: None)
        self.bot = SimpleNamespace(
            server_settings=self.service,
            get_cog=lambda _: None,
            checklists=None,
        )
        self.center = DashboardCommandCenter(
            SimpleNamespace(settings=SimpleNamespace(origin=ORIGIN), install_button=lambda **_: ""),
            self.bot,
        )
        self.center.selector = Mock(return_value="")
        self.center.administrator = AsyncMock(return_value=(self.guild, self.actor))
        self.controller = DashboardAppearance(self.center)
        self.app = web.Application()
        self.controller.register(self.app.router)

        async def lettering(request):
            from ky_bot.dashboard.styling import lettering

            return web.Response(body=lettering(request.query["text"]), content_type="image/png")

        self.app.router.add_get(ROOT + "lettering", lettering)
        self.app.router.add_static(ROOT, STATIC)
        self.client = TestClient(TestServer(self.app), timeout=ClientTimeout(total=8))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        await self.context.__aexit__(None, None, None)

    async def fields(self, **changes):
        _, draft, _, source = await self.controller.load(self.guild, self.actor)
        return (
            dict(
                source=source,
                draft_revision=draft["revision"] if draft else "",
                changed="[]",
                action="draft",
            )
            | changes
        )

    async def post(self, fields, *, preview=False, origin=ORIGIN):
        return await self.client.post(
            BASE + ("/preview" if preview else ""),
            data=fields,
            headers={"Origin": origin},
            allow_redirects=False,
        )

    async def test_get_native_preview_and_save_draft_are_read_only_for_live_menus(self):
        response = await self.client.get(BASE)
        self.assertEqual(response.status, 200, await response.text())
        html = await response.text()
        for text in (
            "Header Artwork",
            "Footer Artwork",
            "Colors &amp; Styling",
            "Frame &amp; Layout",
            "Save Draft",
            "Apply to selected menus",
            "menu-appearance.js",
        ):
            self.assertIn(text, html)
        self.assertEqual(html.count("data-styling-editor"), 1)
        self.assertIn("data:image/png;base64,", html)
        self.assertNotIn("DESIGN PREVIEW", html)
        self.assertNotIn("Back to editing", html)
        self.assertEqual(await self.repository.get_designs(1), (None, {}))
        fields = await self.fields(changed='["title"]', title="MY SETTINGS")
        response = await self.post(fields, preview=True)
        self.assertEqual(response.status, 200, await response.text())
        self.assertIsNone(await self.controller.drafts.get(1, 50, "menu-appearance", 0))
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        self.assertEqual(await self.repository.get_designs(1), (None, {}))
        data = (await self.controller.drafts.get(1, 50, "menu-appearance", 0))["data"]
        self.assertEqual(data["drafts"]["settings:general"]["title"], "MY SETTINGS")
        self.assertIn("MY SETTINGS", await (await self.client.get(BASE)).text())

    async def test_apply_is_shared_atomic_and_preserves_unselected_profiles(self):
        original = {"settings:welcome": default_profile("settings:welcome") | dict(title="KEEP")}
        await self.repository.apply_designs(1, original, None)
        response = await self.post(
            await self.fields(action="apply", changed='["title","framed"]', title="CUSTOM SETTINGS")
        )
        self.assertEqual(response.status, 303, await response.text())
        _, profiles = await self.repository.get_designs(1)
        self.assertEqual(profiles["settings:general"]["title"], "CUSTOM SETTINGS")
        self.assertFalse(profiles["settings:general"]["framed"])
        self.assertEqual(profiles["settings:welcome"], original["settings:welcome"])

    async def test_only_changed_fields_apply_across_multiple_selected_menus(self):
        general = default_profile("settings:general") | dict(title="GENERAL", height=300)
        welcome = default_profile("settings:welcome") | dict(title="WELCOME", height=500)
        await self.repository.apply_designs(
            1, {"settings:general": general, "settings:welcome": welcome}, None
        )
        response = await self.post(await self.fields(action="select", target="settings:welcome"))
        self.assertEqual(response.status, 303, await response.text())
        response = await self.post(
            await self.fields(
                action="apply",
                changed='["footer_text"]',
                footer_text="SAME FOOTER",
                title="IGNORE",
                height="280",
            )
        )
        self.assertEqual(response.status, 303, await response.text())
        _, profiles = await self.repository.get_designs(1)
        for key, title, height in (("general", "GENERAL", 300), ("welcome", "WELCOME", 500)):
            profile = profiles["settings:" + key]
            self.assertEqual((profile["title"], profile["height"]), (title, height))
            self.assertEqual(profile["footer_text"], "SAME FOOTER")

    async def test_stale_live_and_draft_revisions_are_rejected_and_discardable(self):
        fields = await self.fields(changed='["title"]', title="DRAFT")
        self.assertEqual((await self.post(fields)).status, 303)
        self.assertEqual((await self.post(fields)).status, 400)
        fields = await self.fields(action="apply")
        await self.repository.apply_designs(
            1, {"settings:general": default_profile("settings:general")}, None
        )
        response = await self.post(fields)
        self.assertEqual(response.status, 400, await response.text())
        fields["action"] = "discard"
        self.assertEqual((await self.post(fields)).status, 303)
        self.assertIsNone(await self.controller.drafts.get(1, 50, "menu-appearance", 0))

    async def test_origin_administrator_and_owner_boundaries(self):
        fields = await self.fields()
        self.assertEqual((await self.post(fields, origin="https://elsewhere.example")).status, 403)
        await self.post(fields)
        self.actor.id = 51
        _, draft, _, _ = await self.controller.load(self.guild, self.actor)
        self.assertIsNone(draft)
        fields["action"] = "discard"
        self.assertEqual((await self.post(fields)).status, 400)
        self.center.administrator.side_effect = web.HTTPForbidden
        for method, path in (
            (self.client.get, BASE),
            (self.client.post, BASE),
            (self.client.post, BASE + "/preview"),
        ):
            self.assertEqual((await method(path)).status, 403)

    async def test_selection_scope_forgery_and_switch_are_validated(self):
        response = await self.post(await self.fields(action="select", target="checklist:999"))
        self.assertEqual(response.status, 400)
        response = await self.post(await self.fields(action="select", target="checklist"))
        self.assertEqual(response.status, 400)
        response = await self.post(
            await self.fields(action="select", target="checklist", replace="on")
        )
        self.assertEqual(response.status, 303, await response.text())
        data = (await self.controller.drafts.get(1, 50, "menu-appearance", 0))["data"]
        self.assertEqual(data["selected"], ["checklist"])
        self.assertEqual(
            (await self.post(await self.fields(action="switch", target="settings:general"))).status,
            400,
        )
        self.assertEqual(
            (await self.post(await self.fields(action="remove", target="checklist"))).status, 400
        )

    async def test_palette_inheritance_round_trip_and_native_edit_reconciliation(self):
        style = colors(default_profile("settings:general"))
        style["overall"] = dict(mode="custom", palette=dict(base="#52AABB", highlight="#FFFFFF"))
        style["overrides"]["footer"] = dict(mode="gold", palette=None)
        style["saved"] = {"Ocean": dict(base="#52AABB")}
        response = await self.post(
            await self.fields(action="apply", changed='["styling"]', styling=json.dumps(style))
        )
        self.assertEqual(response.status, 303, await response.text())
        _, profiles = await self.repository.get_designs(1)
        profile = profiles["settings:general"]
        self.assertEqual(profile["header_palette"]["base"], "#52AABB")
        self.assertEqual(profile["footer_finish"], "gold")
        self.assertEqual(colors(profile)["overall"]["mode"], "custom")
        profile["text_color"] = "#112233"  # Native Command Center edit overrides cached UI state.
        self.assertEqual(colors(profile)["overrides"]["title"]["palette"]["base"], "#112233")
        self.assertIn("Ocean", await self.repository.get_palettes(1))

    async def test_uploaded_artwork_validation_and_default_restore(self):
        raw = io.BytesIO()
        Image.new("RGB", (400, 100), "navy").save(raw, "PNG")
        fields = await self.fields(
            action="apply", changed='["header_source"]', header_source="custom"
        )
        form = FormData()
        for key, value in fields.items():
            form.add_field(key, value)
        form.add_field(
            "image_header", raw.getvalue(), filename="header.png", content_type="image/png"
        )
        response = await self.post(form)
        self.assertEqual(response.status, 303, await response.text())
        _, profiles = await self.repository.get_designs(1)
        self.assertTrue(base64.b64decode(profiles["settings:general"]["header_background"]))
        response = await self.post(await self.fields(action="restore"))
        self.assertEqual(response.status, 303, await response.text())
        self.assertIsNotNone(
            (await self.repository.get_designs(1))[1]["settings:general"]["header_background"]
        )
        self.assertEqual((await self.post(await self.fields(action="apply"))).status, 303)
        self.assertIsNone(
            (await self.repository.get_designs(1))[1]["settings:general"]["header_background"]
        )

    async def test_invalid_fields_do_not_write_any_design(self):
        for updates in (
            dict(changed='["height"]', height="20"),
            dict(changed='["dim"]', dim="99"),
            dict(changed='["title"]', title="x" * 49),
            dict(changed='["permissions"]'),
            dict(changed='["styling"]', styling="{}"),
            dict(changed='["footer_content"]', footer_content="icon"),
        ):
            response = await self.post(await self.fields(action="apply", **updates))
            self.assertEqual(response.status, 400, await response.text())
        self.assertEqual(await self.repository.get_designs(1), (None, {}))

    async def test_welcome_image_uses_native_preview_and_separate_scope(self):
        raw = io.BytesIO()
        Image.new("RGB", (100, 100), "navy").save(raw, "PNG")
        avatar = SimpleNamespace(read=AsyncMock(return_value=raw.getvalue()))
        avatar.with_format = lambda _: avatar
        avatar.with_size = lambda _: avatar
        self.actor.display_avatar, self.actor.display_name = avatar, "Example admin"
        self.actor.guild = self.guild
        response = await self.post(
            await self.fields(action="select", target="welcome_image", replace="on")
        )
        self.assertEqual(response.status, 303, await response.text())
        response = await self.client.get(BASE)
        self.assertEqual(response.status, 200, await response.text())
        html = await response.text()
        self.assertIn("data:image/png;base64,", html)
        self.assertIn("Background darkening", html)
        self.assertNotIn('name="footer_text"', html)
        response = await self.post(
            await self.fields(action="apply", changed='["dim","title"]', dim="55", title="HELLO")
        )
        self.assertEqual(response.status, 303, await response.text())
        value = (await self.repository.get_designs(1))[1]["welcome_image"]
        self.assertEqual((value["title"], value["dim"]), ("HELLO", 55))
        self.assertIn("selected=welcome_image", response.headers["Location"])
        reopened = await self.client.get(response.headers["Location"])
        self.assertNotIn('name="footer_text"', await reopened.text())
        self.actor.display_avatar.read.assert_awaited()

    async def test_checklist_refresh_marks_only_selected_server_boards(self):
        board = dict(
            channel=20,
            guild=1,
            name="CHECKLIST",
            style="gold",
            height=280,
            footer_text="",
            header_background=None,
            footer_background=None,
            footer_icon=None,
        )
        store = SimpleNamespace(
            boards=lambda: [board, board | dict(guild=2, channel=30)],
            board=lambda ident: board if ident == 20 else None,
            update_board=Mock(),
        )
        self.bot.checklists = SimpleNamespace(store=store, wakeup=Mock())
        response = await self.post(
            await self.fields(action="select", target="checklist:20", replace="on")
        )
        self.assertEqual(response.status, 303, await response.text())
        response = await self.post(await self.fields(action="apply"))
        self.assertEqual(response.status, 303, await response.text())
        store.update_board.assert_called_once_with(20, style="gold", dirty=1)
        self.bot.checklists.wakeup.set.assert_called_once()

    async def test_deleted_checklist_draft_can_be_discarded(self):
        self.bot.checklists = SimpleNamespace(
            store=SimpleNamespace(
                boards=lambda: [dict(channel=20, guild=1, name="Tasks")],
            )
        )
        profile = default_profile("checklist:20")
        revision = await self.controller.drafts.save(
            1,
            50,
            "menu-appearance",
            0,
            "",
            "old-source",
            dict(
                selected=["checklist:20"], drafts={"checklist:20": profile}, editing="checklist:20"
            ),
        )
        self.bot.checklists = None
        response = await self.client.get(BASE)
        self.assertEqual(response.status, 400)
        self.assertIn("Discard unavailable-menu draft", await response.text())
        response = await self.post(dict(action="discard", draft_revision=revision))
        self.assertEqual(response.status, 303, await response.text())
        self.assertIsNone(await self.controller.drafts.get(1, 50, "menu-appearance", 0))

    async def test_text_palette_highlights_affect_native_rendering(self):
        from ky_bot.dashboard.menu_appearance import apply_colors
        from ky_bot.design.menu_design import render_menu
        from ky_bot.views.menu_strips import category_files

        profile = default_profile("settings:general") | dict(footer_text="HELLO")
        style = colors(profile)
        style["overall"] = dict(mode="custom", palette=dict(base="#52AABB", highlight="#FFFFFF"))
        apply_colors(profile, style)
        header, footer = render_menu(profile, "HELLO")
        files = category_files(
            ["DESIGN"],
            profile["style"],
            profile["text_color"],
            text_palette=profile["text_palette"],
        )
        try:
            heading = files[0].fp.read()
        finally:
            for file in files:
                file.close()
        style["overall"]["palette"]["highlight"] = "#FFBB22"
        apply_colors(profile, style)
        header2, footer2 = render_menu(profile, "HELLO")
        self.assertNotEqual(header, header2)
        self.assertNotEqual(footer, footer2)
        files = category_files(
            ["DESIGN"],
            profile["style"],
            profile["text_color"],
            text_palette=profile["text_palette"],
        )
        try:
            self.assertNotEqual(heading, files[0].fp.read())
        finally:
            for file in files:
                file.close()
