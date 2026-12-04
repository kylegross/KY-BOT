"""Shared rule marker artwork, wrapping, accessible text and Discord budgets."""

import io
import unittest
from types import SimpleNamespace

from PIL import Image

from ky_bot.verification.model import defaults
from ky_bot.verification.panels import render_panel
from ky_bot.verification.rules_art import rules_images


class RulesArtworkTests(unittest.IsolatedAsyncioTestCase):
    async def test_every_marker_format_uses_one_shared_rules_renderer(self):
        for style, marker in (
            ("numbered", "1."),
            ("bullets", "•"),
            ("arrows", "→"),
            ("dashes", "—"),
            ("custom", "✦"),
        ):
            with self.subTest(style=style):
                config = defaults() | dict(
                    rules_list=["Be kind.", "Respect privacy."],
                    rules_list_style=style,
                    rules_marker="✦",
                )
                view, files = render_panel("rules", config, SimpleNamespace(id=1, name="Example"))
                try:
                    file = next(f for f in files if f.filename == "verification_rules_0.png")
                    self.assertTrue(file.description.startswith(marker + " Be kind."))
                    self.assertIn("Respect privacy.", file.description)
                    self.assertIn(
                        "attachment://verification_rules_0.png", str(view.to_components())
                    )
                    self.assertLessEqual(view.total_children_count, 40)
                    self.assertLessEqual(len(files), 10)
                    image = Image.open(file.fp)
                    self.assertEqual(image.width, 1600)
                    self.assertGreater(image.height, 100)
                    self.assertIsNotNone(image.getchannel("A").getbbox())
                finally:
                    view.stop()
                    for file in files:
                        file.close()

    async def test_maximum_rule_count_and_long_words_keep_all_text_within_limits(self):
        rules = [f"Rule {index}: protect everyone's privacy." for index in range(50)]
        images = rules_images(rules, "numbered", "")
        descriptions = "\n".join(description for _, description in images)
        self.assertIn("50. Rule 49", descriptions)
        self.assertLessEqual(len(images), 4)
        for raw, description in images:
            self.assertLessEqual(len(description), 1024)
            image = Image.open(io.BytesIO(raw))
            self.assertLess(image.height, 4096)
        images = rules_images(["W" * 1000], "custom", "*" * 30)
        self.assertEqual(images[0][1], "W" * 1000)
        self.assertGreater(Image.open(io.BytesIO(images[0][0])).height, 300)

    async def test_plain_lists_remain_native_text(self):
        config = defaults() | dict(
            rules_list=["Be kind", "Respect privacy"], rules_list_style="plain"
        )
        view, files = render_panel("rules", config, SimpleNamespace(id=1, name="Example"))
        try:
            self.assertIn("Be kind", str(view.to_components()))
            self.assertFalse(any(f.filename.startswith("verification_rules_") for f in files))
        finally:
            view.stop()
            for file in files:
                file.close()
