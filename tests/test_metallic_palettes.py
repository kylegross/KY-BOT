import base64
import io
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from PIL import Image

from ky_bot.admin_functions.settings_repository import open_settings
from ky_bot.custom_embeds.artwork import custom_image
from ky_bot.custom_embeds.model import defaults as embed_defaults
from ky_bot.custom_embeds.model import validate as validate_embed
from ky_bot.design.menu_design import default_profile, render_menu
from ky_bot.design.metallic import (
    active_palette,
    parse_palette,
    resolved_palette,
    tint,
    using_palette,
)
from ky_bot.design.palette_editor import NamePalette, PaletteReview, load_palettes, named_palettes
from ky_bot.tickets.artwork import public_files
from ky_bot.tickets.presentation import published_layout
from ky_bot.tickets.store import defaults, new_panel


class MetallicPaletteTests(unittest.IsolatedAsyncioTestCase):
    async def test_confirm_names_palette_in_server_library_before_applying_it(self):
        async with open_settings(Path(":memory:")) as repo:
            interaction = SimpleNamespace(
                guild_id=1,
                user=SimpleNamespace(id=42),
                client=SimpleNamespace(server_settings=SimpleNamespace(repository=repo)),
                response=SimpleNamespace(send_modal=AsyncMock()),
            )
            palette = parse_palette({"base": "#D74B8A", "shadow": "#401529"})
            commit = AsyncMock()
            view = PaletteReview(palette, [], commit, AsyncMock(return_value=True), reuse=True)
            await view.use(interaction)
            modal = interaction.response.send_modal.await_args.args[0]
            self.assertIsInstance(modal, NamePalette)
            commit.assert_not_awaited()
            modal.name._value = "Rose Quartz"
            await modal.on_submit(interaction)
            commit.assert_awaited_once_with(interaction, palette)
            stored = await load_palettes(interaction)
            self.assertEqual(stored, {"Rose Quartz": palette})
            self.assertEqual(await repo.get_palettes(2), {})
            option, stored_palette = named_palettes(stored, palette)["palette:Rose Quartz"]
            self.assertTrue(option.default)
            self.assertEqual(stored_palette, palette)
            with self.assertRaises(ValueError):
                await repo.add_palette(1, "rose quartz", palette)
            modal.stop()

    def test_hex_validation_derived_colors_and_custom_overrides(self):
        raw = parse_palette({"base": "7b2cbf"})
        self.assertEqual(raw["base"], "#7B2CBF")
        palette = resolved_palette(raw)
        self.assertEqual(palette["base"], (123, 44, 191))
        self.assertLess(sum(palette["shadow"]), sum(palette["base"]))
        self.assertGreater(sum(palette["highlight"]), sum(palette["base"]))
        self.assertNotEqual(palette["accent"], palette["base"])
        self.assertEqual(
            resolved_palette({"base": "123456", "highlight": "ABCDEF"})["highlight"],
            (171, 205, 239),
        )
        for value in ({"base": "red"}, {"base": "#123"}, {"base": "123456", "shadow": "oops"}):
            with self.assertRaises(ValueError):
                parse_palette(value)

    def test_standard_presets_retain_framed_graphic_pixels(self):
        # Capture all four standard finishes with the even matte frame.
        # Omit dynamic title text so this check does not depend on installed fonts.
        import hashlib

        expected = {
            "gold": (
                "89911a5cfe4b481d24058cc9e695a080293419f25ec08e49b66001a565de1174",
                "849605d63cd1a9f83ca1d206ad79b5995fa06cd14bf2a40d68a6b521cd2b55a6",
            ),
            "dark_silver": (
                "504b1e649cf5cf2d7c6552fea2a6cf391907064681adb2cb5776eaf7754f3e5f",
                "7a11ddd713d6a23cbfbc13aa950643550429c1e748f705a4b36f84ada4ad474f",
            ),
            "silver_neon": (
                "d6016a0863c8b6610d8f2d20ec0527ddc91ff6b776c9c1af04999f7165d3cf27",
                "498e4c6bf215d5219c51b658b173646798c832ae5bfd493ba5cf9598c2fc0176",
            ),
            "red_iridescent": (
                "3c1de90c7d0e5cce4ea86d254110d7c4d38722f5c5d0947e1778c1136b0f2327",
                "4f8e00ace946b77ac7cb0f70c41ca16970f108956f71fa36e2533a95aa6839f3",
            ),
        }
        for style, original in expected.items():
            images = render_menu(default_profile("tickets") | dict(style=style), None)
            actual = tuple(
                hashlib.sha256(Image.open(io.BytesIO(raw)).convert("RGBA").tobytes()).hexdigest()
                for raw in images
            )
            self.assertEqual(actual, original)

    def test_header_footer_palettes_are_independent_and_keep_detail(self):
        profile = default_profile("tickets")
        original = render_menu(profile, "CUSTOM COLORS")
        header = render_menu(profile | dict(header_palette={"base": "7B2CBF"}), "CUSTOM COLORS")
        footer = render_menu(profile | dict(footer_palette={"base": "39DCCB"}), "CUSTOM COLORS")
        self.assertNotEqual(header[0], original[0])
        self.assertEqual(header[1], original[1])
        self.assertEqual(footer[0], original[0])
        self.assertNotEqual(footer[1], original[1])
        image = Image.open(io.BytesIO(header[0])).convert("RGB")
        self.assertGreater(len(image.getcolors(image.width * image.height)), 1000)

    def test_alpha_context_cleanup_and_parallel_renders(self):
        source = Image.new("RGBA", (12, 4))
        source.putdata([(n * 5, n * 5, n * 5, n * 5) for n in range(48)])
        with using_palette({"base": "7B2CBF"}):
            recolored = tint(source)
            self.assertEqual(source.getchannel("A").tobytes(), recolored.getchannel("A").tobytes())
        self.assertIsNone(active_palette())
        with self.assertRaises(RuntimeError):
            with using_palette({"base": "39DCCB"}):
                raise RuntimeError()
        self.assertIsNone(active_palette())

        def render(color):
            return render_menu(
                default_profile("tickets") | dict(header_palette={"base": color}), "PARALLEL"
            )[0]

        render_menu(default_profile("tickets"), "PREWARM")
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(render, ["FF0000", "0000FF"]))
        self.assertNotEqual(results[0], results[1])
        self.assertIsNone(active_palette())

    def test_uploaded_footer_icon_keeps_its_own_pixels(self):
        icon = Image.new("RGBA", (80, 80))
        icon.paste("#FF7F00", (10, 10, 70, 70))
        stream = io.BytesIO()
        icon.save(stream, format="PNG")
        profile = default_profile("tickets") | dict(
            footer_icon=base64.b64encode(stream.getvalue()).decode(),
            footer_palette={"base": "7B2CBF"},
        )
        footer = Image.open(io.BytesIO(render_menu(profile, "TEST")[1])).convert("RGB")
        self.assertEqual(footer.getpixel((800, 75)), (255, 127, 0))

    def test_ticket_palette_snapshots_and_custom_embed_images(self):
        config = defaults()
        config["panels"]["a" * 32] = new_panel("TEST")
        panel = config["panels"]["a" * 32]
        panel["header_palette"] = parse_palette({"base": "7B2CBF"})
        snapshot = published_layout(config, "a" * 32)
        panel["header_palette"]["base"] = "#FF0000"
        self.assertEqual(snapshot["panel"]["header_palette"]["base"], "#7B2CBF")
        files = public_files(panel)
        try:
            self.assertEqual(len(files), 2)
        finally:
            for file in files:
                file.close()
        data = embed_defaults() | dict(
            header=custom_image("header", {"base": "7B2CBF"}), header_palette={"base": "7B2CBF"}
        )
        validated = validate_embed(data)
        self.assertEqual(validated["header_palette"]["base"], "#7B2CBF")

    async def test_preview_does_not_save_until_explicit_use_and_discard_never_saves(self):
        commit = AsyncMock()
        allowed = AsyncMock(return_value=True)
        view = PaletteReview(parse_palette({"base": "7B2CBF"}), [], commit, allowed)
        commit.assert_not_awaited()
        event = SimpleNamespace(response=SimpleNamespace(edit_message=AsyncMock()))
        await view.discard(event)
        commit.assert_not_awaited()
        view = PaletteReview(parse_palette({"base": "39DCCB"}), [], commit, allowed)
        await view.use(event)
        self.assertEqual(commit.await_args.args[1]["base"], "#39DCCB")

    async def test_ticket_color_modal_previews_before_saving_and_keeps_other_part(self):
        from ky_bot.tickets.views import Admin

        config = defaults()
        config["panels"]["a" * 32] = new_panel("Color test")
        cog = SimpleNamespace(store=SimpleNamespace(configure=AsyncMock()), admin=AsyncMock())
        parent = SimpleNamespace(
            panel_manager=None, guild_id=1, interaction_check=AsyncMock(return_value=True)
        )
        menu = Admin(cog, parent, "revision", config, page="art_header", selected="a" * 32)
        launch = next(
            c for c in menu.walk_children() if getattr(c, "label", None) == "Custom colors"
        )
        event = SimpleNamespace(
            response=SimpleNamespace(
                send_modal=AsyncMock(), defer=AsyncMock(), is_done=lambda: True
            ),
            edit_original_response=AsyncMock(),
        )
        await launch.callback(event)
        modal = event.response.send_modal.await_args.args[0]
        modal.fields["base"]._value = "#7B2CBF"
        await modal.on_submit(event)
        cog.store.configure.assert_not_awaited()
        review = event.edit_original_response.await_args.kwargs["view"]
        await review.use(event)
        saved = cog.store.configure.await_args.args[2]["panels"]["a" * 32]
        self.assertEqual(saved["header_palette"]["base"], "#7B2CBF")
        self.assertIsNone(saved["footer_palette"])
        menu.stop()

    async def test_design_editor_header_and_footer_custom_controls_keep_parts_separate(self):
        from unittest.mock import Mock, patch

        from ky_bot.design.editor import DesignSession, Editor

        event = SimpleNamespace(
            user=SimpleNamespace(id=50),
            guild_id=1,
            guild=SimpleNamespace(),
            client=SimpleNamespace(),
            permissions=SimpleNamespace(administrator=True),
            response=SimpleNamespace(send_modal=AsyncMock(), defer=AsyncMock()),
            edit_original_response=AsyncMock(),
        )
        session = DesignSession(event, Mock(), None, {})
        await session.select(["settings:general"])
        menu = Editor(session, "finish")
        for part in ("header", "footer"):
            section = next(
                c
                for c in menu.walk_children()
                if hasattr(c, "children")
                and any(
                    getattr(t, "content", "").startswith("**CUSTOM " + part.upper() + " COLORS**")
                    for t in c.children
                )
            )
            await section.accessory.callback(event)
            modal = event.response.send_modal.await_args.args[0]
            modal.fields["base"]._value = "#168C91"
            await modal.on_submit(event)
            self.assertIsNone(session.drafts["settings:general"].get(part + "_palette"))
            review = event.edit_original_response.await_args.kwargs["view"]
            with patch.object(session, "show", new=AsyncMock()):
                await review.use(event)
            self.assertEqual(
                session.drafts["settings:general"][part + "_palette"]["base"], "#168C91"
            )
        menu.stop()

    def test_confession_custom_palette_changes_only_selected_standard_banner(self):
        from ky_bot.confessions.cards import uploads
        from ky_bot.confessions.store import (
            defaults as confession_defaults,
        )
        from ky_bot.confessions.store import (
            validate as validate_confession,
        )

        config = confession_defaults()
        originals = uploads(config)
        try:
            baseline = {f.filename: f.fp.read() for f in originals}
        finally:
            for file in originals:
                file.close()
        config["header_palette"] = parse_palette({"base": "7B2CBF"})
        validate_confession(config)
        files = uploads(config)
        try:
            rendered = {f.filename: f.fp.read() for f in files}
        finally:
            for file in files:
                file.close()
        self.assertNotEqual(rendered["confession_header.png"], baseline["confession_header.png"])
        self.assertEqual(rendered["confession_footer.png"], baseline["confession_footer.png"])

    def test_polished_reflections_have_depth_without_brightening_dark_backgrounds(self):
        source = Image.new("RGBA", (128, 128), (155, 155, 155, 255))
        with using_palette({"base": "7B2CBF"}):
            polished = tint(source).convert("RGB")
            background = tint(Image.new("RGBA", (128, 128), (25, 25, 25, 255)))
        reflection = sum(polished.getpixel((64, 34)))
        lowlight = sum(polished.getpixel((64, 59)))
        self.assertGreater(reflection - lowlight, 100)
        self.assertTrue(
            all(low == high and high < 25 for low, high in background.convert("RGB").getextrema())
        )
        with using_palette({"base": "7B2CBF", "accent": "00CCFF"}):
            blue_reflection = tint(source)
        with using_palette({"base": "7B2CBF", "accent": "FF4477"}):
            pink_reflection = tint(source)
        self.assertNotEqual(blue_reflection.tobytes(), pink_reflection.tobytes())

    async def test_saved_custom_embed_rebuilds_palette_graphics_with_current_finish(self):
        from ky_bot.custom_embeds.artwork import standard_image
        from ky_bot.custom_embeds.model import render

        palette = parse_palette({"base": "7B2CBF"})
        data = embed_defaults() | dict(
            header=standard_image("header", "dark_silver"), header_palette=palette
        )
        view, files = render(data)
        try:
            header = next(file for file in files if file.filename == "custom_header.png")
            self.assertEqual(header.fp.read(), base64.b64decode(custom_image("header", palette)))
        finally:
            for file in files:
                file.close()
            view.stop()
