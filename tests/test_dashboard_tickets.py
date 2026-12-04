import copy
import io
import json
import unittest
from html.parser import HTMLParser
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
from aiohttp import FormData, web
from aiohttp.test_utils import TestClient, TestServer
from multidict import MultiDict
from PIL import Image

from ky_bot.dashboard.command_center import DashboardCommandCenter
from ky_bot.dashboard.ticket_settings import GROUPS
from ky_bot.dashboard.tickets import DashboardTickets
from ky_bot.tickets.command import Tickets
from ky_bot.tickets.opening import CONTROL_NAMES, opening_design
from ky_bot.tickets.presentation import published_layout
from ky_bot.tickets.sections import new_section
from ky_bot.tickets.store import Store, defaults, new_panel, new_type
from ky_bot.tickets.styling import active, apply, seed

BASE = "/dashboard/manage/1/tickets"
ORIGIN = "https://ky.example"
PANEL = "a" * 32
TOPIC = "b" * 32


class Fields(HTMLParser):
    """Read successful controls from the actual editor, including hidden JSON state."""

    def __init__(self, html):
        super().__init__()
        self.data = MultiDict()
        self.form = False
        self.done = False
        self.control = None
        self.option = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form" and not self.done:
            self.form = True
        if not self.form:
            return
        name = attrs.get("name")
        if tag == "input" and name and "disabled" not in attrs:
            kind = attrs.get("type", "text")
            if kind not in {"file", "checkbox", "radio", "submit"} or (
                kind in {"checkbox", "radio"} and "checked" in attrs
            ):
                self.data.add(name, attrs.get("value", "on" if kind == "checkbox" else ""))
        if tag in {"textarea", "select"}:
            self.control = dict(
                tag=tag, name=name, text="", options=[], multiple="multiple" in attrs
            )
        if tag == "option" and self.control:
            self.option = dict(value=attrs.get("value", ""), selected="selected" in attrs)

    def handle_data(self, data):
        if self.control and self.control["tag"] == "textarea":
            self.control["text"] += data

    def handle_endtag(self, tag):
        if tag == "form" and self.form:
            self.done, self.form = True, False
        if tag == "option" and self.control:
            self.control["options"].append(self.option)
            self.option = None
        if self.control and tag == self.control["tag"]:
            control = self.control
            if control["name"]:
                if tag == "textarea":
                    self.data.add(control["name"], control["text"])
                else:
                    selected = [o for o in control["options"] if o["selected"]]
                    if not selected and not control["multiple"]:
                        selected = control["options"][:1]
                    for option in selected:
                        self.data.add(control["name"], option["value"])
            self.control = None


