"""Use the command center's exact heading typography for checklist sections."""

import io

from PIL import Image, ImageColor, ImageDraw, ImageOps

from ky_bot.design.collection import floral_background
from ky_bot.design.footers import centered_overlay, read_upload, rectangular_frame, text_ink
from ky_bot.design.headers import render_header
from ky_bot.design.typography import (
    SECTION_HEADING_LEFT,
    section_heading_mask,
    section_rule,
    text_mask,
)


def png(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def title_image(
    title,
    style,
    text_color=None,
    line_color=None,
    *,
    shimmer=False,
    show_line=True,
    line_width=1,
    layout=None,
):
    from ky_bot.design.typography import TypographyError, UnsupportedCharacterError

    text = title.upper()
    while True:
        try:
            mask = section_heading_mask(text)
            break
        except UnsupportedCharacterError:
            raise
        except TypographyError:
            if len(text) <= 4:
                raise
            text = text.rstrip("…")[:-1] + "…"
    mask = ImageOps.contain(mask, (960, mask.height), Image.Resampling.LANCZOS)
    if shimmer:
        from ky_bot.design.image_text import metallic_ink

        ink = metallic_ink(mask, style, text_color)
    else:
        ink = text_ink(mask, style, text_color)
    label = Image.new("RGBA", (1120, mask.height + 32))
    if layout == "centered":
        from ky_bot.design.collection import COLOURS
        from ky_bot.design.text_colour import text_colour

        x = (label.width - mask.width) // 2
        label.alpha_composite(ink, (x, 16))
        color = ImageColor.getrgb(text_colour(line_color or text_color) or COLOURS[style])
        middle = label.height // 2
        pen = ImageDraw.Draw(label)
        for start, end in ((8, x - 24), (x + mask.width + 24, label.width - 9)):
            pen.line((start, middle, end, middle), fill=color + (120,), width=line_width)
        return png(label)
    label.alpha_composite(ink, (SECTION_HEADING_LEFT, 16))
    if layout == "trailing" or (layout is None and show_line):
        section_rule(
            label,
            SECTION_HEADING_LEFT + mask.width,
            style,
            line_color or text_color,
            width=line_width,
        )
    return png(label)


def board_artwork(board, categories, tasks=None):
    style, height = board["style"], board["height"]
    background = board["header_background"] or png(floral_background(style, (1600, height)))
    result = {
        "checklist_header.png": render_header(
            background, style, framed=True, height=height, title=board["name"]
        )
    }
    size = (1600, 150)
    footer = (
        ImageOps.fit(read_upload(board["footer_background"]), size, Image.Resampling.LANCZOS)
        if board["footer_background"]
        else floral_background(style, size)
    )
    text_color = board.get("_menu_profile", {}).get("text_color")
    if board["footer_text"]:
        mask = text_mask(board["footer_text"], role="display", size=52, min_size=24, max_width=1000)
        ink = text_ink(mask, style, text_color)
        footer.alpha_composite(ink, ((size[0] - mask.width) // 2, (size[1] - mask.height) // 2))
    elif board["footer_icon"]:
        icon = ImageOps.contain(
            read_upload(board["footer_icon"], icon=True), (85, 85), Image.Resampling.LANCZOS
        )
        footer.alpha_composite(icon, ((size[0] - icon.width) // 2, (size[1] - icon.height) // 2))
    else:
        footer.alpha_composite(centered_overlay(style, size))
    footer.alpha_composite(rectangular_frame(style, size, matte=True))
    result["checklist_footer.png"] = png(footer)
    if board.get("_menu_profile"):
        from ky_bot.design.menu_design import render_menu
        from ky_bot.design.menu_introductions import introduction_band
        from ky_bot.design.typography import font_file

        result["checklist_header.png"], result["checklist_footer.png"] = render_menu(
            board["_menu_profile"], board["name"]
        )
        result["checklist_introduction.png"] = png(
            introduction_band(
                "checklist_setup",
                1600,
                str(font_file("body")),
                font_size=44,
                text="Type a message in this channel to add a task. "
                "Use Manage to edit or complete it.",
            )
        )
    visible_names = None
    if tasks is not None:
        from ky_bot.checklists.board import page_entries

        entries, _, _ = page_entries(board, tasks, categories)
        visible_names = {name or "Uncategorized" for name, _, _ in entries}
    if visible_names is None or "Uncategorized" in visible_names:
        from ky_bot.design.metallic import using_palette

        with using_palette(board.get("_menu_profile", {}).get("text_palette")):
            result["category_none.png"] = title_image(
                "UNCATEGORIZED", style, text_color, board.get("_menu_profile", {}).get("line_color")
            )
    for category in categories:
        if visible_names is not None and category["name"] not in visible_names:
            continue
        from ky_bot.design.metallic import using_palette

        with using_palette(board.get("_menu_profile", {}).get("text_palette")):
            result[f"category_{category['id']}.png"] = title_image(
                category["name"],
                style,
                text_color,
                board.get("_menu_profile", {}).get("line_color"),
            )
    return result
