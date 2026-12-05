"""Automation configuration using the shared full-width dashboard controls."""

import json
from html import escape
from types import SimpleNamespace
from urllib.parse import urlencode

from ky_bot.admin_functions.autodelete.autodelete_logging import TYPES
from ky_bot.admin_functions.autodelete.autodelete_store import CONTENT as DELETE_CONTENT
from ky_bot.admin_functions.autodelete.autodelete_store import LABELS, PRESETS
from ky_bot.admin_functions.autothread.service import starter_embed
from ky_bot.admin_functions.autothread.store import ARCHIVES, COLORS, CONTENT, STARTER

from .automation import digest
from .channel_picker import channel_picker
from .checklist_editor import actions, button, hidden, toggle
from .custom_embeds import field
from .role_editor import preview_html
from .roles import select
from .ticket_editor import fold


def source_name(guild, channel):
    item = guild.get_channel(channel)
    return "#" + item.name if item else f"Unavailable channel ({channel})"


def channels(guild, selected, *, categories=False):
    result = channel_picker(
        guild, "Text channel", (), name="channel_picker", placeholder="Choose a channel"
    )
    controls = (
        '<button class="button" type="button" data-automation-add-channel>Add channel</button>'
    )
    if categories:
        controls += (
            '<button class="button" type="button" '
            "data-automation-add-category>Add category channels</button>"
        )
    controls += (
        '<button class="button" type="button" data-automation-clear-channels>'
        "Clear selection</button>"
    )
    result += actions(controls) + '<div class="automation-selected" data-automation-selected>'
    result += "".join(hidden("channels", channel) for channel in selected) + "</div>"
    result += (
        '<p class="settings-help">One configuration can apply to multiple selected channels.</p>'
    )
    return fold("Channels & delivery", result, opened=True, group="automation-settings")


def deletion(value):
    selected = set(value["content"])
    body = ""
    for group, (label, options) in DELETE_CONTENT.items():
        active = [key for key in options if key in selected]
        current = active[0] if len(active) == 1 else "specific" if active else ""
        choices = [("", "Do not target " + label.lower()), *options.items()]
        if group != "messages":
            choices.append(("specific", "Choose multiple types"))
        body += select(group, label, choices, current)
        if group != "messages":
            body += (
                f'<div data-automation-specific="{group}"'
                + ("" if current == "specific" else " hidden")
                + ">"
            )
            for key, text in options.items():
                if key != group + "_all":
                    body += (
                        f'<label class="check"><input type="checkbox" name="{group}_specific" '
                        f'value="{key}"{" checked" if key in selected else ""}>'
                        f"{escape(text)}</label>"
                    )
            body += "</div>"
    for kind, label in (("image", "Bot images · including GIFs"), ("video", "Bot videos")):
        current = (
            "keep"
            if "botmedia_keep_" + kind in selected
            else "delete"
            if "botmedia_delete_" + kind in selected
            else ""
        )
        body += select(
            "bot_" + kind,
            label,
            [
                ("", "Follow selected content rules"),
                ("keep", "Keep bot " + kind + "s"),
                ("delete", "Delete bot " + kind + "s"),
            ],
            current,
        )
    return fold("Content & bot media", body, group="automation-settings")


def timing(value):
    current = str(value["seconds"]) if value["seconds"] in PRESETS.values() else "custom"
    body = select(
        "seconds",
        "Delete matching content after",
        [(str(seconds), label) for label, seconds in PRESETS.items()]
        + [("custom", "Custom timeframe")],
        current,
    )
    body += (
        "<label data-automation-custom-time" + ("" if current == "custom" else " hidden") + ">"
        'Custom timeframe · minutes<input type="number" min="1" max="525600" name="minutes" '
        f'value="{value["seconds"] // 60}"></label>'
    )
    body += '<p class="settings-help">1 minute to 1 year. Months use 30 days.</p>'
    return fold("Deletion age", body, group="automation-settings")


