import io
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from ky_bot.admin_functions.invite_contest import (
    STYLES,
    InviteContests,
    defaults,
    name_image,
    render,
)
from ky_bot.admin_functions.settings_repository import open_settings


class InviteContestTests(unittest.IsolatedAsyncioTestCase):
    async def test_scoring_respects_window_retention_and_unique_members(self):
        async with open_settings(Path(":memory:")) as repository:
            service = InviteContests(
                SimpleNamespace(server_settings=SimpleNamespace(repository=repository))
            )
            now = int(time.time())
            await service.save(1, now - 10, now + 60, defaults())
            await service.record_link(1, "code", 15, now)
            await service.record_link(1, "code", 15, now)
            await service.record_join(1, 2, 15, now)
            await service.record_join(1, 3, 15, now)
            await service.record_join(1, 3, 99, now)
            await service.record_join(1, 4, 15, now - 11)
            await service.record_join(1, 5, 15, now + 60)
            await service.record_join(2, 6, 15, now)
            await service.record_departure(1, 2, now + 1)
            await service.record_departure(1, 3, now + 60)
            contest = await service.get(1)
            self.assertEqual(await service.standings(contest), [(15, 1, 2, 1)])
            contest["config"]["stay"] = False
            await service.save(1, contest["starts"], contest["ends"], contest["config"])
            self.assertEqual(await service.standings(await service.get(1)), [(15, 2, 2, 1)])

    def test_three_layouts_render_special_names_and_fall_back_to_username(self):
        samples = ("✧ Nóva ✧", "月影", "Raven 👩🏽‍💻", "𝙀𝙘𝙝𝙤")
        rows = [
            (index, SimpleNamespace(display_name=name, name="discorduser"), 20 - index, 22, 3, None)
            for index, name in enumerate(samples, 1)
        ]
        for style in STYLES:
            with self.subTest(style=style):
                graphics = render(defaults() | {"style": style}, rows)
                self.assertEqual(set(graphics), {"header", "standings", "footer"})
                for png in graphics.values():
                    with Image.open(io.BytesIO(png)) as image:
                        image.verify()
        unsupported = SimpleNamespace(display_name="Name " + chr(0x10FFFF), name="discorduser")
        username = SimpleNamespace(display_name="discorduser", name="discorduser")
        self.assertEqual(
            name_image(unsupported, 1, 36, 300).tobytes(),
            name_image(username, 1, 36, 300).tobytes(),
        )
