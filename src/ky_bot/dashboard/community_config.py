"""Allowlisted community settings parsing with guild-owned destination checks."""

import copy
import json

import discord
from aiohttp import web

from ky_bot.askdm.design import TEXT
from ky_bot.askdm.design import defaults as request_defaults
from ky_bot.askdm.design import validate as validate_request
from ky_bot.confessions.styling import apply as apply_styling
from ky_bot.custom_embeds.model import image_upload

from .custom_embeds import parse as parse_panel
from .tickets import emoji_value


def number(fields, name, fallback=0):
    try:
        value = int(fields.get(name, fallback) or 0)
    except (ValueError, TypeError):
        raise ValueError("Choose a valid channel or number.") from None
    if value < 0 or value >= 2**63:
        raise ValueError("Choose a valid channel or number.")
    return value


def channel(guild, value):
    if value and not isinstance(guild.get_channel(value), discord.TextChannel):
        raise ValueError("Choose an available text channel in this server.")
    return value


def roles(fields, name, guild, maximum=25):
    result = []
    for raw in fields.getall(name, []):
        if not raw.isdecimal() or not 0 < int(raw) < 2**63:
            raise ValueError("Choose roles from this server.")
        role = guild.get_role(int(raw))
        if role is None or role.is_default():
            raise ValueError("Choose roles from this server.")
        if role.id not in result:
            result.append(role.id)
    if len(result) > maximum:
        raise ValueError(f"Choose up to {maximum} roles for this setting.")
    return result


def text(fields, key, previous, maximum):
    value = fields.get(key, previous)
    if not isinstance(value, str) or len(value) > maximum:
        raise ValueError(f"Keep {key.replace('_', ' ')} within {maximum} characters.")
    return value


def parse(feature, fields, previous, guild, *, preview=False):
    result = copy.deepcopy(previous)
    result["enabled"] = fields.get("enabled") == "on"
    if feature in {"confessions", "advice"}:
        from ky_bot.advice.store import validate as validate_advice
        from ky_bot.confessions.store import validate as validate_confession

        for key, maximum in (
            ("panel_title", 80),
            ("panel_text", 1000),
            ("introduction", 250),
            ("submit_label", 80),
            ("title", 80),
            ("footer_text", 200),
            ("header_title", 80),
            ("footer_image_text", 80),
        ):
            result[key] = text(fields, key, result[key], maximum)
        result["header_title"] = result["header_title"].upper()
        flags = ["approval", "logging", "sticky", "header_title_on_upload"]
        flags += (
            ["replies", "reports", "bans"]
            if feature == "confessions"
            else ["notifications", "response_approval"]
        )
        for key in flags:
            result[key] = fields.get(key) == "on"
        for key in ("cooldown", "max_length", "sticky_count"):
            result[key] = number(fields, key, result[key])
        for key in ("queue_channel", "log_channel"):
            result[key] = channel(guild, number(fields, key))
        if feature == "confessions":
            for key in ("allowed_roles", "blocked_roles"):
                result[key] = roles(fields, key, guild)
        else:
            result["access_channel"] = channel(guild, number(fields, "access_channel"))
            for key in ("access_role", "advice_role"):
                value = number(fields, key)
                if value and (guild.get_role(value) is None or guild.get_role(value).is_default()):
                    raise ValueError("Choose an advice role from this server.")
                result[key] = value
            for key, maximum in (("response_title", 80), ("panel_command_text", 500)):
                result[key] = text(fields, key, result[key], maximum)
            try:
                raw = fields.get("advice_sections", json.dumps(result["sections"]))
                if len(raw) > 50000:
                    raise ValueError
                result["sections"] = json.loads(raw)
            except (TypeError, ValueError):
                raise ValueError("Reload the access panel section editor.") from None
            if not isinstance(result["sections"], list):
                raise ValueError("Use a list of access panel sections.")
            result["section_styles"] = {
                k: v
                for k, v in result["section_styles"].items()
                if k in {str(i) for i in range(len(result["sections"]))}
            }
        for kind in ("header", "footer"):
            mode = fields.get(kind + "_mode", "custom" if result[kind] else "ky")
            if mode not in {"ky", "custom"}:
                raise ValueError("Choose KY BOT artwork or an uploaded image.")
            if mode == "ky":
                result[kind] = None
            upload = fields.get("image_" + kind)
            if isinstance(upload, web.FileField) and upload.filename:
                result[kind] = image_upload(upload.file.read(8 * 1024 * 1024 + 1))
            elif mode == "custom" and not result[kind]:
                raise ValueError("Upload your custom image first.")
        if fields.get("styling"):
            result = apply_styling(result, fields["styling"])
        validate = validate_advice if feature == "advice" else validate_confession
        if preview:
            switches = {
                key: result[key]
                for key in ["enabled", "approval", "reports", "logging"]
                + (["response_approval"] if feature == "advice" else [])
            }
            result = validate(result | dict.fromkeys(switches, False)) | switches
        else:
            result = validate(result)
    else:
        result["channel"] = channel(guild, number(fields, "channel"))
        if feature == "askdm":
            design = copy.deepcopy(result.get("design") or request_defaults())
            design["panel"] = parse_panel(fields, design["panel"])
            for key, (_, maximum) in TEXT.items():
                design[key] = text(fields, "request." + key, design[key], maximum)
            for prefix in ("request", "inbox"):
                design[prefix + "_emoji"] = emoji_value(
                    fields, "request." + prefix + "_emoji", guild
                )
                design[prefix + "_button_style"] = text(
                    fields,
                    "request." + prefix + "_button_style",
                    design[prefix + "_button_style"],
                    20,
                )
            result["design"] = validate_request(design)
            result["log_channel"] = channel(guild, number(fields, "log_channel"))
            result["public"] = fields.get("public") == "on"
            for key in (
                "sender_roles",
                "recipient_roles",
                "blocked_sender_roles",
                "blocked_recipient_roles",
            ):
                result[key] = roles(fields, key, guild, 10)
            if result["channel"] and result["channel"] == result["log_channel"]:
                raise ValueError("Use a separate staff-only log channel.")
            if (
                not preview
                and result["enabled"]
                and not all(result[key] for key in ("channel", "log_channel"))
            ):
                raise ValueError("Choose the request and staff log channels before enabling.")
        else:
            from ky_bot.media_removal.store import validate

            result["panel"] = parse_panel(fields, result["panel"])
            result["panel"]["sticky_every"] = 0
            for key, maximum in (
                ("button_label", 80),
                ("button_heading", 80),
                ("button_text", 1000),
            ):
                result[key] = text(fields, key, result[key], maximum)
            result["inline"] = fields.get("inline") == "on"
            if preview:
                result = validate(result | dict(enabled=False)) | dict(enabled=result["enabled"])
            else:
                result = validate(result)
    return result
