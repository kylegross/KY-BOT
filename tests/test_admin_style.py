import unittest
from unittest.mock import AsyncMock

import discord

from ky_bot.views.admin_style import normalize_navigation, style_admin_menu
from ky_bot.views.media import NoAltMediaGalleryItem


class AdminStyleTests(unittest.IsolatedAsyncioTestCase):
    async def test_navigation_keeps_callbacks_and_standardizes_destinations(self):
        for original, label, description in (
            ("Return to main menu", "Home", "Return to the main Command Center."),
            ("Back to General", "Back", "Return to the previous menu."),
        ):
            with self.subTest(original=original):
                callback = AsyncMock()
                control = discord.ui.Button(label=original)
                control.callback = callback
                panel = discord.ui.Container(discord.ui.Section("Old wording", accessory=control))
                normalize_navigation(panel)
                self.assertEqual(control.label, label)
                self.assertIn(description, panel.children[0].children[0].content)
                await control.callback("interaction")
                callback.assert_awaited_once_with("interaction")

    async def test_paging_is_distinct_from_parent_navigation(self):
        previous = discord.ui.Button(label="Previous", disabled=True)
        following = discord.ui.Button(label="Next")
        panel = discord.ui.Container(discord.ui.ActionRow(previous, following))
        normalize_navigation(panel)
        self.assertEqual([previous.label, following.label], ["Previous page", "Next page"])
        self.assertTrue(previous.disabled)

    async def test_styling_preserves_category_art_and_adds_one_footer(self):
        art = discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://ky_strip_roles.png"))
        panel = discord.ui.Container(art)
        view = discord.ui.LayoutView()
        view.add_item(panel)
        attachments = []
        try:
            style_admin_menu(view, attachments)
            style_admin_menu(view, attachments)
            self.assertIs(panel.children[0], art)
            self.assertEqual(len(attachments), 1)
            self.assertEqual(len(panel.children), 2)
            self.assertIn("footer", panel.children[-1].items[0].media.url)
            self.assertLessEqual(view.total_children_count, 40)
            view.to_components()
        finally:
            for attachment in attachments:
                attachment.close()
            view.stop()

    async def test_existing_feature_footer_is_kept(self):
        footer = discord.ui.MediaGallery(
            NoAltMediaGalleryItem("attachment://ky_footer_create_embed.png")
        )
        view = discord.ui.LayoutView()
        panel = discord.ui.Container(footer)
        view.add_item(panel)
        attachments = []
        style_admin_menu(view, attachments)
        self.assertEqual(attachments, [])
        self.assertEqual(list(panel.children), [footer])
        view.stop()
