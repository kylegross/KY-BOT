"""Real-store checklist dashboard authorization, drafts, and task lifecycle checks."""

import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from ky_bot.checklists.service import ChecklistService
from ky_bot.checklists.store import ChecklistStore
from ky_bot.dashboard import ROOT, STATIC
from ky_bot.dashboard.checklists import DashboardChecklists
from ky_bot.dashboard.command_center import DashboardCommandCenter

BASE = "/dashboard/manage/1/checklists"
ORIGIN = "https://dashboard.example"


class ChecklistDashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = ChecklistStore(Path(self.temp.name) / "checklists.sqlite3")
        self.channels = []
        self.actor = SimpleNamespace(id=50, guild_permissions=SimpleNamespace(administrator=True))
        for ident in (20, 21, 22):
            channel = Mock(spec=discord.TextChannel)
            channel.id, channel.name, channel.category_id = ident, f"channel-{ident}", None
            channel.permissions_for.return_value = discord.Permissions.all()
            self.channels.append(channel)
        self.role = SimpleNamespace(
            id=10, name="Team", position=1, managed=False, is_default=lambda: False
        )
        self.guild = SimpleNamespace(
            id=1,
            name="Example server",
            text_channels=self.channels,
            categories=[],
            roles=[self.role],
            emojis=[],
            get_channel=lambda ident: next((c for c in self.channels if c.id == ident), None),
            get_role=lambda ident: self.role if ident == 10 else None,
        )
        for channel in self.channels:
            channel.guild = self.guild
        self.profiles, self.design_revision = {}, None

        async def get_designs(_):
            return self.design_revision, copy.deepcopy(self.profiles)

        async def apply_designs(_, profiles, expected):
            if expected != self.design_revision:
                raise ValueError("Artwork changed.")
            self.profiles, self.design_revision = copy.deepcopy(profiles), "saved-design"

        self.repository = SimpleNamespace(
            get_designs=get_designs,
            apply_designs=apply_designs,
            get_palettes=AsyncMock(return_value={}),
        )
        self.bot = SimpleNamespace(
            server_settings=SimpleNamespace(repository=self.repository),
            get_channel=self.guild.get_channel,
        )
        self.service = ChecklistService(self.bot, self.store)
        self.service.check_permissions = Mock()
        self.service.render_board = AsyncMock()
        self.service.ensure_thread = AsyncMock(return_value=SimpleNamespace(id=99))
        self.bot.get_cog = lambda name: (
            SimpleNamespace(service=self.service) if name == "Checklists" else None
        )
        dashboard = SimpleNamespace(
            settings=SimpleNamespace(origin=ORIGIN), install_button=Mock(return_value="")
        )
        self.center = DashboardCommandCenter(dashboard, self.bot)
        self.center.selector = Mock(return_value="")
        self.center.administrator = AsyncMock(return_value=(self.guild, self.actor))
        self.controller = DashboardChecklists(self.center)
        app = web.Application()
        self.controller.register(app.router)

        async def lettering_image(request):
            from ky_bot.dashboard.styling import lettering

            return web.Response(body=lettering(request.query["text"]), content_type="image/png")

        app.router.add_get(ROOT + "lettering", lettering_image)
        app.router.add_static(ROOT, STATIC)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.store.db.close()
        self.temp.cleanup()

    def board(self, channel=20):
        self.store.create(channel, 1, 0)
        return self.store.board(channel)

    async def post(self, data, *, preview=False, origin=ORIGIN):
        return await self.client.post(
            BASE + ("/preview" if preview else ""),
            data=data,
            headers={"Origin": origin, "X-Checklist-Request": "json"},
            allow_redirects=False,
        )

    def setup_fields(self, **changes):
        return (
            dict(
                entry="0",
                channel="20",
                name="TEAM CHECKLIST",
                role_id="0",
                log_channel="0",
                height="280",
                footer_text="",
                footer_kind="emblem",
                framed="on",
                source_revision="",
                draft_revision="",
                design_revision="",
                action="draft",
            )
            | changes
        )

    def task_fields(self, **changes):
        return (
            dict(
                entry="20",
                task="",
                title="Example task",
                category="",
                priority="medium",
                due_at="",
                reminder="",
                move="",
                action="task-save",
            )
            | changes
        )

    async def test_new_setup_and_native_preview_are_read_only(self):
        response = await self.client.get(BASE)
        self.assertEqual(response.status, 200)
        body = await response.text()
        for text in (
            "Channel",
            "Header artwork",
            "Footer artwork",
            "Colors &amp; Styling",
            "Save Draft",
            "Create &amp; Publish",
            "checklists.js",
        ):
            self.assertIn(text, body)
        response = await self.post(self.setup_fields(), preview=True)
        self.assertEqual(response.status, 200, await response.text())
        preview = await response.json()
        self.assertIn("No tasks", preview["html"])
        self.assertIn("data:image", preview["html"])
        self.assertEqual(preview["pages"], 1)
        self.assertEqual(self.store.boards(), [])
        self.service.render_board.assert_not_awaited()

    async def test_draft_is_durable_without_creating_a_board_or_posting(self):
        response = await self.post(self.setup_fields())
        self.assertEqual(response.status, 303, await response.text())
        draft = self.store.dashboard_draft(1, 20)
        self.assertEqual(draft["data"]["name"], "TEAM CHECKLIST")
        self.assertIsNone(self.store.board(20))
        self.assertFalse(self.profiles)
        self.service.render_board.assert_not_awaited()
        response = await self.client.get(BASE + "?channel=20")
        self.assertEqual(response.status, 200)
        self.assertIn("TEAM CHECKLIST", await response.text())
        response = await self.post(self.setup_fields(entry="20"))
        self.assertEqual(response.status, 400)

    async def test_publish_then_update_preserves_tasks_and_uses_shared_design(self):
        response = await self.post(self.setup_fields(action="publish", role_id="10"))
        self.assertEqual(response.status, 303, await response.text())
        board = self.store.board(20)
        self.assertEqual(board["role_id"], 10)
        self.assertEqual(self.profiles["checklist:20"]["title"], "TEAM CHECKLIST")
        self.service.render_board.assert_awaited_once()
        tid = self.store.save_dashboard_task(
            20, 50, title="Keep this", category=None, priority="high", due_at=None
        )
        response = await self.post(
            self.setup_fields(
                entry="20",
                action="publish",
                source_revision=str(self.store.board(20)["revision"]),
                design_revision=self.design_revision,
                name="UPDATED CHECKLIST",
            )
        )
        self.assertEqual(response.status, 303, await response.text())
        self.assertEqual(self.store.task(tid)["title"], "Keep this")

    async def test_origin_authentication_channel_and_guild_isolation(self):
        response = await self.post(self.setup_fields(), origin="https://other.example")
        self.assertEqual(response.status, 403)
        self.store.create(22, 2, 0)
        response = await self.client.get(BASE + "?channel=22")
        self.assertEqual(response.status, 400)
        response = await self.post(self.setup_fields(channel="999"))
        self.assertEqual(response.status, 400)
        self.channels[0].permissions_for.return_value = discord.Permissions.none()
        response = await self.post(self.setup_fields())
        self.assertEqual(response.status, 400)
        self.center.administrator.assert_awaited()

    async def test_category_creation_selects_without_mutating_task(self):
        self.board()
        tid = self.store.save_dashboard_task(
            20, 50, title="Task", category=None, priority="low", due_at=None
        )
        before = self.store.task(tid)
        response = await self.post(
            dict(entry="20", action="category-add", category_name="Fixes", inline="1")
        )
        self.assertEqual(response.status, 200)
        category = (await response.json())["id"]
        self.assertEqual(self.store.task(tid), before)
        response = await self.post(
            self.task_fields(
                task=str(tid),
                revision=str(before["revision"]),
                category=str(category),
                priority="high",
            )
        )
        self.assertEqual(response.status, 303, await response.text())
        self.assertEqual(self.store.task(tid)["category_id"], category)
        self.assertEqual(self.store.task(tid)["priority"], "high")

    async def test_task_save_schedule_and_personal_reminders(self):
        self.board()
        response = await self.post(self.task_fields(due_at="2099-01-01T12:00", reminder="1h"))
        self.assertEqual(response.status, 303, await response.text())
        task = self.store.tasks(20)[0]
        self.assertEqual(self.store.reminder(task["id"], 50)["before_due"], 3600)
        self.assertEqual(task["source_deleted"], 1)
        response = await self.post(
            self.task_fields(task=str(task["id"]), revision=str(task["revision"]), reminder="1h")
        )
        self.assertEqual(response.status, 400)
        self.assertEqual(self.store.task(task["id"]), task)

    async def test_stale_task_and_foreign_category_rejected_atomically(self):
        self.board()
        self.store.create(21, 1, 0)
        category = self.store.add_category(21, "Other board")
        tid = self.store.save_dashboard_task(
            20, 50, title="Task", category=None, priority="medium", due_at=None
        )
        original = self.store.task(tid)
        for changes in (dict(revision="999"), dict(category=str(category))):
            response = await self.post(self.task_fields(task=str(tid), revision="0") | changes)
            self.assertEqual(response.status, 400)
            self.assertEqual(self.store.task(tid), original)

    async def test_subtasks_completion_reopen_and_delete_confirmation(self):
        self.board()
        tid = self.store.save_dashboard_task(
            20, 50, title="Task", category=None, priority="medium", due_at=None
        )
        base = dict(entry="20", task=str(tid), revision="0")
        response = await self.post(base | dict(action="subtask-add", subtask_title="Child"))
        self.assertEqual(response.status, 303)
        response = await self.post(base | dict(action="task-toggle"))
        self.assertEqual(response.status, 400)
        sub = self.store.subtasks(tid)[0]
        response = await self.post(
            base
            | dict(
                action="subtask-save",
                subtask=str(sub["id"]),
                subtask_revision="0",
                subtask_title="Child",
                done="on",
            )
        )
        self.assertEqual(response.status, 303)
        response = await self.post(base | dict(action="task-toggle"))
        self.assertEqual(response.status, 303)
        self.assertTrue(self.store.task(tid)["done"])
        revision = str(self.store.task(tid)["revision"])
        response = await self.post(base | dict(revision=revision, action="task-delete"))
        self.assertEqual(response.status, 400)
        response = await self.post(
            base | dict(revision=revision, action="task-delete", confirm="delete")
        )
        self.assertEqual(response.status, 303)
        self.assertEqual(self.store.tasks(20), [])

    async def test_existing_and_new_task_editor_and_discussion(self):
        self.board()
        response = await self.client.get(BASE + "?channel=20&view=tasks&task=0")
        self.assertEqual(response.status, 200, await response.text())
        self.assertIn("Save Task", await response.text())
        tid = self.store.save_dashboard_task(
            20, 50, title="Task", category=None, priority="medium", due_at=None
        )
        response = await self.client.get(BASE + f"?channel=20&view=tasks&task={tid}")
        self.assertEqual(response.status, 200)
        response = await self.post(
            dict(entry="20", task=str(tid), revision="0", action="discussion")
        )
        self.assertEqual(response.status, 303)
        self.assertEqual(response.headers["Location"], "https://discord.com/channels/1/99")

    async def test_board_deletion_requires_current_revision_and_explicit_confirmation(self):
        board = self.board()
        fields = dict(
            entry="20", revision=str(board["revision"]), message="", action="delete-board"
        )
        response = await self.post(fields)
        self.assertEqual(response.status, 400)
        response = await self.post(fields | dict(confirm="delete"))
        self.assertEqual(response.status, 303)
        self.assertIsNone(self.store.board(20))

    async def test_blank_destination_preview_and_zero_revision_fields(self):
        response = await self.post(self.setup_fields(channel="", log_channel=""), preview=True)
        self.assertEqual(response.status, 200, await response.text())
        self.board()
        response = await self.client.get(BASE + "?channel=20")
        self.assertIn('name="source_revision" value="0"', await response.text())
        tid = self.store.save_dashboard_task(
            20, 50, title="Task", category=None, priority="medium", due_at=None
        )
        response = await self.client.get(BASE + f"?channel=20&view=tasks&task={tid}")
        self.assertIn('name="revision" value="0"', await response.text())

    async def test_initial_categories_stay_in_draft_then_publish_together(self):
        response = await self.post(self.setup_fields(categories_to_add="Fixes, Updates"))
        self.assertEqual(response.status, 303)
        self.assertEqual(self.store.categories(20), [])
        draft = self.store.dashboard_draft(1, 20)
        response = await self.post(
            self.setup_fields(
                entry="20",
                action="publish",
                draft_revision=draft["revision"],
                categories_to_add="Fixes, Updates",
            )
        )
        self.assertEqual(response.status, 303, await response.text())
        self.assertEqual([c["name"] for c in self.store.categories(20)], ["Fixes", "Updates"])

    async def test_shared_custom_palette_and_element_overrides_publish(self):
        styling = dict(
            version=2,
            overall=dict(mode="custom", palette=dict(base="#F29B8A")),
            overrides=dict(accent=dict(mode="solid", palette=dict(base="#00AA88"))),
            saved={},
            colors={},
        )
        response = await self.post(self.setup_fields(action="publish", styling=json.dumps(styling)))
        self.assertEqual(response.status, 303, await response.text())
        profile = self.profiles["checklist:20"]
        self.assertEqual(profile["header_palette"]["base"], "#F29B8A")
        self.assertEqual(profile["footer_palette"]["base"], "#F29B8A")
        self.assertEqual(profile["accent_color"], "#00AA88")

    async def test_stale_artwork_draft_can_be_discarded_without_overwriting_live_design(self):
        await self.post(self.setup_fields())
        draft = self.store.dashboard_draft(1, 20)
        self.design_revision = "changed-in-server"
        response = await self.post(
            self.setup_fields(entry="20", action="publish", draft_revision=draft["revision"])
        )
        self.assertEqual(response.status, 400)
        self.assertIsNone(self.store.board(20))
        response = await self.post(
            dict(entry="20", action="discard-draft", draft_revision=draft["revision"])
        )
        self.assertEqual(response.status, 303)
        self.assertIsNone(self.store.dashboard_draft(1, 20))

    async def test_category_rename_and_order_and_task_reordering(self):
        self.board()
        first = self.store.add_category(20, "First")
        second = self.store.add_category(20, "Second")
        response = await self.post(
            dict(entry="20", category=str(second), revision="0", action="category-move", move="top")
        )
        self.assertEqual(response.status, 303)
        self.assertEqual(self.store.categories(20)[0]["id"], second)
        category = self.store.category(first, 20)
        response = await self.post(
            dict(
                entry="20",
                category=str(first),
                revision=str(category["revision"]),
                action="category-rename",
                category_name="Renamed",
            )
        )
        self.assertEqual(response.status, 303)
        tid = self.store.save_dashboard_task(
            20, 50, title="Task", category=first, priority="medium", due_at=None
        )
        other = self.store.save_dashboard_task(
            20, 50, title="Other", category=first, priority="medium", due_at=None
        )
        response = await self.post(
            self.task_fields(task=str(other), revision="0", category=str(first), move="top")
        )
        self.assertEqual(response.status, 303)
        self.assertEqual([t["id"] for t in self.store.tasks(20)], [other, tid])

    async def test_real_service_publish_renders_to_saved_message_without_permission_edits(self):
        self.service.render_board = ChecklistService.render_board.__get__(self.service)
        self.service.priority_dots.for_guild = AsyncMock(
            return_value=dict(high="🔴", medium="🟡", low="🟢")
        )
        self.channels[0].send = AsyncMock(return_value=SimpleNamespace(id=100))
        response = await self.post(self.setup_fields(action="publish"))
        self.assertEqual(response.status, 303, await response.text())
        self.channels[0].send.assert_awaited_once()
        self.assertEqual(self.store.board(20)["message"], 100)
        self.assertEqual(self.store.board(20)["dirty"], 0)
        self.channels[0].edit.assert_not_called()
