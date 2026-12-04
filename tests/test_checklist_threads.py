import itertools
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord

from ky_bot.checklists.service import ChecklistService


class ChecklistThreadSyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_all_archive_lock_and_completion_states(self):
        for archived, locked, done in itertools.product((False, True), repeat=3):
            with self.subTest(archived=archived, locked=locked, done=done):
                remote = dict(archived=archived, locked=locked)
                calls = []

                def fresh():
                    async def edit(**fields):
                        if remote["archived"] and fields != {
                            "archived": False,
                            "reason": fields.get("reason"),
                        }:
                            raise discord.HTTPException(
                                SimpleNamespace(status=400, reason="Bad Request"),
                                {"code": 50083, "message": "Thread is archived"},
                            )
                        calls.append(fields)
                        remote.update({k: v for k, v in fields.items() if k != "reason"})
                        # Return a NEW thread, matching discord.py's edit semantics.
                        return fresh()

                    return SimpleNamespace(**remote, edit=edit)

                store = SimpleNamespace(
                    pending_thread_sync=Mock(return_value=[dict(id=1, thread=9, done=done)]),
                    thread_synced=Mock(),
                )
                client = SimpleNamespace(fetch_channel=AsyncMock(side_effect=lambda _: fresh()))
                service = ChecklistService(client, store)
                await service.sync_task_threads()
                self.assertEqual(remote, dict(archived=done, locked=done))
                store.thread_synced.assert_called_once_with(1)
                if archived and (archived != done or locked != done):
                    self.assertEqual(calls[0]["archived"], False)
                    self.assertNotIn("locked", calls[0])
                if archived == done and locked == done:
                    self.assertEqual(calls, [])

    async def test_failed_update_stays_pending_for_retry(self):
        thread = SimpleNamespace(
            archived=False,
            locked=False,
            edit=AsyncMock(
                side_effect=discord.Forbidden(
                    SimpleNamespace(status=403, reason="Forbidden"), "Missing permission"
                )
            ),
        )
        store = SimpleNamespace(
            pending_thread_sync=lambda: [dict(id=1, thread=9, done=True)], thread_synced=Mock()
        )
        service = ChecklistService(
            SimpleNamespace(fetch_channel=AsyncMock(return_value=thread)), store
        )
        with self.assertLogs(level="ERROR"):
            await service.sync_task_threads()
        store.thread_synced.assert_not_called()

    async def test_deleted_thread_is_not_retried_forever(self):
        error = discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), "Unknown channel")
        store = SimpleNamespace(
            pending_thread_sync=lambda: [dict(id=1, thread=9, done=True)], thread_synced=Mock()
        )
        service = ChecklistService(
            SimpleNamespace(fetch_channel=AsyncMock(side_effect=error)), store
        )
        await service.sync_task_threads()
        store.thread_synced.assert_called_once_with(1)
