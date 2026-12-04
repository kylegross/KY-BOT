"""One shared color editor, with inheritance and optional element overrides."""

import io
import json
from functools import lru_cache
from html import escape

from ky_bot.design.collection import COLOURS, FINISHES
from ky_bot.design.embed_styling import TARGETS, validate


@lru_cache(maxsize=256)
def lettering(text):
    from ky_bot.design.footers import text_ink
    from ky_bot.design.typography import text_mask

    image = text_ink(
        text_mask(text.upper(), role="display", size=40, min_size=16, max_width=1600),
        "silver_neon",
        "#D6E2F3",
    )
    stream = io.BytesIO()
    image.save(stream, "PNG")
    return stream.getvalue()


async def save_palettes(bot, guild, style):
    """Keep named metallic palettes available to the existing in-server editors."""
    if not style:
        return
    repository = getattr(getattr(bot, "server_settings", None), "repository", None)
    if not repository or not hasattr(repository, "add_palette"):
        return
    from ky_bot.design.metallic import parse_palette

    existing = await repository.get_palettes(guild)
    for name, palette in validate(style)["saved"].items():
        known = next((key for key in existing if key.casefold() == name.casefold()), None)
        if known:
            if parse_palette(existing[known]) != parse_palette(palette):
                raise ValueError(f'The server already has a different palette named "{name}".')
        else:
            await repository.add_palette(guild, name, palette)
            existing[name] = palette
    if hasattr(repository, "get_colors") and hasattr(repository, "save_colors"):
        revision, colors = await repository.get_colors(guild)
        merged = colors | validate(style)["colors"]
        if colors != merged:
            await repository.save_colors(guild, merged, revision)


def initial(data, palettes=None):
    if data.get("styling"):
        value = validate(data["styling"])
    else:
        finish = data.get("text_finish", "dark_silver")
        value = dict(
            version=2,
            overall=dict(mode=finish, palette=None),
            overrides={},
            saved={},
            colors=data.get("saved_colors", {}),
        )
        for target, key in {
            "header": "header",
            "footer": "footer",
            "title": "text",
            "headerText": "header_text",
            "footerArtworkText": "footer_text",
            "lines": "line",
            "accent": "",
        }.items():
            palette = data.get(key + "_palette")
            color = data.get(key + "_color") if key else data.get("color")
            preset = data.get(key + "_finish")
            if palette:
                entry = dict(mode="custom", palette=palette)
            elif color:
                color = "#" + color.removeprefix("#")
                if color.upper() == COLOURS[finish].upper() and not preset:
                    continue
                entry = dict(mode="solid", palette={"base": color})
            elif preset and preset in FINISHES and preset != finish:
                entry = dict(mode=preset, palette=None)
            else:
                continue
            value["overrides"][target] = entry
    value["saved"] = (palettes or {}) | value["saved"]
    return value


def editor(data, name="styling", palettes=None, *, targets=None, legacy=False, solid_only=False):
    from .command_center import color_field

    choices = targets or TARGETS
    state = initial(data, palettes)
    options = "".join(f'<option value="{key}">{label}</option>' for key, label in choices.items())
    return (
        '<details class="setting styling-editor" data-styling-editor'
        + (' data-solid-only="true"' if solid_only else "")
        + (' data-legacy-colors="true"' if legacy else "")
        + '><summary><span>Colors &amp; Styling</span></summary><div class="styling-body">'
        '<p class="styling-help">Choose one palette for the whole design. '
        "Override an element only when you want it to look different.</p>"
        f'<input type="hidden" name="{escape(name)}" data-styling-state '
        f'value="{escape(json.dumps(state), quote=True)}">'
        "<label>Editing<select data-styling-target>" + options + "</select></label>"
        "<label>Palette source<select data-styling-mode></select></label>"
        '<p class="styling-help" data-styling-inheritance></p>'
        '<div class="styling-workspace" data-styling-workspace hidden>'
        '<div class="styling-swatches" data-styling-swatches>'
        + "".join(
            f'<button class="button" type="button" data-styling-swatch="{key}">'
            f"<i></i><span>{label}</span><small></small></button>"
            for key, label in (
                ("base", "Main"),
                ("highlight", "Highlight"),
                ("shadow", "Shadow"),
                ("accent", "Shimmer"),
            )
        )
        + '</div><div class="styling-picker">'
        + color_field("_styling_picker", "Selected color", "#BDC3CA", optional=True)
        + '<div class="setting-actions"><button class="button" type="button" '
        "data-styling-auto>Use automatic color</button></div></div></div>"
        '<div class="styling-palette-bar" role="img" aria-label="Current palette"></div>'
        '<details class="styling-library"><summary><span>Save or reuse colors</span></summary>'
        '<label>Name<input data-styling-name maxlength="40" '
        'placeholder="Name this color or palette"></label><div class="setting-actions">'
        '<button class="button" type="button" data-styling-save="color">'
        "Save selected color</button>"
        '<button class="button" type="button" data-styling-save="palette">Save palette</button>'
        '</div><p class="styling-help" data-styling-library-status role="status"></p></details>'
        '<p class="styling-help" data-styling-status aria-live="polite"></p></div></details>'
    )
