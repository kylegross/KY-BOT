"""Ticket configuration views using the shared dashboard disclosure and color controls."""

import json
from html import escape
from urllib.parse import urlencode

from ky_bot.design.typography import HEADING_LAYOUTS
from ky_bot.tickets.opening import CONTROL_NAMES, STYLE_FIELDS, TEXT_FIELDS, opening_design
from ky_bot.tickets.presentation import BODY_STYLES, HEADING_STYLES, PANEL_TEXT_STYLES
from ky_bot.tickets.styling import TARGETS, seed

from .channel_picker import channel_picker
from .custom_embeds import field
from .role_editor import emojis, section
from .roles import hidden, select
from .styling import editor as color_editor
from .ticket_settings import check, settings_fields

STATUS_LABELS = {
    "waiting_staff": "Waiting for staff",
    "waiting_user": "Waiting for member",
    "pending_approval": "Awaiting approval",
    "closed": "Closed",
    "unclaimed": "Unclaimed",
}


def lookups():
    return (
        ' data-lookups="'
        + escape(
            json.dumps(
                dict(headings=HEADING_STYLES, styles=PANEL_TEXT_STYLES, layouts=HEADING_LAYOUTS)
            ),
            quote=True,
        )
        + '"'
    )


def fold(title, body, *, opened=False, group="ticket-settings"):
    return section(title, "", body, opened=opened, name=group).replace(
        "<details name=", '<details class="setting" name='
    )


def navigation(view):
    return (
        '<nav class="ticket-navigation role-rail embed-navigation" aria-label="Ticketing views">'
        + "".join(
            f'<a class="button" href="?view={key}"'
            f"{' aria-current=page' if key == view else ''}>{label}</a>"
            for key, label in (
                ("builder", "Panel Builder"),
                ("panels", "Saved Panels"),
                ("types", "Ticket Types"),
                ("defaults", "Shared Defaults"),
                ("queue", "Active Tickets"),
            )
        )
        + "</nav>"
    )


def emoji(guild, name, label, value):
    choices = [("", "No emoji"), *emojis(guild)]
    if value and value not in dict(choices):
        choices.append((value, value + " | selected emoji"))
    choices.append(("custom", "Other emoji…"))
    return (
        "<div data-ticket-emoji>"
        + select(name, label, choices, value or "")
        + f'<label data-custom-emoji hidden>Custom emoji<input name="{name}_custom" '
        'maxlength="100" placeholder="Enter one Unicode or server emoji"></label></div>'
    )


def choose_entry(config, collection, token):
    return (
        '<div class="ticket-entry-picker">'
        + select(
            "",
            "Saved panel" if collection == "panels" else "Saved ticket type",
            [("", "Create a new entry…")]
            + [(key, value["name"]) for key, value in config[collection].items()],
            token or "",
        ).replace('<select name=""', f'<select data-ticket-entry="{collection}"')
        + "</div>"
    )


