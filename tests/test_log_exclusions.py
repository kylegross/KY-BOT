import unittest
from types import SimpleNamespace

from ky_bot.admin_functions.settings_repository import open_settings
from ky_bot.services.log_exclusions import excluded


class LogExclusionTests(unittest.IsolatedAsyncioTestCase):
    async def test_filters_remain_independent_and_follow_thread_categories(self):
        async with open_settings(":memory:") as repository:
            await repository.set_log_exclusions(1, [20])
            await repository.set_log_exclusions(1, [30], "advice")
            await repository.set_log_exclusions(1, [40], "confessions")
            source = SimpleNamespace(id=10, parent_id=11, parent=None)
            parent = SimpleNamespace(id=11, category_id=30)
            guild = SimpleNamespace(
                get_channel_or_thread=lambda _: source, get_channel=lambda _: parent
            )
            bot = SimpleNamespace(
                server_settings=SimpleNamespace(repository=repository),
                get_guild=lambda _: guild,
            )
            self.assertTrue(await excluded(bot, 1, "advice", 10))
            self.assertFalse(await excluded(bot, 1, "confessions", 10))
            self.assertTrue(await excluded(bot, 1, "confessions", 40))
            self.assertFalse(await excluded(bot, 2, "confessions", 40))
            self.assertFalse(await excluded(bot, 1, "members", None))
            self.assertEqual((await repository.get(1)).log_excluded_channel_ids, (20,))
            await repository.set_log_exclusions(1, [], "advice")
            self.assertFalse(await excluded(bot, 1, "advice", 10))
            self.assertTrue(await excluded(bot, 1, "confessions", 40))
