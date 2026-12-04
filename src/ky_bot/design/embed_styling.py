"""Validated, inherited dashboard palettes shared by all embed-based features."""

import copy
import json

from .collection import COLOURS, FINISHES
from .metallic import parse_palette

TARGETS = {
    "overall": "Overall palette",
    "header": "Header artwork",
    "footer": "Footer artwork",
    "headerText": "Header lettering",
    "footerArtworkText": "Footer artwork lettering",
    "title": "Main title lettering",
    "body": "Message lettering",
    "sections": "Custom section headings",
    "footerText": "Footer text lettering",
    "lines": "Decorative lines",
    "accent": "Message accent",
}


def validate(value):
    if not value:
        return None
    if isinstance(value, str):
        if len(value) > 24000:
            raise ValueError("Keep the styling library under 24,000 characters.")
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            raise ValueError("Reload the color editor before saving.") from None
    if not isinstance(value, dict) or value.get("version") != 2:
        raise ValueError("Reload the color editor before saving.")
    value = copy.deepcopy(value)
    saved = value.get("saved", {})
    colors = value.get("colors", {})
    from .saved_colors import validate_colors

    colors = validate_colors(colors, limit=100)
    if not isinstance(saved, dict) or len(saved) > 25:
        raise ValueError("Save up to 25 metallic palettes.")
    for name, palette in saved.items():
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
            raise ValueError("Use palette names of 1–40 characters.")
        saved[name] = parse_palette(palette)
        if saved[name] is None:
            raise ValueError("A saved palette needs a main color.")

    def entry(item, *, overall=False):
        if not isinstance(item, dict):
            raise ValueError("Choose a valid color source.")
        mode = item.get("mode", "inherit")
        if not isinstance(mode, str):
            raise ValueError("Choose a valid color source.")
        allowed = {*FINISHES, "custom", "solid"} | ({"inherit"} if not overall else set())
        allowed |= {"saved:" + name for name in saved} | {"color:" + name for name in colors}
        if mode not in allowed:
            raise ValueError("Choose an available finish, color, or saved palette.")
        palette = parse_palette(item.get("palette")) if mode in {"custom", "solid"} else None
        if mode in {"custom", "solid"} and palette is None:
            raise ValueError("Choose a main color for this palette.")
        return dict(mode=mode, palette=palette)

    overrides = value.get("overrides", {})
    allowed_targets = (TARGETS.keys() - {"overall"}) | {"standings", "winner"}
    allowed_targets |= {"before", "after"} | {
        f"ticket_{side}_{index}" for side in ("before", "after") for index in range(3)
    }
    allowed_targets |= {"before_lines", "after_lines"} | {
        f"ticket_{side}_{index}_lines" for side in ("before", "after") for index in range(3)
    }
    allowed_targets |= {
        f"advice_section_{index}{suffix}" for index in range(4) for suffix in ("", "_lines")
    }
    if not isinstance(overrides, dict) or set(overrides) - allowed_targets:
        raise ValueError("Choose an available styling element.")
    return dict(
        version=2,
        overall=entry(value.get("overall"), overall=True),
        overrides={key: entry(item) for key, item in overrides.items()},
        saved=saved,
        colors=colors,
    )


def resolve(style, target="overall"):
    item = style["overall"] if target == "overall" else style["overrides"].get(target)
    if not item or item["mode"] == "inherit":
        return resolve(style)
    mode = item["mode"]
    if mode in FINISHES:
        return mode, None, COLOURS[mode]
    if mode.startswith("saved:"):
        palette = style["saved"][mode[6:]]
    elif mode.startswith("color:"):
        palette = dict.fromkeys(
            ("base", "highlight", "shadow", "accent"), style["colors"][mode[6:]]
        )
    else:
        palette = item["palette"]
        if mode == "solid":
            palette = dict.fromkeys(("base", "highlight", "shadow", "accent"), palette["base"])
    return "dark_silver", palette, palette["base"]


def appearance(data):
    """Project inherited colors into legacy fields for existing renderers."""
    if not data.get("styling"):
        return data
    result = copy.deepcopy(data)
    style = validate(data["styling"])
    for kind in ("header", "footer"):
        finish, palette, _ = resolve(style, kind)
        result[kind + "_finish"] = finish
        result[kind + "_palette"] = palette
    result["header_text_color"] = resolve(style, "headerText")[2]
    result["footer_text_color"] = resolve(style, "footerArtworkText")[2]
    result["text_finish"], _, result["text_color"] = resolve(style, "title")
    finish, _, result["line_color"] = resolve(style, "lines")
    result["line_finish"] = "off" if data.get("line_finish") == "off" else finish
    result["color"] = resolve(style, "accent")[2].removeprefix("#")
    return result
