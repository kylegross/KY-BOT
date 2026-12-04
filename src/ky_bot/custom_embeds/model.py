"""Validated custom content and Discord-native rendering."""

import base64
import io
import re
import warnings

import discord
from PIL import Image, ImageOps, UnidentifiedImageError

from ky_bot.design.collection import COLOURS, FINISHES
from ky_bot.design.controls import FIELD_STYLES as FIELD_STYLES
from ky_bot.design.controls import TEXT_STYLES
from ky_bot.views.media import NoAltMediaGalleryItem

STYLES = TEXT_STYLES
MAX_SECTIONS = 5
PRESETS = {
    **{COLOURS[key][1:]: name for key, name in FINISHES.items()},
    "39DCCB": "Teal",
    "5865F2": "Indigo",
    "E989BA": "Rose",
    "57F287": "Green",
}


def defaults():
    return dict(
        name="Untitled embed",
        title="",
        title_style="large",
        body_style="plain",
        footer_style="plain",
        body="",
        footer_text="",
        color="BDC3CA",
        header=None,
        header_title="",
        header_text_color=None,
        footer_image_text="",
        footer_text_color=None,
        footer_finish="dark_silver",
        header_finish="dark_silver",
        header_palette=None,
        footer_palette=None,
        footer=None,
        channel=0,
        sticky_every=0,
        text_color=None,
        line_color=None,
        line_finish=None,
        line_layout=None,
        title_line_layout=None,
        body_line_layout=None,
        footer_line_layout=None,
        saved_colors={},
        text_finish="dark_silver",
        styling=None,
        header_frame=True,
        footer_frame=True,
        header_tint=False,
        footer_tint=False,
        dashboard_artwork=False,
        header_mode="custom",
        footer_mode="custom",
        footer_content="emblem",
        footer_icon=None,
        sections=[],
    )


def color(value):
    value = str(value).strip().removeprefix("#").upper()
    if not re.fullmatch(r"[0-9A-F]{6}", value):
        raise ValueError("Enter a six-digit color such as #39DCCB or #BDC3CA.")
    return value


def field_text(data, key):
    value = data[key]
    if not value:
        return ""
    style_key = {"footer_text": "footer_style"}.get(key, key + "_style")
    style = data.get(style_key, "large" if key == "title" else "plain")
    return value if style == "decorative" else styled(value, style)


def text_content(data):
    parts = []
    if data["title"]:
        parts.append(field_text(data, "title"))
    if data["body"]:
        parts.append(field_text(data, "body"))
    return "\n\n".join(parts)


