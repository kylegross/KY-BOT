import unittest
from unittest.mock import AsyncMock

import discord

from ky_bot.views.menu_strips import group_sections
from ky_bot.views.sections import section_dividers


class NavigationLayoutTests(unittest.IsolatedAsyncioTestCase):
    async def test_category_and_preview_boundaries_do_not_get_extra_rules(self):
        panel = discord.ui.Container()
        control = discord.ui.Section(
            "**SETUP**\nEdit settings.", accessory=discord.ui.Button(label="Edit")
        )
        category = discord.ui.MediaGallery(
            discord.MediaGalleryItem("attachment://ky_strip_review_enable.png")
        )
        preview = discord.ui.ActionRow(discord.ui.Button(label="Preview member welcome"))
        for item in (control, discord.ui.Separator(), category, discord.ui.Separator(), preview):
            panel.add_item(item)
        section_dividers(panel)
        section_dividers(panel)
        self.assertEqual(list(panel.children), [control, category, preview])

    async def test_back_button_moves_beside_its_description_with_rule_only_above(self):
        panel = discord.ui.Container(discord.ui.TextDisplay("Settings"))
        callback = AsyncMock()
        back = discord.ui.Button(label="Back")
        back.callback = callback
        panel.add_item(discord.ui.TextDisplay("**EDITOR**\nReturn to the editor."))
        panel.add_item(discord.ui.ActionRow(back))
        panel.add_item(discord.ui.Separator())
        footer = discord.ui.MediaGallery(
            discord.MediaGalleryItem("attachment://ky_footer_test.png")
        )
        panel.add_item(footer)
        section_dividers(panel)
        section_dividers(panel)
        children = list(panel.children)
        navigation = children[-2]
        self.assertIsInstance(navigation, discord.ui.Section)
        self.assertIs(navigation.accessory, back)
        self.assertIn("Return to the editor.", navigation.children[0].content)
        self.assertIsInstance(children[-3], discord.ui.Separator)
        self.assertTrue(children[-3].visible)
        self.assertIs(children[-1], footer)
        self.assertEqual(sum(isinstance(item, discord.ui.Separator) for item in children), 1)
        await back.callback("interaction")
        callback.assert_awaited_once_with("interaction")

    async def test_shared_main_menu_second_page_uses_previous_page_without_home(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        from ky_bot.admin_functions.settings_view import SettingsView

        view = SettingsView(7, 1, Mock(), panel_manager=SimpleNamespace())
        view.show_section("overview", home_page=2)
        labels = [
            item.label for item in view.walk_children() if isinstance(item, discord.ui.Button)
        ]
        self.assertIn("Previous page", labels)
        self.assertIn("Refresh", labels)
        self.assertNotIn("Home", labels)
        self.assertNotIn("Return to the main Command Center.", str(view.to_components()))
        view.stop()

    async def test_saved_embeds_is_plain_bold_navigation_with_one_regular_divider(self):
        panel = discord.ui.Container()
        panel.add_item(
            discord.ui.Section(
                "**DRAFT NAME**\nExample", accessory=discord.ui.Button(label="Rename")
            )
        )
        saved = discord.ui.Section(
            "**SAVED EMBEDS**\nYour drafts are saved automatically.",
            accessory=discord.ui.Button(label="All embeds"),
        )
        saved.accessory.callback = AsyncMock()
        panel.add_item(saved)
        group_sections(panel, "custom_embeds")
        section_dividers(panel)
        children = list(panel.children)
        self.assertEqual(saved.children[0].content.split("\n")[0], "**SAVED EMBEDS**")
        divider = children[children.index(saved) - 1]
        self.assertIsInstance(divider, discord.ui.Separator)
        self.assertTrue(divider.visible)
        self.assertEqual(divider.spacing, discord.SeparatorSpacing.small)
        self.assertFalse(
            any(
                isinstance(child, discord.ui.MediaGallery)
                and any(
                    item.media.url.endswith("ky_strip_saved_embeds.png") for item in child.items
                )
                for child in children
            )
        )
        await saved.accessory.callback("interaction")
        saved.accessory.callback.assert_awaited_once_with("interaction")

    async def test_grouped_button_rows_have_one_gap_without_extra_components(self):
        panel = discord.ui.Container()
        panel.add_item(
            discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://ky_strip_design.png"))
        )
        first = discord.ui.Section(
            "**IMAGES**\nHeader and footer.", accessory=discord.ui.Button(label="Manage")
        )
        second = discord.ui.Section(
            "**CONTENT**\nEdit text.", accessory=discord.ui.Button(label="Manage")
        )
        first.accessory.callback = AsyncMock()
        panel.add_item(first)
        panel.add_item(second)
        count = len(panel.children)
        section_dividers(panel)
        section_dividers(panel)
        self.assertEqual(len(panel.children), count)
        self.assertEqual(first.children[0].content.count("\n-# \u200b"), 1)
        self.assertFalse(second.children[0].content.endswith("\n-# \u200b"))
        await first.accessory.callback("interaction")
        first.accessory.callback.assert_awaited_once_with("interaction")

    async def test_nested_footer_keeps_back_and_removes_root_shortcut(self):
        for label in ("Back", "Back to Logs", "Back to Welcome", "Back to General"):
            for home_section in (True, False):
                panel = discord.ui.Container()
                back = discord.ui.Button(label=label)
                panel.add_item(discord.ui.Section("**BACK**\nReturn one level.", accessory=back))
                home = discord.ui.Button(label="Home")
                panel.add_item(
                    discord.ui.Section("**COMMAND CENTER**\nReturn home.", accessory=home)
                    if home_section
                    else discord.ui.ActionRow(home)
                )
                section_dividers(panel)
                buttons = [
                    item for item in panel.walk_children() if isinstance(item, discord.ui.Button)
                ]
                self.assertEqual(buttons, [back])
                self.assertNotIn("COMMAND CENTER", str(panel.to_component_dict()))

    async def test_every_dropdown_type_stays_adjacent_to_its_description(self):
        pickers = (
            discord.ui.Select(options=[discord.SelectOption(label="Example")]),
            discord.ui.ChannelSelect(),
            discord.ui.RoleSelect(),
            discord.ui.UserSelect(),
            discord.ui.MentionableSelect(),
        )
        for picker in pickers:
            with self.subTest(picker=type(picker).__name__):
                panel = discord.ui.Container()
                description = discord.ui.TextDisplay("**DESTINATION**\nChoose a channel.")
                row = discord.ui.ActionRow(picker)
                panel.add_item(description)
                panel.add_item(
                    discord.ui.Separator(visible=False, spacing=discord.SeparatorSpacing.large)
                )
                panel.add_item(row)
                section_dividers(panel)
                self.assertEqual(list(panel.children), [description, row])

    async def test_home_keeps_right_hand_accessory_and_a_plain_bold_label(self):
        panel = discord.ui.Container()
        panel.add_item(discord.ui.TextDisplay("Menu settings."))
        home = discord.ui.Button(label="Home")
        panel.add_item(discord.ui.ActionRow(home))
        section_dividers(panel)
        children = list(panel.children)
        self.assertIsInstance(children[-1], discord.ui.Section)
        self.assertIs(children[-1].accessory, home)
        self.assertEqual(
            children[-1].children[0].content,
            "**COMMAND CENTER**\n-# Return to the main Command Center.",
        )
        self.assertIsInstance(children[-2], discord.ui.Separator)
        self.assertTrue(children[-2].visible)

    async def test_return_section_keeps_the_same_alignment_as_home(self):
        for label in ("Back", "Back to Logs", "Close"):
            with self.subTest(label=label):
                panel = discord.ui.Container(discord.ui.TextDisplay("Menu settings."))
                button = discord.ui.Button(label=label)
                row = discord.ui.Section("**NAVIGATION**\nReturn to your menu.", accessory=button)
                panel.add_item(row)
                section_dividers(panel)
                self.assertIs(panel.children[-1], row)
                self.assertIs(row.accessory, button)
                self.assertEqual(row.children[0].content, "**NAVIGATION**\n-# Return to your menu.")
                self.assertEqual(panel.children[-2].spacing, discord.SeparatorSpacing.small)

    async def test_footer_artwork_stays_below_navigation(self):
        panel = discord.ui.Container()
        panel.add_item(discord.ui.TextDisplay("Menu settings."))
        footer = discord.ui.MediaGallery(
            discord.MediaGalleryItem("attachment://ky_settings_footer.png")
        )
        panel.add_item(footer)
        panel.add_item(discord.ui.ActionRow(discord.ui.Button(label="Home")))
        section_dividers(panel)
        self.assertIs(panel.children[-1], footer)
        self.assertIsInstance(panel.children[-2], discord.ui.Section)
        self.assertEqual(panel.children[-2].accessory.label, "Home")

    async def test_grouped_selectors_have_a_gap_between_blocks_not_inside_their_labels(self):
        panel = discord.ui.Container()
        panel.add_item(
            discord.ui.MediaGallery(discord.MediaGalleryItem("attachment://ky_strip_design.png"))
        )
        first = discord.ui.TextDisplay("**FIRST ROLE**\nChoose role one.")
        second = discord.ui.TextDisplay("**SECOND ROLE**\nChoose role two.")
        panel.add_item(first)
        panel.add_item(discord.ui.ActionRow(discord.ui.RoleSelect()))
        panel.add_item(second)
        panel.add_item(discord.ui.ActionRow(discord.ui.RoleSelect()))
        count = panel._total_count
        section_dividers(panel)
        section_dividers(panel)
        self.assertEqual(panel._total_count, count)
        self.assertEqual(first.content, "**FIRST ROLE**\nChoose role one.")
        self.assertEqual(second.content, "-# \u200b\n**SECOND ROLE**\nChoose role two.")

    async def test_refresh_only_and_return_labels_have_one_visible_footer_rule(self):
        for label in ("Refresh", "Home", "Return to home", "Main menu", "Back", "Back to editing"):
            for spacer in (False, True):
                panel = discord.ui.Container()
                panel.add_item(discord.ui.TextDisplay("Menu settings."))
                if spacer:
                    panel.add_item(discord.ui.Separator(visible=False))
                panel.add_item(discord.ui.ActionRow(discord.ui.Button(label=label)))
                section_dividers(panel)
                section_dividers(panel)
                dividers = [
                    item for item in panel.children if isinstance(item, discord.ui.Separator)
                ]
                self.assertEqual(len(dividers), 1, label)
                self.assertTrue(dividers[0].visible, label)
                self.assertEqual(dividers[0].spacing, discord.SeparatorSpacing.small)

    async def test_mixed_footer_controls_share_one_divider(self):
        panel = discord.ui.Container()
        panel.add_item(discord.ui.TextDisplay("Menu settings."))
        panel.add_item(
            discord.ui.ActionRow(
                discord.ui.Button(label="Back"), discord.ui.Button(label="Refresh")
            )
        )
        section_dividers(panel)
        self.assertEqual(sum(isinstance(item, discord.ui.Separator) for item in panel.children), 1)

    async def test_refresh_feature_row_is_not_moved_into_footer_navigation(self):
        from ky_bot.views.sections import navigation_item

        item = discord.ui.Section(
            "**SAVED EMBEDS**\nReload the saved embed list.",
            accessory=discord.ui.Button(label="Refresh"),
        )
        self.assertFalse(navigation_item(item))
        self.assertTrue(navigation_item(discord.ui.ActionRow(discord.ui.Button(label="Refresh"))))

    async def test_root_settings_and_every_settings_submenu_keep_footer_divider(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        from navigation_audit import assert_footer_dividers

        from ky_bot.admin_functions.settings_service import SETTINGS_TITLES
        from ky_bot.admin_functions.settings_view import SettingsView

        for shared in (False, True):
            view = SettingsView(7, 1, Mock())
            if shared:
                view.panel_manager = SimpleNamespace()
            for page in SETTINGS_TITLES:
                for picker in (False, True):
                    with self.subTest(page=page, picker=picker, shared=shared):
                        view.show_section(page, picker=picker, notice="Saved.")
                        assert_footer_dividers(self, view)
                        self.assertLessEqual(view.total_children_count, 40)
            view.stop()

    async def test_independently_built_checklist_controls_have_a_close_divider(self):
        from types import SimpleNamespace

        from navigation_audit import assert_footer_dividers

        from ky_bot.checklists.task_actions import TaskActions

        service = SimpleNamespace(
            store=SimpleNamespace(board=lambda _: {"style": "silver_neon"}, subtasks=lambda _: [])
        )
        view = TaskActions(
            service,
            {
                "id": 1,
                "channel": 10,
                "title": "Example",
                "done": False,
                "category_id": None,
                "revision": 0,
            },
        )
        assert_footer_dividers(self, view)
        self.assertLessEqual(view.total_children_count, 40)
        view.stop()

    async def test_descriptions_use_consistent_small_text_and_compact_row_spacing(self):
        for branded in (False, True):
            panel = discord.ui.Container()
            if branded:
                panel.add_item(
                    discord.ui.MediaGallery(
                        discord.MediaGalleryItem("attachment://ky_strip_design.png")
                    )
                )
            first = discord.ui.Section(
                "**FIRST**\nNormal description.", accessory=discord.ui.Button(label="Edit")
            )
            second = discord.ui.Section(
                "**SECOND**\n-# Existing small description.",
                accessory=discord.ui.Button(label="Manage"),
            )
            panel.add_item(first)
            panel.add_item(second)
            section_dividers(panel)
            section_dividers(panel)
            self.assertIn("\n-# Normal description.", first.children[0].content)
            self.assertIn("\n-# Existing small description.", second.children[0].content)
            self.assertEqual(first.children[0].content.count("\n-# \u200b"), 1)
            self.assertNotIn("-# -#", str(panel.to_component_dict()))
            self.assertFalse(any(isinstance(item, discord.ui.Separator) for item in panel.children))
