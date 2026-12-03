import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord

from ky_bot.checklists.categories import CategoryPrompt, NewCategory
from ky_bot.checklists.store import ChecklistStore


class CategoryDraftTests(unittest.IsolatedAsyncioTestCase):
    async def test_new_category_updates_picker_without_filing_until_save(self):
        store = ChecklistStore(":memory:")
        self.addCleanup(store.db.close)
        store.create(10, 1, 20)
        store.add(10, 1000, 50, "Draft task", [])
        tid = store.db.execute("SELECT id FROM tasks").fetchone()[0]
        before = store.task(tid)
        for index in range(24):
            store.add_category(10, f"Category {index}")
        service = SimpleNamespace(store=store, lock=asyncio.Lock(), wakeup=asyncio.Event())
        store.prompt(tid, 900)
        before = store.task(tid)
        interaction = SimpleNamespace(
            guild=SimpleNamespace(id=1),
            channel_id=10,
            response=SimpleNamespace(
                defer=AsyncMock(),
                edit_message=AsyncMock(),
                send_message=AsyncMock(),
                send_modal=AsyncMock(),
            ),
            message=SimpleNamespace(delete=AsyncMock()),
            edit_original_response=AsyncMock(),
            delete_original_response=AsyncMock(),
        )
        prompt = CategoryPrompt(service, before)
        open_editor = next(
            item for item in prompt.walk_children() if isinstance(item, discord.ui.Button)
        )
        await open_editor.callback(interaction)
        self.assertEqual(store.task(tid), before)
        interaction.message.delete.assert_not_awaited()
        picker = interaction.response.send_message.call_args.kwargs["view"]
        priority = next(
            item
            for item in picker.walk_children()
            if isinstance(item, discord.ui.Select) and item.placeholder == "Choose priority"
        )
        priority._values = ["high"]
        await priority.callback(interaction)
        picker = interaction.response.edit_message.call_args.kwargs["view"]
        new = next(
            item
            for item in picker.walk_children()
            if isinstance(item, discord.ui.Button) and item.label == "Create new category"
        )
        await new.callback(interaction)
        modal = interaction.response.send_modal.call_args.args[0]
        self.assertIsInstance(modal, NewCategory)
        modal.name._value = "New category"
        with patch("ky_bot.checklists.categories.allowed", new=AsyncMock(return_value=True)):
            await modal.on_submit(interaction)
        self.assertEqual(store.task(tid), before)
        picker = interaction.edit_original_response.call_args.kwargs["view"]
        category = store.categories(10)[-1]
        self.assertEqual(picker.selection, {"category": category["id"], "priority": "high"})
        selector = next(
            item
            for item in picker.walk_children()
            if isinstance(item, discord.ui.Select) and "category" in item.placeholder
        )
        self.assertTrue(next(o for o in selector.options if o.value == str(category["id"])).default)
        priority = next(
            item
            for item in picker.walk_children()
            if isinstance(item, discord.ui.Select) and item.placeholder == "Choose priority"
        )
        priority._values = ["low"]
        await priority.callback(interaction)
        picker = interaction.response.edit_message.call_args.kwargs["view"]
        self.assertEqual(store.task(tid), before)
        save = next(
            item
            for item in picker.walk_children()
            if isinstance(item, discord.ui.Button) and item.label == "Save Task"
        )
        with patch("ky_bot.checklists.categories.dismiss_later"):
            await save.callback(interaction)
        after = store.task(tid)
        self.assertEqual(after["category_id"], category["id"])
        self.assertEqual(after["priority"], "low")
        self.assertFalse(after["awaiting_category"])
        self.assertEqual(after["revision"], before["revision"] + 1)
