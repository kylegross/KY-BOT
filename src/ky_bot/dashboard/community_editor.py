"""Full-width community feature editors using the shared dashboard controls."""

import json
from html import escape
from urllib.parse import urlencode

from ky_bot.askdm.design import TEXT
from ky_bot.confessions.styling import TARGETS, seed
from ky_bot.design.controls import FIELD_STYLES
from ky_bot.design.typography import HEADING_LAYOUTS

from .channel_picker import channel_picker
from .custom_embeds import field
from .role_editor import emojis
from .roles import hidden, role_picker, select
from .styling import editor as colors
from .ticket_editor import emoji, fold
from .ticket_settings import check

FEATURES = {
    "confessions": ("Confessions", "Confessions", "confessions"),
    "advice": ("Ask for Advice", "Advice", "advice"),
    "askdm": ("Ask to DM/FR", "AskDM", "askdm"),
    "media-removal": ("Media Removal", "MediaRemoval", "media_removal"),
}


def navigation(feature, entry, view):
    views = [("setup", "Panel Setup")]
    if feature in {"confessions", "advice"}:
        views.append(("queue", "Pending Approvals"))
    if feature == "confessions":
        views += [("reports", "Reports"), ("bans", "Confession Bans")]
    if len(views) == 1:
        return ""
    return (
        '<nav class="role-rail embed-navigation" aria-label="Feature sections">'
        + "".join(
            '<a class="button" href="?'
            + urlencode(dict(entry=entry, view=key))
            + '"'
            + (' aria-current="page"' if view == key else "")
            + ">"
            + label
            + "</a>"
            for key, label in views
        )
        + "</nav>"
    )


def destination(guild, feature, entry, config, channels):
    content = ""
    if feature in {"confessions", "advice"}:
        content += select(
            "",
            "Saved channel setup",
            [("0", "Set up another channel…")]
            + [
                (
                    str(cid),
                    "# " + (guild.get_channel(cid).name if guild.get_channel(cid) else str(cid)),
                )
                for _, cid, _ in channels
            ],
            entry,
        ).replace('<select name=""', "<select data-community-entry")
        if entry:
            content += (
                hidden("channel", entry)
                + "<p>Channel: # "
                + escape(guild.get_channel(entry).name if guild.get_channel(entry) else str(entry))
                + "</p>"
            )
        else:
            content += channel_picker(
                guild, "Confession channel" if feature == "confessions" else "Ask channel"
            )
    else:
        content += channel_picker(guild, "Member panel channel", [config["channel"]])
    content += check("enabled", "Enable this feature", config["enabled"])
    if feature == "advice":
        content += channel_picker(
            guild,
            "Access & response panel channel",
            [config["access_channel"]],
            name="access_channel",
        )
        content += select(
            "publish_target",
            "Panels to publish",
            [
                ("both", "Both panels"),
                ("access", "Access & role panel only"),
                ("entry", "Ask channel panel only"),
            ],
            "both",
        )
    if feature == "askdm":
        content += channel_picker(
            guild, "Private staff log channel", [config["log_channel"]], name="log_channel"
        )
    content += (
        '<p class="ticket-help">Save draft leaves the live feature unchanged. '
        "With Enable off, applying changes disables the feature without posting a new panel.</p>"
    )
    return fold("Channels & status", content)