def threading(value):
    content = "".join(
        f'<label class="check"><input type="checkbox" name="content" value="{key}"'
        f"{' checked' if key in value['content'] else ''}>{escape(label)}</label>"
        for key, label in CONTENT.items()
    )
    result = fold("Content & triggers", content, group="automation-settings")
    result += fold(
        "Attachment rules",
        toggle("require_attachment", "Require an uploaded attachment", value["require_attachment"])
        + toggle("media_only", "Enforce a media-only channel", value["media_only"])
        + '<p class="settings-help">Media-only mode requires uploaded photos/videos. Invalid '
        "parent posts, including GIFs, are deleted with the existing 10-second warning.</p>",
        group="automation-settings",
    )
    result += fold(
        "Auto-archive",
        select(
            "archive",
            "Archive the thread after inactivity",
            [(str(key), label) for key, label in ARCHIVES.items()],
            str(value["archive"]),
        ),
        group="automation-settings",
    )
    result += fold(
        "Access & filters",
        toggle("ignore_webhooks", "Ignore webhook posts", value["ignore_webhooks"]),
        group="automation-settings",
    )
    result += fold(
        "Thread Starter Message",
        field(
            "starter_message",
            "Message inside the new thread",
            value["starter_message"],
            maximum=2000,
            multiline=True,
        )
        + '<p class="settings-help">Use {user} to mention the member or {display_name} '
        "for their display name.</p>"
        + actions(
            '<button class="button" type="button" '
            "data-automation-restore-starter>Restore default message</button>"
        ),
        group="automation-settings",
    )
    result += fold(
        "Colors & Styling",
        select(
            "embed_color",
            "Thread Starter Message · embed accent",
            [("", "Category default")] + [(str(color), label) for label, color in COLORS.items()],
            str(value["embed_color"]) if value["embed_color"] is not None else "",
        ),
        group="automation-settings",
    )
    return result


def preview(feature, value, guild):
    if feature == "autothread":
        member = SimpleNamespace(id=0, display_name="Example member")
        embed = starter_embed(value, member, SimpleNamespace())
        text = embed.description.replace("<@0>", "@Example member")
        import discord

        view = discord.ui.LayoutView()
        view.add_item(discord.ui.TextDisplay(text))
        html = preview_html(view, []).replace(
            '<div class="role-message-preview">',
            '<div class="role-message-preview automation-starter-preview" '
            f'style="--accent:#{embed.colour.value:06x}">',
        )
        view.stop()
        return (
            '<p class="settings-help">Thread Starter Message preview · Auto-archive after '
            + ARCHIVES[value["archive"]]
            + " of inactivity</p>"
            + html
        )
    names = ", ".join(source_name(guild, ident) for ident in value["channels"]) or "Choose channels"
    kinds = ", ".join(LABELS[key] for key in value["content"]) or "Choose matching content"
    return (
        '<div class="automation-behavior-preview"><p class="settings-help">Rule behavior'
        " preview</p>"
        f"<strong>{escape(names)}</strong><p>{escape(kinds)}</p>"
        f'<p class="settings-help">Delete after {value["seconds"] // 60:,} minutes. '
        "No rule is applied by previewing.</p></div>"
    )


