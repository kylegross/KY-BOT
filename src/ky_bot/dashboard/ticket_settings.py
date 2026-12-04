"""One complete settings schema for shared, panel, and topic ticket routing."""

import copy
import json
from html import escape

import discord

from ky_bot.tickets.store import defaults

from .channel_picker import channel_picker
from .custom_embeds import field
from .role_editor import section
from .roles import role_picker, select

GROUPS = {
    "Staff & approval": (
        "support_roles",
        "manager_roles",
        "approver_roles",
        "require_approval",
        "ping_staff",
    ),
    "Member access & limits": (
        "allowed_roles",
        "blocked_roles",
        "max_open",
        "cooldown",
        "user_close",
        "feedback",
    ),
    "Support hours & automation": (
        "timezone",
        "support_start",
        "support_end",
        "reminder_hours",
        "auto_close_hours",
        "escalation_hours",
    ),
    "Messages & saved replies": ("welcome", "close_message", "saved_replies"),
    "Logs & transcripts": (
        "log_channels",
        "transcript_channels",
        "log_viewer_roles",
        "dm_transcript",
        "retention_days",
    ),
    "Legacy ticket category": ("category",),
}
LABELS = {
    "support_roles": "Support roles",
    "manager_roles": "Ticket manager roles",
    "approver_roles": "Approval roles",
    "require_approval": "Require staff approval",
    "ping_staff": "Notify support roles when a ticket opens",
    "allowed_roles": "Allowed roles",
    "blocked_roles": "Blocked roles",
    "max_open": "Maximum open tickets per member",
    "cooldown": "Opening cooldown · seconds",
    "user_close": "Allow member closure requests",
    "feedback": "Offer a support rating after closure",
    "timezone": "IANA timezone",
    "support_start": "Support opening hour · 0–23",
    "support_end": "Support closing hour · 1–24",
    "reminder_hours": "Inactivity reminder · hours (0 disables)",
    "auto_close_hours": "Automatic closure · hours (0 disables)",
    "escalation_hours": "Overdue staff-reply alert · hours (0 disables)",
    "welcome": "Default welcome message",
    "close_message": "Closure message",
    "saved_replies": "Saved replies",
    "log_channels": "Activity log channels",
    "transcript_channels": "Transcript channels",
    "log_viewer_roles": "Log viewer roles",
    "dm_transcript": "Send the member a transcript copy by DM",
    "retention_days": "Stored archive retention · days",
    "category": "Legacy text-channel category",
}
ROLES = {
    "support_roles",
    "manager_roles",
    "approver_roles",
    "allowed_roles",
    "blocked_roles",
    "log_viewer_roles",
}
CHANNELS = {"log_channels", "transcript_channels"}


def check(name, label, checked):
    return (
        f'<label class="check"><input type="checkbox" name="{name}"'
        f"{' checked' if checked else ''}>{escape(label)}</label>"
    )


