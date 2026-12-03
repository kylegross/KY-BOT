import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import discord
from PIL import Image

from ky_bot.design.submenu_headers import apply_submenu_header, breadcrumb
from ky_bot.design.typography import divided_title_mask


class SubmenuHeaderTests(unittest.TestCase):
    def menu(self, module, **values):
        view = type("Menu", (), {"__module__": "ky_bot." + module})()
        view.__dict__.update(values)
        return view

    def test_nested_screens_use_their_parent_and_child_names(self):
        examples = (
            ("roles.views", {"page": "panel"}, ("SELF-ASSIGN ROLES", "ROLE MENU")),
            (
                "custom_embeds.views",
                {
                    "strip_menu": "custom_embeds:formatting",
                    "session": SimpleNamespace(creating=True),
                },
                ("CREATE CUSTOM EMBED", "FORMATTING"),
            ),
            ("advice.menus", {"page": "header_artwork"}, ("APPEARANCE", "HEADER IMAGE")),
            (
                "admin_functions.settings_view",
                {"section": "welcome_design"},
                ("WELCOME EXPERIENCE", "WELCOME IMAGE DESIGN"),
            ),
        )
        for module, values, expected in examples:
            with self.subTest(module=module):
                self.assertEqual(breadcrumb(self.menu(module, **values)), expected)

    def test_public_panels_and_root_command_center_are_not_given_submenu_titles(self):
        self.assertIsNone(breadcrumb(self.menu("views.help")))
        self.assertIsNone(
            breadcrumb(self.menu("admin_functions.settings_view", section="overview"))
        )

    def test_banner_replacement_keeps_the_introduction_below_it(self):
        source = Image.new("RGBA", (160, 300), "red")
        source.paste("green", (0, 280, 160, 300))
        image = io.BytesIO()
        source.save(image, "PNG")
        image.seek(0)
        replacement = io.BytesIO()
        Image.new("RGBA", (160, 280), "blue").save(replacement, "PNG")
        attachments = [discord.File(image, filename="advice_header.png")]
        try:
            with patch(
                "ky_bot.design.submenu_headers.header_bytes", return_value=replacement.getvalue()
            ):
                apply_submenu_header(self.menu("advice.menus", page="header_artwork"), attachments)
            with Image.open(attachments[0].fp) as result:
                self.assertEqual(result.size, (160, 300))
                self.assertEqual(result.getpixel((80, 100)), (0, 0, 255, 255))
                self.assertEqual(result.getpixel((80, 290)), (0, 128, 0, 255))
        finally:
            attachments[0].close()

    def test_lily_orientation_does_not_rotate_the_lettering(self):
        divider = Image.new("L", (2, 4))
        divider.putpixel((0, 0), 255)
        divider.putpixel((1, 1), 180)
        with patch("ky_bot.design.typography.text_mask", return_value=Image.new("L", (4, 10), 255)):
            result = divided_title_mask(
                "PARENT 𖥸 CHILD", divider, size=10, min_size=10, max_width=100
            )
        expected = divider.transpose(Image.Transpose.ROTATE_180).resize(
            (5, 10), Image.Resampling.LANCZOS
        )
        self.assertEqual(result.crop((8, 0, 13, 10)).tobytes(), expected.tobytes())