def design_fields(guild, data, prefix, palettes, *, opened=False):
    def text(key, label, maximum=200, area=False):
        value = data.get(key)
        if key == "header_title" and value is None:
            value = data.get("title", "")
        return field(prefix + key, label, value or "", maximum=maximum, multiline=area)

    content = text("title", "Public title · used when the header artwork is hidden", 120)
    content += text("header_title", "Header text · displayed in all caps", 80)
    content += text("introduction", "Centered italic KY BOT description", 250, True)
    content += text("description", "Default message before the buttons", 1500, True)
    content += (
        '<p class="ticket-help">The main before-text below can replace the default message. '
        "Leave “Use default message” selected to keep the existing introductory text.</p>"
    )
    for side, maximum in (("before", 1500), ("after", 1000)):
        main = ""
        if side == "before":
            main += check(
                prefix + "before_default",
                "Use default message before the buttons",
                data.get("before_text") is None,
            )
        main += text(side + "_heading", "Optional section heading", 80)
        main += select(
            prefix + side + "_heading_style",
            "Heading style",
            HEADING_STYLES.items(),
            data.get(side + "_heading_style", "bold"),
        )
        main += text(side + "_text", "Message", maximum, True)
        main += select(
            prefix + side + "_style",
            "Message style",
            PANEL_TEXT_STYLES.items(),
            data.get(side + "_style", "plain"),
        )
        for part in ("heading", "body"):
            main += select(
                prefix + side + "_" + part + "_line_layout",
                part.title() + " layout",
                [("", "Follow standard layout"), *HEADING_LAYOUTS.items()],
                data.get(side + "_" + part + "_line_layout") or "",
            )
        main += (
            f'<input type="hidden" name="{prefix}{side}_sections" '
            f'value="{escape(json.dumps(data.get(side + "_sections", [])), quote=True)}" '
            "data-ticket-sections><div data-ticket-section-fields></div>"
            '<div class="setting-actions"><button class="button" type="button" '
            "data-ticket-add-section>Add section</button></div>"
            '<p class="ticket-help">Up to three additional sections on this side.</p>'
        )
        content += fold(side.title() + " the buttons", main, group="ticket-text-sections")
    content += text("footer", "Caption beneath the footer", 200)
    content += text("image", "Body image URL · HTTPS", 500)
    groups = fold("Content & sections", content, opened=True)
    for kind in ("header", "footer"):
        controls = select(
            prefix + kind + "_mode",
            kind.title() + " artwork",
            [("ky", "KY BOT design"), ("custom", "Upload an image"), ("none", "No artwork")],
            data.get(kind + "_mode", "ky"),
        )
        controls += (
            f'<label>{kind.title()} image<input type="file" '
            f'name="{prefix}{kind}_upload" accept="image/png,image/jpeg,image/webp"></label>'
            '<p class="ticket-help">PNG, JPEG, or WebP · up to 8 MB.</p>'
        )
        if kind == "footer":
            controls += select(
                prefix + "footer_content",
                "Footer content",
                [("emblem", "KY BOT emblem"), ("text", "Custom text"), ("icon", "Custom icon")],
                data.get("footer_content", "emblem"),
            )
            controls += text("footer_banner_text", "Footer artwork text", 80)
            controls += (
                f'<label>Footer icon<input type="file" name="{prefix}footer_icon_upload" '
                'accept="image/png,image/webp"></label>'
            )
        groups += fold(kind.title() + " artwork", controls)
    groups += color_editor({"styling": seed(data)}, prefix + "styling", palettes, targets=TARGETS)
    if opened:
        details = '<p class="ticket-help">Placeholders: {type}, {number}, {username}, {user_id}, '
        details += "{owner}, {status}, {assignee}. Blank text hides a line.</p>"
        for key, label in TEXT_FIELDS.items():
            details += text(key, label, 300)
        for key, label in STYLE_FIELDS.items():
            details += select(
                prefix + key,
                label + " style",
                (BODY_STYLES | {"medium": "Medium bold heading"}).items(),
                data.get(key, "plain"),
            )
        for key, label in STATUS_LABELS.items():
            details += field(
                prefix + "status." + key,
                label + " label",
                data.get("status_labels", {}).get(key, label),
                maximum=80,
            )
        for key, label in CONTROL_NAMES.items():
            custom = data.get("control_labels", {}).get(key, {})
            body = field(
                prefix + "button." + key + ".label",
                "Button label",
                custom.get("label", label),
                maximum=80,
            )
            body += emoji(
                guild, prefix + "button." + key + ".emoji", "Button emoji", custom.get("emoji", "")
            )
            body += select(
                prefix + "button." + key + ".style",
                "Button style",
                [("gray", "Gray"), ("blue", "Primary"), ("green", "Success"), ("red", "Danger")],
                custom.get("style", "gray"),
            )
            details += fold(label + " button", body, group="ticket-control-settings")
        groups += fold("Details & buttons", details)
    return groups


