"""Common presentation for appearance controls, preserving each editor's stored values."""

import discord

from .collection import COLOURS, FINISHES

TEXT_STYLES = {
    "bold": "Bold",
    "italic": "Italic",
    "bold_italic": "Bold italic",
    "underline": "Underline",
    "strike": "Strikethrough",
    "spoiler": "Spoiler",
    "heading": "Heading",
    "quote": "Quote",
    "code": "Monospace",
    "special": "Special lettering · 𝙆𝙔 𝘽𝙊𝙏",
}
FIELD_STYLES = {
    "plain": "Plain text",
    "large": "Large heading",
    "decorative": "KY BOT heading",
    **TEXT_STYLES,
}


def color_field_label(key, original):
    """Use consistent HEX field labels without changing color inheritance."""
    hint = original.casefold()
    if "hex" not in hint and "#rrggbb" not in hint:
        return original
    label = {
        "text_color": "Text color",
        "line_color": "Line color",
        "header_text_color": "Header text",
        "footer_text_color": "Footer text",
        "heading_color": "Text color",
        "heading_line_color": "Line color",
        "color": "Highlight color"
        if any(word in hint for word in ("highlight", "accent", "embed"))
        else "Color",
    }.get(key)
    if label is None:
        return original
    label += " · #RRGGBB"
    if "blank" in hint:
        inheritance = hint.partition("blank")[2]
        fallback = next(
            (word for word in ("artwork", "default", "text") if word in inheritance), "preset"
        )
        label += f" (blank = {fallback})"
    return label


def normalize_appearance_controls(panel):
    """Apply one vocabulary and preset order to existing native editor controls.

    Editors retain their callbacks, selected values, defaults and save boundaries.
    In particular, named server palettes and arbitrary role/channel options must
    never be mistaken for built-in appearance presets.
    """
    context = ""
    for child in panel.children:
        if isinstance(child, discord.ui.TextDisplay):
            context = child.content.casefold()
        elif isinstance(child, discord.ui.Section):
            context = " ".join(text.content for text in child.children).casefold()
        controls = (
            child.children
            if isinstance(child, discord.ui.ActionRow)
            else [child.accessory]
            if isinstance(child, discord.ui.Section)
            else []
        )
        for control in controls:
            if isinstance(control, discord.ui.Button):
                label = (control.label or "").casefold()
                if label in {"preset swatches", "view preset swatches"}:
                    control.label = "View color presets"
                elif "image" in context.split("\n", 1)[0]:
                    if label in {"upload header", "upload footer", "upload image"}:
                        control.label = "Upload image"
                    elif label == "remove":
                        control.label = "Remove image"
                continue
            if not isinstance(control, discord.ui.Select):
                continue
            style_options = [option for option in control.options if option.value in FIELD_STYLES]
            if len(style_options) >= 3:
                for option in style_options:
                    option.label = FIELD_STYLES[option.value]
            known = []
            for index, option in enumerate(control.options):
                key = (
                    option.value
                    if option.value in FINISHES
                    else next(
                        (
                            key
                            for key, value in COLOURS.items()
                            if value.lstrip("#").casefold() == option.value.lstrip("#").casefold()
                        ),
                        None,
                    )
                )
                if key is not None:
                    known.append((index, key, option))
            # A lone color-named role or user option is not an appearance picker.
            if len(known) < 2:
                continue
            hint = ((control.placeholder or "") + " " + context).casefold()
            if any(word in hint for word in ("rule", "line color", "line colour")):
                control.placeholder = "Choose a line color"
            elif any(word in hint for word in ("highlight color", "accent color")):
                control.placeholder = "Choose a highlight color"
            elif any(word in hint for word in ("image", "artwork", "metallic colors")):
                target = (
                    "header "
                    if "header" in hint and "footer" not in hint
                    else "footer "
                    if "footer" in hint and "header" not in hint
                    else ""
                )
                control.placeholder = f"Choose {target}image colors"
            elif any(
                word in hint for word in ("lettering", "heading", "text finish", "decorative")
            ):
                control.placeholder = "Choose a lettering finish"
            else:
                control.placeholder = "Choose a KY BOT finish"
            order = {key: index for index, key in enumerate(FINISHES)}
            ordered = sorted(known, key=lambda entry: order[entry[1]])
            options = list(control.options)
            for (slot, _, _), (_, key, option) in zip(known, ordered):
                option.label = FINISHES[key]
                option.description = COLOURS[key]
                options[slot] = option
            for option in options:
                if option.value == "__custom":
                    option.label = "Custom color…"
                elif option.value == "__custom_palette":
                    option.label = "Create custom colors…"
                elif option.value == "__swatches":
                    option.label = "View color presets"
                elif option.value == "match" and "Choose a line color" == control.placeholder:
                    option.label = "Match lettering"
            control.options = options
