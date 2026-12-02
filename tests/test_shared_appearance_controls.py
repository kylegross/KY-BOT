import unittest
from unittest.mock import AsyncMock

import discord

from ky_bot.design.collection import FINISHES
from ky_bot.design.controls import color_field_label, normalize_appearance_controls


class SharedAppearanceControlTests(unittest.IsolatedAsyncioTestCase):
    async def test_equivalent_hex_fields_share_labels_and_keep_blank_behavior(self):
        for original in ("Text hex (blank uses preset)", "Hex color (blank follows finish)"):
            self.assertEqual(
                color_field_label("text_color", original), "Text color · #RRGGBB (blank = preset)"
            )
        self.assertEqual(
            color_field_label("line_color", "Line hex (blank follows text)"),
            "Line color · #RRGGBB (blank = text)",
        )
        self.assertEqual(
            color_field_label("header_text_color", "Header hex (blank uses artwork)"),
            "Header text · #RRGGBB (blank = artwork)",
        )
        self.assertEqual(color_field_label("title", "Header image text"), "Header image text")

    async def test_finish_and_hex_pickers_keep_values_defaults_and_actions(self):
        for values in (
            ["gold", "silver_neon", "dark_silver", "red_iridescent"],
            ["#E8C47C", "#D6E2F3", "#BDC3CA", "#BC344F"],
            ["E8C47C", "D6E2F3", "BDC3CA", "BC344F"],
        ):
            with self.subTest(values=values):
                selected = values[0]
                options = [
                    discord.SelectOption(label=value, value=value, default=value == selected)
                    for value in values
                ]
                options += [discord.SelectOption(label="My palette", value="palette:My palette")]
                picker = discord.ui.Select(placeholder="Choose a heading finish", options=options)
                callback = AsyncMock()
                picker.callback = callback
                panel = discord.ui.Container(discord.ui.ActionRow(picker))
                normalize_appearance_controls(panel)
                self.assertEqual(picker.placeholder, "Choose a lettering finish")
                self.assertEqual(
                    [item.label for item in picker.options[:4]], list(FINISHES.values())
                )
                self.assertEqual({item.value for item in picker.options[:4]}, set(values))
                self.assertEqual(
                    next(item.value for item in picker.options if item.default), selected
                )
                self.assertEqual(picker.options[-1].label, "My palette")
                await picker.callback("interaction")
                callback.assert_awaited_once_with("interaction")

    async def test_line_and_image_selectors_share_terms_without_combining_targets(self):
        for heading, placeholder in (
            ("LETTERING RULE COLOR", "Choose a line color"),
            ("HEADER IMAGE COLORS", "Choose header image colors"),
            ("FOOTER IMAGE COLORS", "Choose footer image colors"),
        ):
            picker = discord.ui.Select(
                options=[discord.SelectOption(label=value, value=value) for value in FINISHES]
            )
            panel = discord.ui.Container(
                discord.ui.TextDisplay("**" + heading + "**"), discord.ui.ActionRow(picker)
            )
            normalize_appearance_controls(panel)
            self.assertEqual(picker.placeholder, placeholder)
            self.assertEqual(panel.children[0].content, "**" + heading + "**")

    async def test_other_selectors_and_named_palettes_are_unchanged(self):
        picker = discord.ui.Select(
            placeholder="Choose a role category",
            options=[
                discord.SelectOption(label="Gold members", value="1234"),
                discord.SelectOption(label="Silver members", value="5678"),
            ],
        )
        panel = discord.ui.Container(discord.ui.ActionRow(picker))
        before = picker.to_component_dict()
        normalize_appearance_controls(panel)
        self.assertEqual(picker.to_component_dict(), before)

    async def test_text_style_labels_keep_the_same_formatting_values(self):
        picker = discord.ui.Select(
            options=[
                discord.SelectOption(label="Normal", value="plain"),
                discord.SelectOption(label="Special heading", value="decorative", default=True),
                discord.SelectOption(label="Heavy", value="bold"),
            ]
        )
        panel = discord.ui.Container(discord.ui.ActionRow(picker))
        normalize_appearance_controls(panel)
        self.assertEqual(
            [item.label for item in picker.options],
            [
                "Plain text",
                "KY BOT heading",
                "Bold",
            ],
        )
        self.assertEqual([item.value for item in picker.options], ["plain", "decorative", "bold"])
        self.assertTrue(picker.options[1].default)

    async def test_image_action_wording_does_not_change_unrelated_removal_actions(self):
        for title, expected in (("REMOVE IMAGE", "Remove image"), ("REMOVE SECTION", "Remove")):
            control = discord.ui.Button(label="Remove")
            panel = discord.ui.Container(
                discord.ui.Section(
                    "**" + title + "**\nImages can be added elsewhere.", accessory=control
                )
            )
            normalize_appearance_controls(panel)
            self.assertEqual(control.label, expected)