def builder(guild, config, revision, token, panel, palettes, *, new=False, surface="public"):
    opening = opening_design(
        panel, welcome=(config["defaults"] | panel.get("overrides", {}))["welcome"]
    )
    destination = field("panel_name", "Saved panel name", panel["name"], maximum=80)
    destination += channel_picker(
        guild, "Publish panel in", [panel["channel"]] if panel["channel"] else ()
    )
    destination += check("panel_enabled", "Allow members to use this panel", panel["enabled"])
    destination += (
        '<p class="ticket-help">Multiple panels can share a channel. New private ticket '
        "threads open beneath their published panel.</p>"
    )
    order = list(dict.fromkeys([*panel["types"], *config["types"]]))
    topics = "".join(
        '<div class="ticket-topic-row" data-ticket-topic>'
        + check("types", value["name"], key in panel["types"]).replace(
            'name="types"', f'name="types" value="{key}"'
        )
        + '<div class="setting-actions"><button class="button" type="button" '
        'data-topic-up aria-label="Move topic up">Move up</button>'
        '<button class="button" type="button" data-topic-down '
        'aria-label="Move topic down">Move down</button></div></div>'
        for key in order
        if (value := config["types"].get(key))
    )
    topics = (
        topics or '<p class="ticket-help">Create a ticket type before publishing this panel.</p>'
    )
    topics = "<div data-ticket-topics>" + topics + "</div>"
    topics += (
        '<div class="setting-actions"><a class="button" href="?view=types">'
        "Manage ticket types</a></div>"
    )
    return (
        navigation("builder")
        + choose_entry(config, "panels", "" if new else token)
        + '<section class="ticket-editor" data-ticket-editor'
        + lookups()
        + ">"
        + select(
            "",
            "Panel to customize",
            [("public", "Public ticket-opening panel"), ("opened", "Opened private-ticket panel")],
            surface,
        ).replace('<select name=""', "<select data-ticket-surface")
        + "<label data-ticket-preview-state hidden>Preview ticket state<select>"
        '<option value="waiting_staff">Open · staff tools</option>'
        '<option value="pending_approval">Awaiting approval</option>'
        '<option value="closed">Closed · reopen control</option></select></label>'
        "<div data-ticket-preview></div>"
        '<p class="ticket-help" data-ticket-preview-status role="status"></p>'
        '<form method="post" enctype="multipart/form-data">'
        + hidden("view", "builder")
        + hidden("entry", token)
        + hidden("revision", revision)
        + hidden("new", "1" if new else "")
        + hidden("surface", surface)
        + hidden("opened_changed", "")
        + fold("Destination & details", destination)
        + '<div data-ticket-surface-fields="public">'
        + design_fields(guild, panel, "public.", palettes)
        + fold("Topics & buttons", topics)
        + "</div>"
        + '<div data-ticket-surface-fields="opened" hidden>'
        + design_fields(guild, opening, "opened.", palettes, opened=True)
        + "</div>"
        + "<div data-ticket-panel-routing>"
        + fold(
            "Staff & workflow overrides",
            settings_fields(guild, config["defaults"], panel.get("overrides", {})),
        )
        + '</div><div class="setting-actions ticket-final-actions">'
        '<button class="button" name="action" value="reset">Reset overrides</button>'
        '<button class="button" name="action" value="save">Save draft</button>'
        '<button class="button primary" name="action" value="publish" '
        "data-ticket-publish>Publish panel</button></div></form></section>"
    )


