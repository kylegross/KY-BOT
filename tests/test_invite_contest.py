import asyncio
import io
import json
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from navigation_audit import assert_footer_dividers
from PIL import Image

from ky_bot.admin_functions.invite_contest import (
    STYLES,
    InviteContests,
    defaults,
    name_image,
    open_contest,
    render,
)
from ky_bot.admin_functions.settings_repository import open_settings
from ky_bot.dashboard.invite_contest import (
    artwork_editor,
    consolidated_colors,
    contest_forms,
    contest_preview,
    draft_preview,
    palette_editor,
    save_contest,
    save_prize,
    selected_palette,
)
from ky_bot.design.metallic import parse_palette
from ky_bot.design.palette_editor import load_palettes


class InviteContestTests(unittest.IsolatedAsyncioTestCase):
    async def test_five_prizes_can_be_added_edited_and_removed(self):
        config = defaults()
        guild = SimpleNamespace()
        for index in range(5):
            save_prize(guild, config, dict(index=str(index), place="1", kind="xp", amount="100"))
        self.assertEqual(len(config["prizes"]), 5)
        self.assertEqual(len({p["id"] for p in config["prizes"]}), 5)
        with self.assertRaisesRegex(ValueError, "five"):
            save_prize(guild, config, dict(index="5", place="1", kind="xp", amount="100"))
        saved_id = config["prizes"][4]["id"]
        save_prize(guild, config, dict(index="4", place="1", kind="xp", amount="300"))
        self.assertEqual(config["prizes"][4]["id"], saved_id)
        self.assertEqual(config["prizes"][4]["amount"], 300)
        save_prize(guild, config, dict(index="0", place="1", remove="1"))
        save_prize(guild, config, dict(index="4", place="1", kind="xp", amount="200"))
        self.assertEqual(len(config["prizes"]), 5)

    async def test_dashboard_and_discord_share_palettes_only_within_the_selected_server(self):
        async with open_settings(Path(":memory:")) as repository:
            bot = SimpleNamespace(server_settings=SimpleNamespace(repository=repository))
            service = InviteContests(bot)
            bot.get_cog = lambda _: SimpleNamespace(contests=service)
            center = SimpleNamespace(bot=bot)
            guild = SimpleNamespace(id=1, roles=[])
            with patch("ky_bot.dashboard.invite_contest.channel_select", return_value=""):
                before = await contest_forms(center, guild)
            self.assertTrue(before.startswith('<div class="contest-settings">'))
            self.assertNotIn("Preview saved design", before)
            existing = parse_palette({"base": "#882233"})
            await repository.add_palette(1, "Discord Rose", existing)
            await repository.add_palette(1, "Ocean Blue", parse_palette({"base": "#1277AA"}))
            html = palette_editor(defaults(), await repository.get_palettes(1))
            self.assertLess(html.index("Iridescent Red"), html.index("Discord Rose"))
            self.assertLess(html.index("Discord Rose"), html.index("Create custom colors"))
            fields = {
                "appearance_editor": "1",
                "palette": "custom",
                "palette_name": "Dashboard Silver",
                "metallic_base": "#AABBCC",
                "title": "INVITE CONTEST",
                "starts": "2027-01-01T12:00",
                "ends": "2027-01-02T12:00",
                "style": "garden",
                "channel": "42",
                "limit": "5",
            }
            with patch("ky_bot.dashboard.invite_contest.destination"):
                await save_contest(center, guild, fields, "settings")
                selected = fields | {
                    "palette": "palette:Discord Rose",
                    "finish_header": "palette:Ocean Blue",
                    "finish_footer": "palette:Dashboard Silver",
                    "finish_standings": "palette:Discord Rose",
                    "finish_winner": "palette:Ocean Blue",
                }
                await save_contest(center, guild, selected, "settings")
            saved = await service.get(1)
            with patch("ky_bot.dashboard.invite_contest.channel_select", return_value=""):
                after = await contest_forms(center, guild)
            self.assertTrue(after.startswith('<div class="contest-settings">'))
            self.assertIn("Preview saved design", after)
            self.assertEqual(saved["config"]["metallic_palette"], existing)
            self.assertEqual(
                saved["config"]["artwork_palette_names"],
                {
                    "header": "Ocean Blue",
                    "footer": "Dashboard Silver",
                    "standings": "Discord Rose",
                    "winner": "Ocean Blue",
                },
            )
            shared = await load_palettes(SimpleNamespace(guild_id=1, client=bot))
            self.assertEqual(shared["Dashboard Silver"]["base"], "#AABBCC")
            html = consolidated_colors(saved["config"], shared)
            self.assertEqual(html.count("data-styling-editor"), 1)
            self.assertIn("Ocean Blue", html)
            self.assertNotIn("finish_header", artwork_editor(saved["config"], shared))
            original = await asyncio.to_thread(render, saved["config"], [])
            changed = dict(
                saved["config"],
                artwork_palettes={
                    **saved["config"]["artwork_palettes"],
                    "header": existing,
                },
            )
            updated = await asyncio.to_thread(render, changed, [])
            self.assertNotEqual(original["header"], updated["header"])
            self.assertEqual(original["footer"], updated["footer"])
            self.assertEqual(original["standings"], updated["standings"])
            self.assertEqual(await load_palettes(SimpleNamespace(guild_id=2, client=bot)), {})
            with self.assertRaisesRegex(ValueError, "this server"):
                await selected_palette(center, 2, selected)

    async def test_style_previews_work_before_save_and_follow_accent(self):
        service = SimpleNamespace(get=AsyncMock(return_value=None))
        center = SimpleNamespace(
            bot=SimpleNamespace(get_cog=lambda _: SimpleNamespace(contests=service))
        )
        guild = SimpleNamespace(id=1)
        silver = await contest_preview(center, guild, "style-podium", accent="#D6E2F3")
        gold = await contest_preview(center, guild, "style-podium", accent="#E8C47C")
        ladder = await contest_preview(center, guild, "style-ladder", accent="#E8C47C")
        self.assertNotEqual(silver.body, gold.body)
        self.assertNotEqual(gold.body, ladder.body)
        with Image.open(io.BytesIO(gold.body)) as thumbnail:
            self.assertLessEqual(thumbnail.width, 1000)

    async def test_draft_palette_and_footer_emoji_preview_without_writing_settings(self):
        saved = defaults()
        service = SimpleNamespace(get=AsyncMock(return_value={"config": saved}), save=AsyncMock())
        center = SimpleNamespace(
            bot=SimpleNamespace(get_cog=lambda _: SimpleNamespace(contests=service))
        )
        fields = {
            "appearance_editor": "1",
            "palette": "custom",
            "title": "INVITE CONTEST",
            "metallic_base": "#D74B8A",
            "metallic_highlight": "#F9BCDB",
            "metallic_shadow": "#401529",
            "metallic_accent": "#C894E9",
            "footer_emoji": "🌸",
        }
        result = await draft_preview(center, SimpleNamespace(id=1), fields)
        self.assertEqual(result.status, 200, result.text)
        self.assertEqual(set(json.loads(result.text)), set(STYLES))
        service.save.assert_not_awaited()
        self.assertEqual(saved, defaults())

    async def test_setup_uses_branded_artwork_and_a_separate_close_control(self):
        interaction = SimpleNamespace(
            user=SimpleNamespace(id=7),
            guild_id=1,
            permissions=discord.Permissions(administrator=True),
            client=SimpleNamespace(
                settings=SimpleNamespace(dashboard=None),
                get_cog=lambda _: SimpleNamespace(contests=None),
            ),
            response=SimpleNamespace(defer=AsyncMock()),
            edit_original_response=AsyncMock(),
        )
        await open_contest(interaction)
        response = interaction.edit_original_response.await_args.kwargs
        view = response["view"]
        attachments = {attachment.filename for attachment in response["attachments"]}
        galleries = [
            item.media.url.removeprefix("attachment://")
            for gallery in view.children[0].children
            if isinstance(gallery, discord.ui.MediaGallery)
            for item in gallery.items
        ]
        self.assertEqual(set(galleries), attachments)
        self.assertEqual(galleries[0], "contest_setup_header.png")
        self.assertEqual(galleries[-1], "contest_setup_footer.png")
        assert_footer_dividers(self, view)
        view.to_components()
        view.stop()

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