def panel_fields(data, palettes):
    """The same complete artwork/text/style options as Custom Embeds."""
    content = hidden("name", data["name"])
    for key, label, maximum in (
        ("title", "Optional panel heading", 200),
        ("body", "Message", 3500),
        ("footer_text", "Footer caption", 200),
    ):
        content += field(key, label, data[key], maximum=maximum, multiline=key == "body")
        content += select(
            "footer_style" if key == "footer_text" else key + "_style",
            label + " style",
            FIELD_STYLES.items(),
            data["footer_style" if key == "footer_text" else key + "_style"],
        )
    result = fold("Content & sections", content)
    for kind in ("header", "footer"):
        controls = select(
            kind + "_mode",
            "Artwork",
            [("ky", "KY BOT design"), ("custom", "Uploaded image"), ("none", "No artwork")],
            data[kind + "_mode"],
        )
        key = "header_title" if kind == "header" else "footer_image_text"
        controls += field(
            key,
            "Header lettering · all caps" if kind == "header" else "Footer artwork text",
            data[key],
            maximum=80,
        )
        controls += (
            f'<label>Upload image<input type="file" name="image_{kind}" '
            'accept="image/png,image/jpeg,image/webp"></label>'
        )
        controls += '<p class="ticket-help">PNG, JPEG, or WebP · up to 8 MB.</p>'
        controls += check(kind + "_frame", "Show artwork frame", data[kind + "_frame"])
        controls += check(kind + "_tint", "Apply palette to uploaded artwork", data[kind + "_tint"])
        if kind == "footer":
            controls += select(
                "footer_content",
                "Footer content",
                [
                    ("emblem", "KY BOT emblem"),
                    ("text", "Custom text"),
                    ("icon", "Custom icon"),
                    ("none", "None"),
                ],
                data["footer_content"],
            )
            controls += (
                '<label>Footer icon<input type="file" name="image_footer_icon" '
                'accept="image/png,image/jpeg,image/webp"></label>'
            )
        result += fold(kind.title() + " artwork", controls)
    result += fold(
        "Custom sections",
        hidden("sections", json.dumps(data["sections"]))
        + '<div data-community-sections></div><div class="setting-actions">'
        '<button type="button" class="button" data-add-section>Add section</button></div>',
    )
    result += colors(data, palettes=palettes)
    result += fold(
        "Lettering layout",
        "".join(
            select(
                key,
                label,
                [("", "Follow default")] + list(HEADING_LAYOUTS.items()),
                data[key] or "",
            )
            for key, label in (
                ("line_layout", "Default lettering layout"),
                ("title_line_layout", "Panel heading"),
                ("body_line_layout", "Message lettering"),
                ("footer_line_layout", "Caption lettering"),
            )
        ),
    )
    return result