def settings_fields(guild, base, overrides=None):
    inherited = overrides is not None
    values = base | (overrides or {})
    groups = []
    for title, keys in GROUPS.items():
        content = ""
        for key in keys:
            value, name, label = values[key], "setting." + key, LABELS[key]
            if key == "log_viewer_roles":
                control = select(
                    "log_viewer_mode",
                    "Log access",
                    [
                        ("managers", "Follow ticket managers"),
                        ("roles", "Specific roles · clear for administrators only"),
                    ],
                    "managers" if value is None else "roles",
                )
                control += role_picker(guild, name, label, value or [])
            elif key in ROLES:
                control = role_picker(guild, name, label, value or [])
            elif key in CHANNELS:
                control = channel_picker(guild, label, value, name=name, multiple=True)
            elif key == "category":
                control = select(
                    name,
                    label,
                    [("0", "None · new tickets use private threads")]
                    + [(str(c.id), c.name) for c in getattr(guild, "categories", ())],
                    value,
                )
            elif isinstance(value, bool):
                control = check(name, label, value)
            elif key == "saved_replies":
                control = (
                    f'<input type="hidden" name="{name}" '
                    f'value="{escape(json.dumps(value), quote=True)}" data-ticket-replies>'
                    '<div data-ticket-reply-fields></div><div class="setting-actions">'
                    '<button class="button" type="button" data-ticket-add-reply>'
                    "Add saved reply</button></div>"
                )
            else:
                control = field(
                    name,
                    label,
                    value,
                    maximum=1000 if key in {"welcome", "close_message"} else 80,
                    multiline=key in {"welcome", "close_message"},
                )
                if isinstance(value, int):
                    control = control.replace("<input name=", '<input type="number" name=')
            if inherited:
                active = key in overrides
                control = (
                    '<div class="ticket-inherited-setting">'
                    + check("override." + key, "Customize " + label.lower(), active)
                    + f'<div data-ticket-override="{key}"{" hidden" if not active else ""}>'
                    + control
                    + "</div></div>"
                )
            content += control
        if title == "Support hours & automation":
            content += (
                '<p class="ticket-help">Reminders and closure apply while waiting for the '
                "member. Closed private threads archive and lock 24 hours after closure.</p>"
            )
        if title == "Logs & transcripts":
            content += (
                '<p class="ticket-help">Choose up to ten destinations for each log. '
                "Log designs use the standard KY BOT styling. Saving destinations "
                "does not change channel permissions.</p>"
            )
        if title == "Legacy ticket category":
            content += (
                '<p class="ticket-help">Used only by existing legacy text-channel tickets. '
                "New ticket threads open beneath the public panel’s channel.</p>"
            )
        groups.append(
            section(
                title,
                "",
                content,
                opened=not inherited and title == "Staff & approval",
                name="ticket-routing",
            ).replace("<details name=", '<details class="setting" name=')
        )
    return "".join(groups)


def ids(fields, key, guild, *, roles=False, channels=False):
    values = []
    for raw in fields.getall(key, []):
        if not raw:
            continue
        if not isinstance(raw, str) or not raw.isdecimal() or not 0 < int(raw) < 2**64:
            raise ValueError("Choose roles and channels from this server.")
        ident = int(raw)
        item = guild.get_role(ident) if roles else guild.get_channel(ident)
        if (
            item is None
            or (roles and item.is_default())
            or (channels and not isinstance(item, discord.TextChannel))
        ):
            raise ValueError("Choose available roles and text channels from this server.")
        if ident not in values:
            values.append(ident)
    if len(values) > 10:
        raise ValueError("Choose up to ten roles or destinations per setting.")
    return values


def parse_settings(fields, previous, guild, *, inherited=False):
    result = {} if inherited else copy.deepcopy(previous)
    schema = defaults()["defaults"]
    for key, default in schema.items():
        if inherited and fields.get("override." + key) != "on":
            continue
        name = "setting." + key
        if key == "log_viewer_roles" and fields.get("log_viewer_mode") == "managers":
            value = None
        elif key in ROLES | CHANNELS:
            value = ids(fields, name, guild, roles=key in ROLES, channels=key in CHANNELS)
        elif key == "category":
            try:
                value = int(fields.get(name) or 0)
            except (ValueError, TypeError):
                raise ValueError("Choose a category from this server.") from None
            if value and not any(c.id == value for c in getattr(guild, "categories", ())):
                raise ValueError("Choose a category from this server.")
        elif isinstance(default, bool):
            value = fields.get(name) == "on"
        elif isinstance(default, int):
            try:
                value = int(fields.get(name, previous.get(key, default)))
            except (ValueError, TypeError):
                raise ValueError("Use a whole number for " + LABELS[key].lower() + ".") from None
        elif isinstance(default, dict):
            try:
                value = json.loads(fields.get(name, "{}"))
            except (ValueError, TypeError):
                raise ValueError("Reload the saved reply editor.") from None
            if not isinstance(value, dict) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in value.items()
            ):
                raise ValueError("Saved replies need a name and message.")
        else:
            value = str(fields.get(name, previous.get(key, default)))
            if len(value) > (1000 if key in {"welcome", "close_message"} else 80):
                raise ValueError("Keep this setting within its displayed text limit.")
        result[key] = value
    return result
