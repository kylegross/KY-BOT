"""The approved full-width appearance editor, composed from shared dashboard controls."""

import json
from html import escape

from . import ROOT
from .checklist_editor import actions, button, hidden, toggle
from .custom_embeds import field
from .menu_appearance import COLOR_TARGETS, colors
from .roles import select
from .styling import editor as styling_editor
from .ticket_editor import fold


def picker(name, label, options, value):
    choices = options.items() if isinstance(options, dict) else options
    return select(name, label, choices, value)


def menu_group(key):
    return (
        "checklists"
        if key.startswith("checklist")
        else "welcome"
        if key == "welcome_image"
        else "members"
        if key == "askdm"
        else "command"
    )


def source(part, profile):
    return (
        picker(
            part + "_source",
            "Image source",
            {"ky": "KY BOT floral artwork", "custom": "Upload a custom image"},
            "custom" if profile[part + "_background"] else "ky",
        )
        + f'<label data-appearance-upload="{part}">'
        + part.title()
        + " image · up to 8 MB"
        + f'<input type="file" name="image_{part}" '
        'accept="image/png,image/jpeg,image/webp">' + "</label>"
    )


async def editor(controller, guild, member, session, draft, data, source_token):
    from .menu_appearance import FEATURE

    selected, editing = data["selected"], data["editing"]
    profile = data["drafts"][editing]
    repository = controller.repository
    palettes = await repository.get_palettes(guild.id)
    _, saved_colors = await repository.get_colors(guild.id)
    style = colors(profile, palettes, saved_colors)
    base = ROOT + f"manage/{guild.id}/{FEATURE}"
    options = {key: label for key, label in session.targets.items()}
    welcome = selected == ["welcome_image"]
    chips = "".join(
        f'<span class="appearance-chip">{escape(options[key])}'
        + f'<button class="button" type="submit" name="remove_target" value="{escape(key)}"'
        + (" disabled" if len(selected) == 1 else "")
        + f' aria-label="Remove {escape(options[key], quote=True)}">×</button></span>'
        for key in selected
    )
    selection = (
        picker(
            "_menu_group",
            "Menu group",
            {
                "command": "Command Center",
                "members": "Member panels",
                "checklists": "Checklists",
                "welcome": "Welcome image",
            },
            menu_group(editing),
        )
        + picker("target", "Menu to add", options, editing)
        + toggle("replace", "Replace selection (use for checklists or the welcome image)")
        + actions(button("Add / select menu", "select"))
        + '<div class="appearance-selection">'
        + chips
        + "</div>"
        + '<p class="settings-help">Edits apply only to the fields you change, across the selected '
        "menus. Checklists and the single-image welcome card are edited separately.</p>"
    )
    try:
        preview = await controller.rendered(guild, member, session, data)
    except ValueError as error:
        preview = f'<p class="settings-help">{escape(str(error))}</p>'
    contents = (
        fold("Select Menus", selection, opened=True, group="appearance-settings")
        + '<div class="appearance-preview-label">'
        + picker(
            "preview_target", "Editing & previewing", {k: options[k] for k in selected}, editing
        )
        + actions(button("Load selected preview", "switch", **{"data-switch-preview": ""}))
        + '</div><div class="appearance-live-preview" data-appearance-preview>'
        + preview
        + "</div>"
    )
    header = source("header", profile) + field(
        "title",
        "Welcome title" if welcome else "Header title override · blank keeps each menu’s title",
        profile["title"] or "",
        maximum=48,
    )
    if welcome:
        header += field("dim", "Background darkening · 0–80", profile["dim"], maximum=2)
    else:
        header += (
            f'<label>Header height · 240–800 pixels<input name="height" type="number" min="240" '
            f'max="800" value="{profile["height"]}"></label>'
        )
    contents += fold(
        "Welcome Image" if welcome else "Header Artwork", header, group="appearance-settings"
    )
    if not welcome:
        footer_content = (
            "text" if profile["footer_text"] else "icon" if profile["footer_icon"] else "emblem"
        )
        footer = (
            source("footer", profile)
            + picker(
                "footer_content",
                "Footer content",
                {"emblem": "KY BOT emblem", "text": "Custom text", "icon": "Uploaded icon"},
                footer_content,
            )
            + "<div data-footer-text>"
            + field("footer_text", "Footer text", profile["footer_text"], maximum=80)
            + "</div>"
            + '<label data-footer-icon>Footer icon · up to 8 MB<input name="image_footer_icon" '
            'type="file" accept="image/png,image/jpeg,image/webp"></label>'
            + (
                '<p class="settings-help">A footer icon is already saved.</p>'
                if profile["footer_icon"]
                else ""
            )
        )
        contents += fold("Footer Artwork", footer, group="appearance-settings")
    targets = (
        {
            "overall": "Overall style",
            "header": "Welcome image artwork",
            "headerText": "Welcome title lettering",
        }
        if welcome
        else COLOR_TARGETS
    )
    contents += styling_editor(dict(styling=style), targets=targets)
    if not welcome:
        contents += fold(
            "Frame &amp; Layout",
            toggle("framed", "Show the KY BOT frame on the header and footer", profile["framed"])
            + '<p class="settings-help">Section headings retain the standard KY BOT lettering '
            "and trailing line.</p>",
            group="appearance-settings",
        )
    contents += fold(
        "Defaults &amp; Draft",
        '<p class="settings-help">Restore the selected menus’ standard '
        "artwork in this draft. Saved colors are kept. Apply when ready.</p>"
        + actions(button("Restore selected defaults", "restore"))
        + (actions(button("Discard private draft", "discard")) if draft else ""),
        group="appearance-settings",
    )
    contents += (
        actions(
            button("Save Draft", "draft") + button("Apply to selected menus", "apply", primary=True)
        )
        + '<p class="appearance-status" data-appearance-status '
        'role="status" aria-live="polite"></p>'
    )
    groups = escape(json.dumps({key: menu_group(key) for key in options}), quote=True)
    return (
        '<section class="appearance-editor" data-appearance-editor '
        + f'data-menu-groups="{groups}" '
        + f'data-selection-group="{menu_group(editing)}">'
        f'<form method="post" enctype="multipart/form-data" action="{base}">'
        + hidden("source", source_token)
        + hidden("draft_revision", draft["revision"] if draft else "")
        + hidden("changed", "[]")
        + hidden("editing", editing)
        + "".join(hidden("selected", key) for key in selected)
        + hidden("initial_style", json.dumps(style))
        + contents
        + "</form></section>"
    )
