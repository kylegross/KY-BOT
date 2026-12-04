"""Project shared dashboard styling into ticket fields used by both interfaces."""

import copy
import hashlib
import json

from ky_bot.design.collection import COLOURS
from ky_bot.design.embed_styling import resolve, validate

TARGETS = {
    "overall": "Overall palette",
    "header": "Header artwork",
    "footer": "Footer artwork",
    "headerText": "Header lettering",
    "footerArtworkText": "Footer lettering",
    "body": "Centered description",
    "sections": "Default topic headings",
    "before": "Main section before the buttons",
    "after": "Main section after the buttons",
    **{
        f"ticket_{side}_{index}": f"Additional {side} section {index + 1}"
        for side in ("before", "after")
        for index in range(3)
    },
    "before_lines": "Main before-section lines",
    "after_lines": "Main after-section lines",
    **{
        f"ticket_{side}_{index}_lines": f"Additional {side} section {index + 1} lines"
        for side in ("before", "after")
        for index in range(3)
    },
    "lines": "Decorative lines",
    "accent": "Message accent",
}


def fingerprint(value):
    fields = {
        key: item
        for key, item in value.items()
        if key == "color"
        or ("_color" in key and key != "saved_colors")
        or "_finish" in key
        or "_palette" in key
        or key in {"before_sections", "after_sections"}
    }
    for side in ("before", "after"):
        key = side + "_sections"
        if key in fields:
            fields[key] = [
                {
                    k: item
                    for k, item in block.items()
                    if k in {"id", "color", "finish", "line_color"}
                }
                for block in fields[key]
            ]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def active(value):
    if value.get("styling") and value.get("styling_baseline") == fingerprint(value):
        return validate(value["styling"])
    return None


def seed(value, *, topic=False):
    if (style := active(value)) is not None:
        return style
    finish = value.get("heading_finish") if topic else value.get("header_finish")
    finish = finish or "dark_silver"
    style = dict(
        version=2,
        overall=dict(mode=finish, palette=None),
        overrides={},
        saved={},
        colors=value.get("saved_colors", {}),
    )
    mapping = (
        {
            "title": ("heading_finish", "heading_color", None),
            "lines": (None, "heading_line_color", None),
        }
        if topic
        else {
            "header": ("header_finish", None, "header_palette"),
            "footer": ("footer_finish", None, "footer_palette"),
            "headerText": (None, "header_text_color", None),
            "footerArtworkText": (None, "footer_text_color", None),
            "accent": (None, "color", None),
            **{side: (side + "_finish", side + "_color", None) for side in ("before", "after")},
        }
    )
    for target, (finish_key, color_key, palette_key) in mapping.items():
        custom = value.get(palette_key) if palette_key else None
        color = value.get(color_key) if color_key else None
        preset = value.get(finish_key) if finish_key else None
        if custom:
            entry = dict(mode="custom", palette=custom)
        elif color:
            if target == "accent" and color.removeprefix("#").upper() == COLOURS[finish][1:]:
                continue
            entry = dict(mode="solid", palette={"base": "#" + color.removeprefix("#")})
        elif preset and preset != finish:
            entry = dict(mode=preset, palette=None)
        else:
            continue
        style["overrides"][target] = entry
    if not topic:
        for side in ("before", "after"):
            if value.get(side + "_line_color"):
                style["overrides"][side + "_lines"] = dict(
                    mode="solid", palette={"base": value[side + "_line_color"]}
                )
            for index, block in enumerate(value.get(side + "_sections", [])):
                if block.get("color"):
                    style["overrides"][f"ticket_{side}_{index}"] = dict(
                        mode="solid", palette={"base": "#" + block["color"].removeprefix("#")}
                    )
                elif block.get("finish"):
                    style["overrides"][f"ticket_{side}_{index}"] = dict(
                        mode=block["finish"], palette=None
                    )
                if block.get("line_color"):
                    style["overrides"][f"ticket_{side}_{index}_lines"] = dict(
                        mode="solid", palette={"base": block["line_color"]}
                    )
    return validate(style)


def apply(value, style, *, topic=False):
    style = validate(style)
    if not style:
        return value
    value = copy.deepcopy(value)
    value["styling"] = style
    # Keep the older Command Center color library within its existing 25-color limit.
    value["saved_colors"] = dict(list(style["colors"].items())[:25])
    if topic:
        value["heading_finish"], _, color = resolve(style, "title")
        value["heading_color"] = color.removeprefix("#")
        value["heading_line_color"] = resolve(style, "lines")[2]
    else:

        def line(target):
            override = style["overrides"].get(target)
            return resolve(
                style, target if override and override["mode"] != "inherit" else "lines"
            )[2]

        for kind in ("header", "footer"):
            value[kind + "_finish"], value[kind + "_palette"], _ = resolve(style, kind)
        value["header_text_color"] = resolve(style, "headerText")[2]
        value["footer_text_color"] = resolve(style, "footerArtworkText")[2]
        value["color"] = resolve(style, "accent")[2].removeprefix("#")
        for side in ("before", "after"):
            finish, _, color = resolve(style, side)
            value[side + "_finish"], value[side + "_color"] = finish, color.removeprefix("#")
            value[side + "_line_color"] = line(side + "_lines")
            for index, block in enumerate(value.get(side + "_sections", [])):
                finish, _, color = resolve(style, f"ticket_{side}_{index}")
                block.update(
                    finish=finish,
                    color=color.removeprefix("#"),
                    line_color=line(f"ticket_{side}_{index}_lines"),
                )
    value["styling_baseline"] = fingerprint(value)
    return value