def anonymous_fields(guild, feature, data, palettes):
    content = field("panel_title", "Submission panel heading", data["panel_title"], maximum=80)
    content += field(
        "introduction",
        "Centered italic KY BOT description",
        data["introduction"],
        maximum=250,
        multiline=True,
    )
    content += field(
        "panel_text", "Submission panel message", data["panel_text"], maximum=1000, multiline=True
    )
    content += field("submit_label", "Submit button label", data["submit_label"], maximum=80)
    content += field("title", "Anonymous post heading", data["title"], maximum=80)
    content += field("footer_text", "Small caption beneath the message", data["footer_text"])
    if feature == "advice":
        content += field(
            "response_title", "Advice response heading", data["response_title"], maximum=80
        )
        content += field(
            "panel_command_text",
            "Optional command instruction",
            data["panel_command_text"],
            maximum=500,
            multiline=True,
        )
    result = fold("Content & buttons", content)
    for kind in ("header", "footer"):
        controls = select(
            kind + "_mode",
            "Artwork",
            [("ky", "KY BOT design"), ("custom", "Uploaded image")],
            "custom" if data[kind] else "ky",
        )
        key = "header_title" if kind == "header" else "footer_image_text"
        controls += field(
            key,
            "Header lettering · all caps" if kind == "header" else "Footer artwork text",
            data[key],
            maximum=80,
        )
        controls += (
            f'<label>Upload image<input type="file" name="image_{kind}" '
            'accept="image/png,image/jpeg,image/webp"></label>'
        )
        if kind == "header":
            controls += check(
                "header_title_on_upload",
                "Show lettering over an uploaded header",
                data["header_title_on_upload"],
            )
        result += fold(kind.title() + " artwork", controls)
    targets = dict(TARGETS)
    if feature == "advice":
        for index in range(4):
            targets[f"advice_section_{index}"] = f"Access section {index + 1} heading"
            targets[f"advice_section_{index}_lines"] = f"Access section {index + 1} lines"
    result += colors({"styling": seed(data)}, palettes=palettes, targets=targets)
    delivery = check("sticky", "Keep the submission panel near the bottom", data["sticky"])
    for key, label in (
        ("sticky_count", "Repost after messages · 1–100"),
        ("cooldown", "Submission cooldown · seconds (0–86400)"),
        ("max_length", "Maximum characters · 1–2000"),
    ):
        delivery += field(key, label, data[key]).replace(
            "<input name=", '<input type="number" name='
        )
    if feature == "confessions":
        delivery += check("replies", "Allow anonymous replies", data["replies"])
        delivery += check("reports", "Allow members to report confessions", data["reports"])
        result += fold(
            "Role access",
            role_picker(
                guild,
                "allowed_roles",
                "Allowed roles · empty means everyone",
                data["allowed_roles"],
            )
            + role_picker(
                guild, "blocked_roles", "Blocked roles · take priority", data["blocked_roles"]
            ),
        )
        result += fold(
            "Confession bans", check("bans", "Enforce server-wide confession bans", data["bans"])
        )
    else:
        delivery += check(
            "notifications",
            "Notify the Give Advice role about new questions",
            data["notifications"],
        )
        role_options = [("0", "Choose a role")] + [
            (str(role.id), role.name)
            for role in guild.roles
            if not role.is_default() and not role.managed
        ]
        result += fold(
            "Access & advice roles",
            select("access_role", "View Advice role", role_options, data["access_role"])
            + select("advice_role", "Give Advice role", role_options, data["advice_role"])
            + '<p class="ticket-help">Join grants View Advice. Leave removes both roles; '
            "Remove Advice Role removes only Give Advice.</p>",
        )
        result += fold(
            "Access panel sections & buttons",
            hidden("advice_sections", json.dumps(data["sections"]))
            + '<div data-advice-sections></div><div class="setting-actions">'
            '<button class="button" type="button" data-add-advice-section>'
            "Add section</button></div>"
            '<p class="ticket-help">Up to four sections, four rows per section, '
            "and six rows total.</p>",
        )
        result += fold(
            "Channel visibility",
            "<p>Optional, separate action: restrict the ask channel to "
            "its View Advice role. Saving and publishing never apply this change.</p>"
            f'<div class="setting-actions"><a class="button" href="?entry={data.get("_entry", 0)}'
            '&amp;view=access">Review channel access</a></div>',
        )
    result += fold("Submissions & delivery", delivery)
    logs = check("approval", "Require administrator approval for submissions", data["approval"])
    if feature == "advice":
        logs += check(
            "response_approval", "Require approval for advice responses", data["response_approval"]
        )
    logs += channel_picker(
        guild, "Private approval & report channel", [data["queue_channel"]], name="queue_channel"
    )
    logs += check("logging", "Keep named author logs", data["logging"])
    logs += channel_picker(
        guild, "Private author log channel", [data["log_channel"]], name="log_channel"
    )
    logs += (
        '<p class="ticket-help">Public submissions remain anonymous. '
        "Reviewers can see authors privately. Log styling is standardized.</p>"
    )
    return result + fold("Approval & private logs", logs)