class DisclosureGroups(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.parents = []
        self.conflicts = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        if tag == "details":
            name = dict(attrs).get("name")
            if name and name in self.parents:
                self.conflicts.append(name)
            self.parents.append(name)

    def handle_endtag(self, tag):
        if tag == "details":
            self.parents.pop()


class DashboardTicketTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = await Store.open(":memory:")
        self.actor = SimpleNamespace(id=50)
        self.role = Mock(spec=discord.Role)
        self.role.id, self.role.name, self.role.position = 7, "Support", 1
        self.role.managed = False
        self.role.is_default.return_value = False
        self.channel = Mock(spec=discord.TextChannel)
        self.channel.id, self.channel.name, self.channel.category_id = 100, "tickets", 0
        self.channel.permissions_for.return_value = SimpleNamespace(attach_files=True)
        self.channel.send = AsyncMock(return_value=SimpleNamespace(id=200))
        self.channel.set_permissions = AsyncMock()
        self.channel.edit = AsyncMock()
        self.channel.fetch_message = AsyncMock()
        self.guild = SimpleNamespace(
            id=1,
            name="Example",
            icon=None,
            me=SimpleNamespace(id=90),
            roles=[self.role],
            emojis=[],
            categories=[],
            text_channels=[self.channel],
            get_role=lambda ident: self.role if ident == 7 else None,
            get_channel=lambda ident: self.channel if ident == 100 else None,
        )
        self.bot = SimpleNamespace(user=SimpleNamespace(id=90))
        self.cog = Tickets(self.bot)
        self.cog.store = self.store
        self.cog.validate_type = AsyncMock()
        self.cog.validate_destination = Mock()
        self.cog.validate_log = AsyncMock()
        self.cog.apply_log_access = AsyncMock(return_value=1)
        self.bot.get_cog = lambda name: self.cog if name == "Tickets" else None
        self.center = DashboardCommandCenter(
            SimpleNamespace(settings=SimpleNamespace(origin=ORIGIN)), self.bot
        )
        self.center.administrator = AsyncMock(return_value=(self.guild, self.actor))
        self.center.selector = Mock(return_value="")
        self.center.server_sidebar = Mock(return_value="")
        self.controller = DashboardTickets(self.center)
        self.config = defaults()
        self.config["types"][TOPIC] = new_type("Support")
        self.config["panels"][PANEL] = new_panel("Support") | dict(channel=100, types=[TOPIC])
        self.revision = await self.store.configure(1, None, self.config)
        app = web.Application()
        self.controller.register(app.router)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        await self.store.close()

    async def fields(self, view="builder", entry=PANEL, **query):
        response = await self.client.get(BASE, params=dict(view=view, entry=entry, **query))
        self.assertEqual(response.status, 200)
        return Fields(await response.text()).data

    async def post(self, fields, *, preview=False, origin=ORIGIN):
        return await self.client.post(
            BASE + ("/preview" if preview else ""),
            data=fields,
            headers={"Origin": origin},
            allow_redirects=False,
        )

    async def test_every_command_center_setting_is_available_and_gets_are_readonly(self):
        self.assertEqual(set().union(*map(set, GROUPS.values())), set(defaults()["defaults"]))
        for view, entry in (("builder", PANEL), ("types", TOPIC), ("defaults", "")):
            fields = await self.fields(view, entry)
            for key in defaults()["defaults"]:
                self.assertIn(
                    "setting." + key,
                    fields.keys()
                    | {
                        "setting." + k
                        for k in (
                            "support_roles",
                            "manager_roles",
                            "approver_roles",
                            "log_viewer_roles",
                            "allowed_roles",
                            "blocked_roles",
                            "log_channels",
                            "transcript_channels",
                            "require_approval",
                            "ping_staff",
                            "dm_transcript",
                        )
                    },
                )
        for view in ("panels", "queue", "access"):
            self.assertEqual((await self.client.get(BASE, params={"view": view})).status, 200)
        self.assertEqual((await self.store.config(1))[0], self.revision)
        self.channel.send.assert_not_awaited()

    async def test_nested_settings_remain_expandable_and_navigation_uses_shared_styling(self):
        for surface in ("public", "opened"):
            response = await self.client.get(
                BASE, params=dict(view="builder", entry=PANEL, surface=surface)
            )
            html = await response.text()
            self.assertEqual(DisclosureGroups(html).conflicts, [])
            self.assertIn('class="ticket-navigation role-rail embed-navigation"', html)
            self.assertIn('aria-current=page>Panel Builder', html)

    async def test_all_native_previews_and_paging_are_readonly(self):
        for view, entry in (("builder", PANEL), ("types", TOPIC)):
            fields = await self.fields(view, entry)
            for surface, state in (
                ("public", "waiting_staff"),
                ("opened", "pending_approval"),
                ("opened", "closed"),
            ):
                fields.update(surface=surface, preview_state=state)
                response = await self.post(fields, preview=True)
                self.assertEqual(response.status, 200, await response.text())
                result = await response.json()
                self.assertEqual(result["html"].count('class="role-message-preview"'), 1)
        config = copy.deepcopy(self.config)
        for i in range(7):
            key = f"{i:032x}"
            config["types"][key] = new_type(f"Topic {i}")
            config["panels"][PANEL]["types"].append(key)
        await self.store.configure(1, self.revision, config)
        fields = await self.fields()
        fields["preview_page"] = "1"
        response = await self.post(fields, preview=True)
        self.assertEqual(response.status, 200, await response.text())
        self.assertEqual((await response.json())["page"], 1)
        self.channel.send.assert_not_awaited()

    async def test_save_publish_preserves_bindings_snapshots_and_no_permission_writes(self):
        fields = await self.fields()
        fields.update(
            action="publish", panel_name="Help", **{"public.introduction": "Pick a topic."}
        )
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        revision, config = await self.store.config(1)
        panel = config["panels"][PANEL]
        self.assertEqual((panel["message"], panel["published_channel"]), (200, 100))
        self.assertEqual(panel["published_layout"]["panel"]["introduction"], "Pick a topic.")
        self.assertIsNotNone(active(panel["published_layout"]["panel"]))
        fields = await self.fields()
        fields.update(
            action="save",
            message="999",
            published_channel="999",
            **{"public.introduction": "Unpublished edit"},
        )
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        _, config = await self.store.config(1)
        panel = config["panels"][PANEL]
        self.assertEqual(panel["message"], 200)
        self.assertEqual(panel["published_layout"]["panel"]["introduction"], "Pick a topic.")
        response = await self.post(fields)
        self.assertEqual(response.status, 400)
        self.channel.send.assert_awaited_once()
        self.channel.edit.assert_not_awaited()
        self.channel.set_permissions.assert_not_awaited()
        self.cog.apply_log_access.assert_not_awaited()
        self.assertNotEqual((await self.store.config(1))[0], revision)

    async def test_explicit_empty_override_differs_from_inheritance_and_reset(self):
        fields = await self.fields()
        fields.update(action="save", **{"override.support_roles": "on"})
        await self.post(fields)
        _, config = await self.store.config(1)
        self.assertEqual(config["panels"][PANEL]["overrides"], {"support_roles": []})
        fields = await self.fields()
        fields["action"] = "reset"
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        self.assertEqual((await self.store.config(1))[1]["panels"][PANEL]["overrides"], {})

    async def test_topic_questions_overrides_and_validation(self):
        fields = await self.fields("types", TOPIC)
        fields.update(
            action="save",
            questions=json.dumps([f"Question {i}" for i in range(5)]),
            **{"override.max_open": "on", "setting.max_open": "3"},
        )
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        _, config = await self.store.config(1)
        self.assertEqual(len(config["types"][TOPIC]["questions"]), 5)
        self.assertEqual(config["types"][TOPIC]["overrides"], {"max_open": 3})
        fields = await self.fields("types", TOPIC)
        fields.update(action="save", questions=json.dumps(["Question"] * 6))
        self.assertEqual((await self.post(fields)).status, 400)

    async def test_opened_controls_templates_and_extra_sections(self):
        fields = await self.fields(surface="opened")
        fields.update(
            action="save",
            **{
                "opened.info_title": "{type} · {number}",
                "opened.status.waiting_staff": "Staff will reply soon",
                "opened.before_sections": json.dumps([new_section() | dict(heading="NEXT STEPS")]),
            },
        )
        for key in CONTROL_NAMES:
            fields["opened.button." + key + ".style"] = "blue"
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        design = opening_design((await self.store.config(1))[1]["panels"][PANEL])
        self.assertEqual(design["status_labels"]["waiting_staff"], "Staff will reply soon")
        self.assertEqual(set(design["control_labels"]), set(CONTROL_NAMES))
        self.assertEqual(design["before_sections"][0]["heading"], "NEXT STEPS")
        fields = await self.fields()
        fields.update(
            action="save", opened_changed="1", **{"opened.info_title": "{not_a_placeholder}"}
        )
        self.assertEqual((await self.post(fields)).status, 400)

    async def test_public_edits_keep_inherited_opened_design_and_channel_binding(self):
        fields = await self.fields()
        self.assertEqual(fields["public.header_title"], "Contact Staff")
        fields.update(action="save", **{"override.welcome": "on", "setting.welcome": "New welcome"})
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        panel = (await self.store.config(1))[1]["panels"][PANEL]
        self.assertFalse(panel.get("opening_panel"))
        self.assertEqual(opening_design(panel, welcome="New welcome")["before_text"], "New welcome")

    async def test_log_access_requires_explicit_review_confirmation_and_current_destinations(self):
        fields = await self.fields("defaults", "")
        fields.update(action="save", **{"setting.log_channels": "100"})
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        revision, _ = await self.store.config(1)
        fields = MultiDict(view="defaults", entry="", revision=revision, action="check-logs")
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        self.cog.validate_log.assert_awaited_once()
        self.cog.apply_log_access.assert_not_awaited()
        fields["action"] = "apply-access"
        self.assertEqual((await self.post(fields)).status, 400)
        fields["confirm_access"] = "on"
        self.assertEqual((await self.post(fields)).status, 400)
        fields["access_channels"] = "100"
        self.assertEqual((await self.post(fields)).status, 303)
        self.cog.apply_log_access.assert_awaited_once()

    async def test_guild_origin_admin_and_upload_boundaries(self):
        fields = await self.fields()
        fields["action"] = "save"
        self.assertEqual((await self.post(fields, origin="https://other.example")).status, 403)
        fields["entry"] = "c" * 32
        self.assertEqual((await self.post(fields)).status, 400)
        fields = await self.fields()
        fields.update(action="save", channel="999")
        self.assertEqual((await self.post(fields)).status, 400)
        fields = await self.fields()
        fields["action"] = "save"
        image = io.BytesIO()
        Image.new("RGB", (120, 30), "blue").save(image, "PNG")
        form = FormData()
        for key, value in fields.items():
            form.add_field(key, value)
        form.add_field(
            "public.header_upload",
            image.getvalue(),
            filename="header.png",
            content_type="image/png",
        )
        response = await self.post(form)
        self.assertEqual(response.status, 303, await response.text())
        self.assertEqual((await self.store.config(1))[1]["panels"][PANEL]["header_mode"], "custom")
        self.center.administrator.side_effect = web.HTTPForbidden
        self.assertEqual((await self.post(fields, preview=True)).status, 403)

    async def test_custom_palette_survives_public_snapshot_and_detects_command_center_changes(self):
        style = seed(self.config["panels"][PANEL])
        style["overall"] = dict(mode="custom", palette={"base": "#F29B8A"})
        style["colors"] = {"Peach": "#F29B8A"}
        panel = apply(self.config["panels"][PANEL], style)
        config = copy.deepcopy(self.config)
        config["panels"][PANEL] = panel
        snapshot = published_layout(config, PANEL)
        self.assertEqual(active(snapshot["panel"])["overall"]["palette"]["base"], "#F29B8A")
        panel["header_finish"] = "gold"
        self.assertIsNone(active(panel))

    async def test_new_panel_is_saved_only_on_submit_and_previews_external_images_safely(self):
        fields = await self.fields(entry="")
        self.assertEqual((await self.store.config(1))[0], self.revision)
        ident = fields["entry"]
        self.assertNotIn(ident, self.config["panels"])
        fields.update(
            panel_name="Another panel",
            channel="100",
            action="save",
            **{"public.image": "https://example.test/image.png?x=1&y=2"},
        )
        response = await self.post(fields, preview=True)
        self.assertEqual(response.status, 200, await response.text())
        self.assertIn("https://example.test/image.png?x=1&amp;y=2", (await response.json())["html"])
        self.assertEqual((await self.store.config(1))[0], self.revision)
        response = await self.post(fields)
        self.assertEqual(response.status, 303, await response.text())
        panel = (await self.store.config(1))[1]["panels"][ident]
        self.assertEqual(panel["channel"], 100)
        self.assertFalse(panel["message"])
        self.channel.send.assert_not_awaited()

    async def test_opened_button_style_and_custom_emoji_appear_in_preview(self):
        fields = await self.fields(surface="opened")
        fields.update(**{"opened.button.claim.style": "green"})
        response = await self.post(fields, preview=True)
        self.assertEqual(response.status, 200, await response.text())
        self.assertIn("discord-button-success", (await response.json())["html"])


if __name__ == "__main__":
    unittest.main()
