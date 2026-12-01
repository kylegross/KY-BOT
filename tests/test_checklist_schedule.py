import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from ky_bot.checklists.board import page_entries
from ky_bot.checklists.schedule import save_personal_reminder
from ky_bot.checklists.service import ChecklistService
from ky_bot.checklists.store import ChecklistStore


class ChecklistScheduleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = ChecklistStore(":memory:")
        self.addCleanup(self.store.db.close)
        self.store.create(10, 1, 20)

    def add(self, source, title, priority):
        self.store.add(10, source, 50, title, [])
        task_id = self.store.db.execute(
            "SELECT id FROM tasks WHERE source=?", (source,)
        ).fetchone()[0]
        task = self.store.task(task_id)
        self.store.move_task(task_id, None, task["revision"], priority=priority)
        return self.store.task(task_id)

    def test_board_sorts_before_pagination_and_keeps_order_inside_a_priority(self):
        for source, priority in enumerate(("low", "medium", "high", "low", "high"), 1):
            self.add(source, f"Task {source}", priority)
        board = self.store.board(10)
        entries, _, pages = page_entries(board, self.store.tasks(10), [])
        self.assertEqual(
            [task["title"] for _, _, task in entries],
            [
                "Task 3",
                "Task 5",
                "Task 2",
                "Task 1",
            ],
        )
        self.assertEqual(pages, 2)

    async def test_due_relative_and_standalone_reminders_are_private_and_independent(self):
        task = self.add(1, "Review notes", "high")
        now = int(time.time())
        with self.assertRaisesRegex(ValueError, "Set a due date"):
            save_personal_reminder(self.store, task, 50, "1h")
        self.store.set_reminder(task["id"], 51, at_time=now + 100)
        self.store.set_due(task["id"], task["revision"], now + 7200)
        task = self.store.task(task["id"])
        save_personal_reminder(self.store, task, 50, "1h")
        self.assertEqual([row["member"] for row in self.store.pending_reminders(now + 200)], [51])
        self.store.set_due(task["id"], task["revision"], None)
        self.assertIsNone(self.store.reminder(task["id"], 50))
        member = SimpleNamespace(
            id=51,
            bot=False,
            guild_permissions=discord.Permissions(manage_guild=True),
            send=AsyncMock(),
        )
        guild = SimpleNamespace(id=1, fetch_member=AsyncMock(return_value=member))
        channel = SimpleNamespace(
            guild=guild, permissions_for=lambda member: discord.Permissions(view_channel=True)
        )
        service = ChecklistService(SimpleNamespace(), self.store)
        service.channel = AsyncMock(return_value=channel)
        with patch("ky_bot.checklists.service.time.time", return_value=now + 200):
            await service.deliver_reminders()
            await service.deliver_reminders()
        guild.fetch_member.assert_awaited_once_with(51)
        member.send.assert_awaited_once()
        self.assertIn("Review notes", member.send.await_args.args[0])
        self.assertIsNone(self.store.reminder(task["id"], 51))