def request_fields(guild, config, palettes):
    from ky_bot.askdm.design import defaults

    design = config.get("design") or defaults()
    result = panel_fields(design["panel"], palettes)
    wording = ""
    for key, (_, limit) in TEXT.items():
        wording += field(
            "request." + key,
            key.replace("_", " ").title(),
            design[key],
            maximum=limit,
            multiline=limit > 250,
        )
    for prefix in ("request", "inbox"):
        wording += emoji(
            guild,
            "request." + prefix + "_emoji",
            prefix.title() + " button emoji",
            design[prefix + "_emoji"],
        )
        wording += select(
            "request." + prefix + "_button_style",
            prefix.title() + " button style",
            [("gray", "Gray"), ("blue", "Blue"), ("green", "Green"), ("red", "Red")],
            design[prefix + "_button_style"],
        )
    result += fold("Member & private panel wording", wording)
    result += fold(
        "Request visibility",
        check("public", "Show request cards in the member channel", config["public"])
        + '<p class="ticket-help">Private reasons stay private. Staff logging remains on. '
        "Hiding requests also hides existing public cards; "
        "older private requests are not published.</p>",
    )
    result += fold(
        "Role permissions & restrictions",
        "".join(
            role_picker(guild, key, label, config[key])
            for key, label in (
                ("sender_roles", "Who can send"),
                ("recipient_roles", "Who can receive"),
                ("blocked_sender_roles", "Blocked from sending"),
                ("blocked_recipient_roles", "Blocked from receiving"),
            )
        )
        + '<p class="ticket-help">Empty allowed-role selections mean everyone. Blocked roles '
        "take priority, including for administrators. Up to ten roles per setting.</p>",
    )
    return result + fold(
        "Request behavior",
        "<p>Direct messages, friend requests, and roleplay consent. "
        "Unanswered requests expire after 48 hours. Members can cancel or withdraw "
        "permission. If DMs are blocked, KY BOT uses a private thread; staff with "
        "Manage Threads can access it.</p>",
    )


def editor(guild, feature, entry, config, revision, draft, channels, palettes):
    if feature == "askdm":
        controls = request_fields(guild, config, palettes)
    elif feature == "media-removal":
        controls = panel_fields(config["panel"], palettes)
        controls += fold(
            "Cleanup button",
            "".join(
                field(key, label, config[key], maximum=limit, multiline=key == "button_text")
                for key, label, limit in (
                    ("button_heading", "KY BOT button heading · blank hides it", 80),
                    ("button_text", "Button description", 1000),
                    ("button_label", "Button label", 80),
                )
            )
            + check("inline", "Place button beside the description", config["inline"]),
        )
        controls += fold(
            "Cleanup scope",
            "<p>Members confirm privately before removing their own uploaded "
            "image/video posts and captions. Text-only messages, GIF-only posts, audio, "
            "stickers and links stay. Missing access gives a partial result. No media files "
            "or message text are stored. Disabling pauses running cleanups.</p>",
        )
    else:
        controls = anonymous_fields(guild, feature, config | {"_entry": entry}, palettes)
    surfaces = {
        "confessions": [
            ("entry", "Submission panel"),
            ("post", "Anonymous confession"),
            ("reply", "Private reply panel"),
        ],
        "advice": [
            ("access", "Access & role panel"),
            ("entry", "Ask channel panel"),
            ("post", "Anonymous question"),
            ("response", "Advice response"),
        ],
        "askdm": [
            ("entry", "Member request panel"),
            ("form", "Private request form"),
            ("inbox", "Private request inbox"),
        ],
        "media-removal": [
            ("entry", "Member cleanup panel"),
            ("confirm", "Private confirmation"),
            ("result", "Cleanup status"),
        ],
    }[feature]
    initial = surfaces[0][0]
    form = hidden("entry", entry) + hidden("revision", revision or "")
    form += hidden("draft_revision", draft["revision"] if draft else "")
    layouts = escape(json.dumps([("", "Follow default"), *HEADING_LAYOUTS.items()]), quote=True)
    publish_label = "Publish panel" if config["enabled"] else "Apply disabled settings"
    return navigation(feature, entry, "setup") + (
        '<section class="community-editor" data-community-editor '
        f'data-feature="{feature}" '
        f'data-layouts="{layouts}" '
        f'data-emojis="{escape(json.dumps(emojis(guild)), quote=True)}">'
        + select("", "Member-facing preview", surfaces, initial).replace(
            '<select name=""', "<select data-community-surface"
        )
        + "<div data-community-preview></div>"
        '<p data-community-status class="ticket-help" role="status"></p>'
        '<form method="post" enctype="multipart/form-data">'
        + form
        + hidden("surface", initial)
        + destination(guild, feature, entry, config, channels)
        + controls
        + '<div class="setting-actions"><button class="button" name="action" value="save">'
        'Save draft</button><button class="button primary" name="action" value="publish" '
        f"data-community-publish>{publish_label}</button></div></form></section>"
    )