def validate(data, *, publish=False):
    data = defaults() | data
    from ky_bot.design.embed_styling import validate as validate_styling

    data["styling"] = validate_styling(data["styling"])
    for key in ("header_frame", "footer_frame", "header_tint", "footer_tint"):
        if type(data[key]) is not bool:
            raise ValueError("Use the artwork switches to change frames and tinting.")
    limits = {
        "name": 64,
        "title": 200,
        "body": 3500,
        "footer_text": 200,
        "header_title": 80,
        "footer_image_text": 80,
    }
    for key, maximum in limits.items():
        if not isinstance(data[key], str) or len(data[key]) > maximum:
            raise ValueError(f"{key.replace('_', ' ').title()} must be under {maximum} characters.")
    data["name"] = data["name"].strip()
    if not data["name"]:
        raise ValueError("Give this saved embed a name.")
    if "\n" in data["title"]:
        raise ValueError("Keep the title on one line; use the message for multiple lines.")
    for key in ("title_style", "body_style", "footer_style"):
        if data[key] not in FIELD_STYLES:
            raise ValueError("Choose a valid text style.")
    from ky_bot.design.menu_design import FINISHES
    from ky_bot.design.text_colour import text_colour

    if data["header_finish"] not in FINISHES:
        raise ValueError("Choose a valid header finish.")
    if data["header_title"]:
        heading_text(data["header_title"])
    if data["footer_image_text"]:
        heading_text(data["footer_image_text"])
    from ky_bot.design.metallic import parse_palette

    data["header_palette"] = parse_palette(data.get("header_palette"))
    data["footer_palette"] = parse_palette(data.get("footer_palette"))
    data["text_color"] = text_colour(data["text_color"])
    data["line_color"] = text_colour(data["line_color"])
    if data["line_finish"] not in (None, "off", *FINISHES):
        raise ValueError("Choose a valid heading line finish.")
    from ky_bot.design.typography import HEADING_LAYOUTS

    for key in ("line_layout", "title_line_layout", "body_line_layout", "footer_line_layout"):
        if data[key] is not None and data[key] not in HEADING_LAYOUTS:
            raise ValueError("Choose a valid KY BOT lettering layout.")
    from ky_bot.design.saved_colors import validate_colors

    data["saved_colors"] = validate_colors(data["saved_colors"])
    data["header_text_color"] = text_colour(data["header_text_color"])
    data["footer_text_color"] = text_colour(data["footer_text_color"])
    if data["footer_finish"] not in FINISHES:
        raise ValueError("Choose a valid footer color preset.")
    if data["text_finish"] not in FINISHES:
        raise ValueError("Choose a decorative text finish.")
    for key, style_key in (
        ("title", "title_style"),
        ("body", "body_style"),
        ("footer_text", "footer_style"),
    ):
        if data[style_key] == "decorative" and data[key]:
            heading_text(data[key])
    sections = data["sections"]
    if not isinstance(sections, list) or len(sections) > MAX_SECTIONS:
        raise ValueError(f"Use up to {MAX_SECTIONS} sections per embed.")
    data["sections"] = []
    for section in sections:
        if not isinstance(section, dict):
            raise ValueError("Each section needs a heading and message.")
        heading = section.get("heading", "")
        body = section.get("body", "")
        heading_text(heading)
        if not isinstance(body, str) or len(body) > 1500:
            raise ValueError("Keep each section message under 1,500 characters.")
        entry = dict(heading=heading, body=body)
        if (layout := section.get("line_layout")) is not None:
            if layout not in HEADING_LAYOUTS:
                raise ValueError("Choose a valid section lettering layout.")
            entry["line_layout"] = layout
        data["sections"].append(entry)
    data["color"] = color(data["color"])
    if type(data["channel"]) is not int or data["channel"] < 0:
        raise ValueError("Choose a destination channel.")
    every = data["sticky_every"]
    if type(every) is not int or not 0 <= every <= 10000:
        raise ValueError("Use 0 for no sticky, or a message count from 1 to 10,000.")
    section_length = sum(len(s["heading"]) + len(s["body"]) + 4 for s in data["sections"])
    if len(text_content(data)) + len(field_text(data, "footer_text")) + section_length + 3 > 4000:
        raise ValueError("Keep the complete embed under 4,000 characters.")
    if publish:
        if not data["channel"]:
            raise ValueError("Choose a destination channel first.")
        if not data["sections"] and not any(
            data[k] and str(data[k]).strip()
            for k in ("title", "body", "footer_text", "header", "footer")
        ):
            raise ValueError("Add some text or an image before previewing or publishing.")
    return data


def heading_text(value):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 80
        or any(ord(c) < 32 for c in value)
    ):
        raise ValueError("Use a single-line decorative heading with 1–80 characters.")


def styled(text, style):
    if not text.strip():
        raise ValueError("Enter some text to format.")
    if style == "plain":
        return text
    if style == "large":
        return "\n".join("# " + line for line in text.splitlines())
    if style == "special":
        mapping = {ord(chr(65 + i)): chr(0x1D63C + i) for i in range(26)}
        mapping.update({ord(chr(97 + i)): chr(0x1D656 + i) for i in range(26)})
        return text.translate(mapping)
    wrappers = {
        "bold": "**",
        "italic": "*",
        "bold_italic": "***",
        "underline": "__",
        "strike": "~~",
        "spoiler": "||",
        "code": "`",
    }
    if style in wrappers:
        marker = wrappers[style]
        return marker + text + marker
    if style in {"heading", "quote"}:
        prefix = "## " if style == "heading" else "> "
        return "\n".join(prefix + line for line in text.splitlines())
    raise ValueError("Choose a formatting style.")