def rule_library(guild, feature, value, rules, base, *, page, selected_only):
    selected = value["channels"]
    scope = (
        '<form method="get" action="'
        + base
        + '">'
        + hidden("view", "rules")
        + channels(guild, selected, categories=feature == "autodelete")
        + select(
            "scope",
            "Show rules",
            [("all", "All configured channels"), ("selected", "Selected channels")],
            "selected" if selected_only else "all",
        )
        + actions('<button class="button">Apply filter</button>')
        + "</form>"
    )
    filtered = [rule for rule in rules if not selected_only or rule["channel"] in selected]
    pages = max(1, (len(filtered) + 4) // 5)
    page = min(page, pages - 1)
    rows = ""
    for rule in filtered[page * 5 : (page + 1) * 5]:
        label = source_name(guild, rule["channel"])
        text = ", ".join(
            (LABELS if feature == "autodelete" else CONTENT)[key] for key in rule["content"]
        )
        summary = (
            f"{rule['seconds'] // 60:,} minutes"
            if feature == "autodelete"
            else ARCHIVES[rule["archive"]] + " auto-archive"
        )
        channel_rules = [r for r in rules if r["channel"] == rule["channel"]]
        rows += (
            f'<div class="automation-rule"><strong>{escape(label)}</strong>'
            f'<p class="settings-help">{"On" if rule["enabled"] else "Paused"} · '
            f"{escape(text)} · {summary}</p>"
            f'<form method="post" action="{base}">'
            + hidden("channels", rule["channel"])
            + hidden("source", digest(channel_rules))
            + hidden("enabled", "off" if rule["enabled"] else "on")
            + actions(
                f'<a class="button" href="{base}?entry={rule["id"]}">Edit</a>'
                + button("Pause channel" if rule["enabled"] else "Resume channel", "toggle")
            )
            + "</form>"
        )
        remove = (
            f'<form method="post" action="{base}">'
            + hidden("channels", rule["channel"])
            + hidden("entry", rule["id"])
            + hidden("source", digest(rule))
            + '<p class="settings-help">Existing posts and threads are kept.</p>'
            + toggle("confirm", "Confirm removal").replace(
                'name="confirm"', 'name="confirm" value="remove"'
            )
            + actions(button("Remove rule", "remove"))
            + "</form>"
        )
        rows += fold("Remove rule", remove, group="automation-removal") + "</div>"
    if not rows:
        rows = "<p>No saved rules in this view.</p>"
    rows += '<div class="setting-actions">'
    for delta, label in ((-1, "Previous"), (1, "Next")):
        if 0 <= page + delta < pages:
            query = urlencode(
                dict(
                    view="rules",
                    scope="selected" if selected_only else "all",
                    page=page + delta,
                    channel=selected,
                ),
                doseq=True,
            )
            rows += f'<a class="button" href="{base}?{query}">{label}</a>'
    rows += f"<span>Page {page + 1} of {pages}</span></div>"
    if selected:
        current = [rule for rule in rules if rule["channel"] in selected]
        rows += f'<form method="post" action="{base}">' + "".join(
            hidden("channels", channel) for channel in selected
        )
        rows += hidden("source", digest(current)) + hidden("action", "toggle")
        rows += (
            actions(
                '<button class="button" name="enabled" value="off">Pause selected channels</button>'
                '<button class="button" name="enabled" value="on">Resume selected channels</button>'
            )
            + "</form>"
        )
    return (
        scope
        + fold("Saved rules", rows, opened=True, group="automation-rules")
        + actions(f'<a class="button" href="{base}">Add rule</a>')
    )


def logging(guild, value, logs, base):
    selected = value["channels"]
    configs = [logs.config(guild.id, channel) for channel in selected]
    common = configs[0] if configs and all(config == configs[0] for config in configs) else None
    # Source IDs differ across equivalent records; compare the editable values instead.
    if (
        configs
        and configs[0]
        and all(
            config
            and all(
                config.get(key) == configs[0].get(key)
                for key in ("destination", "title", "types", "enabled")
            )
            for config in configs
        )
    ):
        common = configs[0]
    kinds = json.loads(common["types"]) if common else list(TYPES)
    content = (
        toggle(
            "log_enabled",
            "Enable activity logging for selected sources",
            bool(common and common["enabled"]),
        )
        + '<p class="settings-help">Only enabled AutoDelete channels can be sources.</p>'
        + channel_picker(
            guild,
            "Log destination",
            [common["destination"]] if common else (),
            name="destination",
            placeholder="Choose a log channel",
        )
        + field(
            "log_title",
            "Log title",
            common["title"] if common else "CHANNEL ACTIVITY LOG",
            maximum=100,
        )
    )
    content += "".join(
        f'<label class="check"><input type="checkbox" name="log_types" value="{key}"'
        f"{' checked' if key in kinds else ''}>{escape(label)}</label>"
        for key, label in TYPES.items()
    )
    content += (
        '<p class="settings-help">Image/video contents and URLs are not saved. Posted logs '
        "remain until staff delete them. Styling follows the standard KY BOT logs.</p>"
    )
    return (
        f'<form method="post" action="{base}" data-automation-form data-automation-view="logs">'
        + hidden("entry", 0)
        + hidden("source", digest(list(zip(selected, configs))))
        + channels(guild, selected, categories=True)
        + fold("Activity logs", content, opened=True, group="automation-settings")
        + actions(
            button("Turn off logging", "logs-disable")
            + button("Save logging", "logs-save", primary=True)
        )
        + "</form>"
    )


def cleanup_review(base, token, value, guild):
    text = ", ".join(source_name(guild, channel) for channel in value["channels"])
    content = ", ".join(LABELS[key] for key in value["content"])
    return (
        '<section class="setting" data-automation-confirm><h2>Confirm one-time cleanup</h2>'
        f"<p>{escape(text)}</p><p>{escape(content)}</p><p>"
        f"{'Within the past' if value['window'] == 'within' else 'Older than'} "
        f"{value['seconds'] // 60:,} minutes · "
        f"{value['scan'] or 'All in time window'} posts per channel.</p>"
        "<p>This deletes matching posts now. Saved recurring rules stay unchanged.</p>"
        f'<form method="post" action="{base}">'
        + hidden("review_token", token)
        + toggle("confirm", "I confirm this cleanup").replace(
            'name="confirm"', 'name="confirm" value="cleanup"'
        )
        + actions(
            '<button class="button" type="button" data-automation-cancel-confirm>Cancel</button>'
            + button("Run cleanup now", "confirm-cleanup", primary=True)
        )
        + "</form></section>"
    )


def editor(
    guild, feature, value, original, source, draft, rules, *, view, page, selected_only, logs
):
    from . import ROOT

    valid_views = (
        {"setup", "rules", "cleanup", "logs"} if feature == "autodelete" else {"setup", "rules"}
    )
    if view not in valid_views:
        raise ValueError("Choose an available automation view.")
    base = f"{ROOT}manage/{guild.id}/{feature}"
    entries = [("setup", "Rule Setup"), ("rules", "Saved Rules")]
    if feature == "autodelete":
        entries += [("cleanup", "Clean Up Now"), ("logs", "Activity Logs")]
    lookups = [
        dict(id=channel.id, name="#" + channel.name, category=channel.category_id or 0)
        for channel in guild.text_channels
    ]
    result = (
        '<div class="automation-editor" data-automation-dashboard '
        f'data-starter="{escape(STARTER, quote=True)}" '
        f'data-base="{base}" data-feature="{feature}" '
        f'data-channels="{escape(json.dumps(lookups), quote=True)}">'
        '<nav class="role-rail embed-navigation" aria-label="Automation views">'
    )
    for key, label in entries:
        query = urlencode(dict(view=key, channel=value["channels"]), doseq=True)
        result += (
            f'<a class="button" href="{base}?{query}"'
            f"{' aria-current=page' if key == view else ''}>{label}</a>"
        )
    result += "</nav>"
    if view == "rules":
        result += rule_library(
            guild, feature, value, rules, base, page=page, selected_only=selected_only
        )
    elif view == "logs":
        result += logging(guild, value, logs, base)
    else:
        result += (
            f'<form method="post" action="{base}" data-automation-form '
            f'data-automation-view="{view}">'
        )
        result += hidden("entry", original["id"] if original else 0) + hidden("source", source)
        result += hidden("draft_revision", draft["revision"] if draft else "")
        result += "<div data-automation-preview>" + preview(feature, value, guild) + "</div>"
        result += channels(guild, value["channels"], categories=feature == "autodelete")
        result += deletion(value) + timing(value) if feature == "autodelete" else threading(value)
        if view == "cleanup":
            scope = (
                select(
                    "window",
                    "Time window",
                    [
                        ("within", "Within the past timeframe"),
                        ("older", "Older than the timeframe"),
                    ],
                    "within",
                )
                + select(
                    "scan",
                    "Maximum posts to scan per channel",
                    [(str(n), str(n)) for n in (100, 250, 500, 1000)]
                    + [("0", "All in time window")],
                    "100",
                )
                + '<p class="settings-help">All in time window requires '
                "Within the past timeframe.</p>"
            )
            result += fold("Cleanup scope", scope, group="automation-settings")
            result += actions(button("Review cleanup", "review-cleanup", primary=True))
        else:
            result += actions(
                (button("Discard draft", "discard") if draft else "")
                + button("Save Draft", "draft")
                + button("Save & Apply", "apply", primary=True)
            )
        result += "</form>"
    result += (
        '<div data-automation-review></div><p class="settings-notice" '
        'data-automation-status role="status"></p></div>'
    )
    return result