def type_editor(guild, config, revision, token, kind, palettes, *, new=False):
    details = field("name", "Internal topic name", kind["name"], maximum=80)
    details += field(
        "section_title", "Public category heading", kind.get("section_title") or "", maximum=80
    )
    details += select(
        "heading_style", "Heading style", HEADING_STYLES.items(), kind["heading_style"]
    )
    details += select(
        "heading_line_layout",
        "Heading layout",
        [("", "Follow panel layout"), *HEADING_LAYOUTS.items()],
        kind.get("heading_line_layout") or "",
    )
    details += field(
        "description", "Topic description", kind["description"], maximum=300, multiline=True
    )
    details += select(
        "description_style", "Description style", BODY_STYLES.items(), kind["description_style"]
    )
    details += field(
        "button_label",
        "Button label · blank follows topic name",
        kind.get("button_label") or "",
        maximum=80,
    )
    details += emoji(guild, "emoji", "Button emoji", kind.get("emoji"))
    details += check("enabled", "Enable this ticket type", kind["enabled"])
    custom_colors = bool(
        kind.get("styling")
        or any(kind.get(k) for k in ("heading_finish", "heading_color", "heading_line_color"))
    )
    colors = check(
        "custom_topic_colors",
        "Customize topic colors instead of following the panel",
        custom_colors,
    )
    colors += "<div data-ticket-topic-colors" + ("" if custom_colors else " hidden") + ">"
    widget = color_editor(
        {"styling": seed(kind, topic=True)},
        palettes=palettes,
        targets={
            "overall": "Overall topic palette",
            "title": "Topic heading",
            "lines": "Decorative lines",
        },
    )
    colors += widget.split("</summary>", 1)[1].rsplit("</details>", 1)[0] + "</div>"
    colors = fold("Colors & styling", colors).replace(
        '<details class="setting"', '<details class="setting styling-editor" data-styling-editor', 1
    )
    questions = (
        hidden("questions", json.dumps(kind["questions"]))
        + '<div data-ticket-questions></div><div class="setting-actions">'
        '<button class="button" type="button" data-ticket-add-question>Add question</button>'
        '</div><p class="ticket-help">Up to five required questions, 45 characters each.</p>'
    )
    return (
        navigation("types")
        + choose_entry(config, "types", "" if new else token)
        + '<section class="ticket-editor" data-ticket-editor'
        + lookups()
        + "><div data-ticket-preview></div>"
        '<p class="ticket-help" data-ticket-preview-status role="status"></p><form method="post">'
        + hidden("view", "types")
        + hidden("entry", token)
        + hidden("revision", revision)
        + hidden("new", "1" if new else "")
        + fold("Topic details", details, opened=True)
        + fold("Intake questions", questions)
        + colors
        + fold("Topic overrides", settings_fields(guild, config["defaults"], kind["overrides"]))
        + '<div class="setting-actions ticket-final-actions">'
        '<button class="button" name="action" value="reset">Reset overrides</button>'
        '<button class="button primary" name="action" value="save">Save ticket type</button>'
        "</div></form></section>"
    )


def defaults_editor(guild, config, revision):
    return (
        navigation("defaults")
        + '<section class="ticket-editor"><form method="post">'
        + hidden("view", "defaults")
        + hidden("revision", revision)
        + settings_fields(guild, config["defaults"])
        + fold(
            "Ticketing status",
            check("enabled", "Enable ticketing for this server", config["enabled"]),
        )
        + '<div class="setting-actions ticket-final-actions"><button class="button primary" '
        'name="action" value="save">Save shared defaults</button></div></form></section>'
    )


def panel_library(config, revision):
    rows = navigation("panels")
    if not config["panels"]:
        rows += "<p>No saved ticket panels yet.</p>"
    for key, panel in config["panels"].items():
        rows += (
            f'<article class="setting"><h2>{escape(panel["name"])}</h2><p>'
            + ("Published" if panel["message"] else "Saved draft")
            + (" · Disabled" if not panel["enabled"] else "")
            + '</p><div class="setting-actions"><a class="button" '
            f'href="?{urlencode(dict(view="builder", entry=key))}">Edit panel</a>'
            "</div><details><summary>Delete panel</summary><p>Removes this saved panel "
            "and its published message. Existing ticket threads keep their saved settings.</p>"
            '<form method="post">'
            + hidden("view", "panels")
            + hidden("entry", key)
            + hidden("revision", revision)
            + hidden("confirm", "delete-panel")
            + '<div class="setting-actions"><button class="button" name="action" '
            'value="delete">Confirm delete</button></div></form></details></article>'
        )
    return (
        rows + '<div class="setting-actions"><a class="button primary" href="?view=builder">'
        "Create a panel</a></div>"
    )
