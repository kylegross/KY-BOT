"""Shared rule marker artwork, wrapping, accessible text and Discord budgets."""

import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from ky_bot.verification.model import defaults
from ky_bot.verification.panels import render_panel
from ky_bot.verification.rules_art import BODY_FONT, rules_images


class RulesArtworkTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_markers_use_branded_lettering_and_body_uses_ordinary_font(self):
        from ky_bot.verification import rules_art

        with (
            patch.object(rules_art, "text_mask", wraps=rules_art.text_mask) as marker,
            patch.object(rules_art, "text_image", wraps=rules_art.text_image) as body,
        ):
            rules_images(["Keep it respectful."], "numbered", "")
        self.assertEqual(marker.call_args.args[0], "1.")
        self.assertEqual(marker.call_args.kwargs["role"], "display")
        self.assertTrue(body.call_args_list)
        self.assertTrue(all(call.args[2] == BODY_FONT for call in body.call_args_list))
        self.assertIn("NotoSans-Regular.ttf", BODY_FONT)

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
        self.assertEqual(len(images), 1)
        for raw, description in images:
            self.assertLessEqual(len(description), 1024)
            image = Image.open(io.BytesIO(raw))
            self.assertLess(image.height, 4096)
        images = rules_images(["W" * 1000], "custom", "*" * 30)
        self.assertEqual(images[0][1], "W" * 1000)
        self.assertGreater(Image.open(io.BytesIO(images[0][0])).height, 300)

    async def test_journey_defaults_follow_mode_and_keep_custom_wording(self):
        from ky_bot.verification.model import design, panel_defaults

        config = defaults() | dict(require_staff=False, channel=20)
        config["published_panels"]["journey"] = panel_defaults("journey")
        spec = design(config, "journey")
        self.assertEqual(spec["button_label"], "Read the rules")
        self.assertNotIn("verify", str(spec["appearance"]["sections"]).lower())
        self.assertNotIn("staff", str(spec["appearance"]["sections"]).lower())
        self.assertNotIn("ticket", str(spec["appearance"]["sections"]).lower())
        view, files = render_panel(
            "journey", config, SimpleNamespace(id=1, name="Example"), preview=True
        )
        try:
            file = next(f for f in files if f.filename.startswith("verification_journey_steps_"))
            self.assertIn("1 · Read the rules", file.description)
            self.assertIn("2 · Make yourself at home", file.description)
            self.assertNotIn("3 ·", file.description)
            self.assertLessEqual(view.total_children_count, 40)
            self.assertLessEqual(len(files), 10)
        finally:
            view.stop()
            for file in files:
                file.close()
        config["require_staff"] = True
        self.assertIn("Staff approval", str(design(config, "journey")))
        config["published_panels"]["journey"]["appearance"]["sections"][0]["body"] = (
            "My custom welcome"
        )
        config["require_staff"] = False
        self.assertEqual(
            design(config, "journey")["appearance"]["sections"][0]["body"], "My custom welcome"
        )

    async def test_rules_keep_one_text_column_and_consistent_row_spacing_after_nine(self):
        from ky_bot.verification import rules_art

        with patch.object(rules_art, "text_image", wraps=rules_art.text_image) as body:
            images = rules_images([f"Rule {i}" for i in range(1, 13)], "numbered", "")
        self.assertEqual(len(images), 1)
        self.assertEqual(len(body.call_args_list), 12)
        self.assertEqual(body.call_args_list[-1].args[0], "Rule 12")
        self.assertEqual(Image.open(io.BytesIO(images[0][0])).height, 12 + 12 * 70 + 2)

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

    async def test_default_journey_and_entry_wording_follow_all_check_combinations(self):
        from ky_bot.verification.model import design

        config = defaults()
        for staff, rules, expected in (
            (True, True, "Read rules & verify"),
            (True, False, "Request entry"),
            (False, True, "Read the rules"),
            (False, False, "Enter the server"),
            (True, True, "Read rules & verify"),
        ):
            config.update(require_staff=staff, require_rules=rules)
            journey = design(config, "journey")
            entry = design(config, "welcome")
            self.assertEqual(journey["button_label"], expected)
            text = str(journey["appearance"]["sections"])
            self.assertEqual("Staff approval" in text, staff)
            if not rules:
                self.assertNotIn("Read the rules", text)
                self.assertNotIn("Read rules", entry["button_label"])
            config["published_panels"]["journey"] = journey
            config["published_panels"]["welcome"] = entry