def image_upload(raw):
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("Upload an image under 8 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as source:
                if source.width * source.height > 24000000:
                    raise ValueError("Use an image under 24 megapixels.")
                image = ImageOps.exif_transpose(source).convert("RGBA")
                image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
                out = io.BytesIO()
                image.save(out, format="PNG", optimize=True)
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise ValueError("Upload a valid PNG, JPEG, GIF or WebP image.") from None
    result = out.getvalue()
    if len(result) > 4 * 1024 * 1024:
        raise ValueError("The image is too large after processing; use a smaller image.")
    return base64.b64encode(result).decode("ascii")


def render(data, *, prepared=False):
    from ky_bot.design.collection import COLOURS
    from ky_bot.design.menu_design import FINISHES

    data = validate(data)
    from ky_bot.design.embed_styling import appearance, resolve
    from ky_bot.design.metallic import using_palette

    if not prepared:
        data = appearance(data)
        if data["dashboard_artwork"]:
            from ky_bot.roles.panels import prepare_artwork

            prepare_artwork(data, data)
            prepared = True
    line_color = data["line_color"] or COLOURS.get(data["line_finish"])
    view = discord.ui.LayoutView(timeout=None)
    panel = discord.ui.Container(accent_colour=int(data["color"], 16))
    attachments = []
    for key in ("header", "footer"):
        if key == "footer":

            def decorative(text, name, layout=None, target="sections"):
                from ky_bot.checklists.artwork import title_image

                finish, palette, color = (
                    resolve(data["styling"], target)
                    if data["styling"]
                    else (data["text_finish"], None, data["text_color"])
                )
                with using_palette(palette):
                    image = title_image(
                        text,
                        finish,
                        color,
                        line_color=line_color,
                        show_line=data["line_finish"] != "off",
                        line_width=2 if line_color else 1,
                        shimmer=True,
                        layout=layout or data["line_layout"],
                    )
                attachments.append(discord.File(io.BytesIO(image), filename=name, description=""))
                panel.add_item(
                    discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://" + name))
                )

            # Keep the original combined text block for existing drafts.
            if "decorative" not in (data["title_style"], data["body_style"]):
                content = text_content(data)
                if content:
                    panel.add_item(discord.ui.TextDisplay(content))
            else:
                for field in ("title", "body"):
                    if data[field]:
                        if data[field + "_style"] == "decorative":
                            decorative(
                                data[field],
                                "custom_" + field + ".png",
                                data[field + "_line_layout"],
                                field,
                            )
                        else:
                            panel.add_item(discord.ui.TextDisplay(field_text(data, field)))
            for index, section in enumerate(data["sections"]):
                layout = section.get("line_layout") or data["line_layout"]
                if layout == "text" or (layout is None and data["line_finish"] == "off"):
                    panel.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.large))
                decorative(section["heading"], f"custom_section_{index}.png", layout)
                if section["body"].strip():
                    panel.add_item(discord.ui.TextDisplay(section["body"]))
            if data["footer_text"]:
                if data["footer_style"] == "decorative":
                    decorative(
                        data["footer_text"],
                        "custom_footer_text.png",
                        data["footer_line_layout"],
                        "footerText",
                    )
                else:
                    prefix = "-# " if data["footer_style"] == "plain" else ""
                    panel.add_item(discord.ui.TextDisplay(prefix + field_text(data, "footer_text")))
        if data[key]:
            name = "custom_" + key + ".png"
            raw = base64.b64decode(data[key])
            if data.get(key + "_palette") and not prepared:
                from .artwork import custom_image

                # Rebuild palette artwork with the current metallic renderer, even
                # when a saved embed still contains PNGs from an earlier finish.
                raw = base64.b64decode(custom_image(key, data[key + "_palette"]))
            text = data["header_title"] if key == "header" else data["footer_image_text"]
            if text:
                from ky_bot.design.image_text import add_image_text
                from ky_bot.design.metallic import using_palette

                if key == "footer":
                    from .artwork import footer_text_background, standard_image

                    generated = bool(data.get("footer_palette")) or any(
                        data["footer"] == standard_image("footer", finish) for finish in FINISHES
                    )
                    if generated:
                        raw = footer_text_background(
                            data["footer_finish"], data.get("footer_palette")
                        )
                text_finish = data[key + "_finish"]
                text_palette = data.get(key + "_palette")
                if data["styling"]:
                    target = "headerText" if key == "header" else "footerArtworkText"
                    text_finish, text_palette, _ = resolve(data["styling"], target)
                with using_palette(text_palette):
                    raw = add_image_text(raw, text, key, text_finish, data[key + "_text_color"])
            attachments.append(discord.File(io.BytesIO(raw), filename=name, description=""))
            panel.add_item(discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://" + name)))
    if not panel.children:
        panel.add_item(discord.ui.TextDisplay("Add text or an image to this draft."))
    view.add_item(panel)
    return view, attachments
