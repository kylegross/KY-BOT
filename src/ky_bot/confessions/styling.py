"""Shared palette editing projected into the existing anonymous-panel fields."""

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
    "sections": "Category headings",
    "lines": "Decorative lines",
    "accent": "Message accent",
    "body": "Centered description",
}


def fingerprint(config):
    fields = {
        key: value
        for key, value in config.items()
        if key
        in {
            "color",
            "artwork_finish",
            "header_artwork_finish",
            "footer_artwork_finish",
            "header_palette",
            "footer_palette",
            "header_text_color",
            "footer_text_color",
            "text_finish",
            "text_color",
            "line_color",
            "section_styles",
        }
    }
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def active(config):
    return (
        validate(config["styling"])
        if config.get("styling") and (config.get("styling_baseline") == fingerprint(config))
        else None
    )


def seed(config):
    if (style := active(config)) is not None:
        return style
    finish = config.get("artwork_finish", "silver_neon")
    style = dict(
        version=2,
        overall=dict(mode=finish, palette=None),
        overrides={},
        saved={},
        colors=config.get("saved_colors", {}),
    )
    for target, preset, custom, color in (
        ("header", config.get("header_artwork_finish"), config.get("header_palette"), None),
        ("footer", config.get("footer_artwork_finish"), config.get("footer_palette"), None),
        ("headerText", None, None, config.get("header_text_color")),
        ("footerArtworkText", None, None, config.get("footer_text_color")),
        ("sections", config.get("text_finish"), None, config.get("text_color")),
        ("lines", None, None, config.get("line_color")),
        ("accent", None, None, config.get("color")),
    ):
        if custom:
            entry = dict(mode="custom", palette=custom)
        elif color:
            if color.removeprefix("#").upper() == COLOURS[finish].removeprefix("#"):
                continue
            entry = dict(mode="solid", palette={"base": "#" + color.removeprefix("#")})
        elif preset and preset != finish:
            entry = dict(mode=preset, palette=None)
        else:
            continue
        style["overrides"][target] = entry
    for index, block in config.get("section_styles", {}).items():
        target = "advice_section_" + index
        style["overrides"][target] = dict(
            mode="solid" if block.get("text_color") else block["text_finish"],
            palette={"base": block["text_color"]} if block.get("text_color") else None,
        )
        if block.get("line_color"):
            style["overrides"][target + "_lines"] = dict(
                mode="solid", palette={"base": block["line_color"]}
            )
    return validate(style)


def apply(config, style):
    result = copy.deepcopy(config)
    style = validate(style)
    for kind in ("header", "footer"):
        result[kind + "_artwork_finish"], result[kind + "_palette"], _ = resolve(style, kind)
    result["header_text_color"] = resolve(style, "headerText")[2]
    result["footer_text_color"] = resolve(style, "footerArtworkText")[2]
    result["text_finish"], _, result["text_color"] = resolve(style, "sections")
    result["line_color"] = resolve(style, "lines")[2]
    result["color"] = resolve(style, "accent")[2].removeprefix("#")
    result["saved_colors"] = dict(list(style["colors"].items())[:25])
    if "section_styles" in result:
        result["section_styles"] = {}
        for index in range(len(result["sections"])):
            target = "advice_section_" + str(index)
            if target in style["overrides"] or target + "_lines" in style["overrides"]:
                finish, _, color = resolve(
                    style, target if target in style["overrides"] else "sections"
                )
                result["section_styles"][str(index)] = dict(
                    text_finish=finish,
                    text_color=color,
                    line_color=resolve(
                        style,
                        target + "_lines" if target + "_lines" in style["overrides"] else "lines",
                    )[2],
                )
    result["styling"] = style
    result["styling_baseline"] = fingerprint(result)
    return result
