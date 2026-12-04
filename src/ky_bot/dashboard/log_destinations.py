"""Edit feature-owned log destinations using their existing settings and validators."""

import json
from html import escape

from ky_bot.admin_functions.autodelete.autodelete_logging import TYPES
from ky_bot.confessions.command import destination
from ky_bot.services.log_exclusions import configured_destinations
from ky_bot.tickets.store import effective

from .channel_picker import channel_picker
from .command_center import channel_select, form, option, snowflake

COGS = {
    "advice": "Advice",
    "confessions": "Confessions",
    "askdm": "AskDM",
    "checklists": "Checklists",
    "tickets": "Tickets",
    "transcripts": "Tickets",
    "automation": "AutoDelete",
    "flash": "AutoDelete",
}


async def reserved_destinations(bot, guild, kind, saved):
    if kind not in ("flash", "automation") or saved is None:
        return set()
    destinations = await configured_destinations(bot, guild.id, saved)
    return set().union(*destinations.values())


def flash_sources(guild, logs):
    return {
        channel.id: config
        for channel in guild.text_channels
        if (config := logs.flash_config(guild.id, channel.id)) is not None
    }


def available_flash_sources(guild, logs, reserved):
    existing = flash_sources(guild, logs)
    blocked = set(reserved) | {config["destination"] for config in existing.values()}
    return [
        channel
        for channel in guild.text_channels
        if channel.is_nsfw() and channel.id not in existing and channel.id not in blocked
    ]


async def targets(bot, guild, kind, reserved=()):
    cog = bot.get_cog(COGS[kind])
    if cog is None:
        return cog, []
    if kind in ("advice", "confessions"):
        return cog, [
            (str(cid), channel_label(guild, cid), [config["log_channel"]], config)
            for _, cid, config in await cog.store.channels(guild.id)
        ]
    if kind == "askdm":
        _, config = await cog.store.config(guild.id)
        return cog, [("request", "Staff log", [config["log_channel"]], config)]
    if kind == "checklists":
        return cog, [
            (str(row["channel"]), row["name"], [row["log_channel"]], row)
            for row in cog.service.store.boards()
            if row["guild"] == guild.id
        ]
    if kind in ("tickets", "transcripts"):
        _, config = await cog.store.config(guild.id)
        key = "log_channels" if kind == "tickets" else "transcript_channels"
        rows = [("defaults", "Server defaults", config["defaults"].get(key, []), {})]
        for group in ("panels", "types"):
            rows.extend(
                (f"{group}:{token}", row["name"], row.get("overrides", {}).get(key, []), {})
                for token, row in config[group].items()
            )
        return cog, rows
    logs = cog.service.logs
    if kind == "flash":
        configs = flash_sources(guild, logs)
        sources = configs
    else:
        sources = sorted(logs.active_channels(guild.id))
    rows = []
    for source in sources:
        config = (configs[source] if kind == "flash" else logs.config(guild.id, source)) or {}
        if not config and source in reserved:
            continue
        rows.append(
            (str(source), channel_label(guild, source), [config.get("destination")], config)
        )
    return cog, rows


def channel_label(guild, cid):
    channel = guild.get_channel(cid)
    return "#" + channel.name if channel else f"Channel {cid}"


def event_fields(saved):
    event_types = json.loads(saved["types"]) if saved.get("types") else TYPES
    options = "".join(option(key, label, key in event_types) for key, label in TYPES.items())
    return f'<label>Events<select name="events" multiple size="5">{options}</select></label>'


async def destination_forms(bot, guild, kind, selected_source="", *, saved=None):
    reserved = await reserved_destinations(bot, guild, kind, saved)
    cog, rows = await targets(bot, guild, kind, reserved)
    add_source = ""
    if kind == "flash" and cog is not None:
        candidates = available_flash_sources(guild, cog.service.logs, reserved)
        if candidates:
            fields = (
                '<input type="hidden" name="new_source" value="1">'
                + channel_picker(
                    guild,
                    "Flash source channel",
                    name="target",
                    channels=candidates,
                    required=True,
                    placeholder="Choose where flashes happen",
                )
                + channel_picker(
                    guild,
                    "Staff log destination",
                    channels=(channel for channel in guild.text_channels if channel.is_nsfw()),
                    required=True,
                    placeholder="Choose a staff log channel",
                )
                + '<label class="check"><input type="checkbox" name="enabled" checked>'
                " Enable logging</label>" + event_fields({})
            )
            add_source = form("destination", "Add Flash Source", fields, "Add source")
    cards = []
    for key, label, selected, saved in rows:
        if kind in ("tickets", "transcripts"):
            fields = channel_picker(guild, "Destinations", selected, multiple=True)
            if key != "defaults":
                fields += (
                    '<label class="check"><input type="checkbox" name="inherit">'
                    " Inherit destination settings</label>"
                )
        elif kind in ("flash", "automation"):
            available = (
                channel
                for channel in guild.text_channels
                if str(channel.id) != key and (kind != "flash" or channel.is_nsfw())
            )
            fields = channel_picker(
                guild,
                "Send logs to",
                selected,
                channels=available,
                required=True,
                placeholder="Choose a text channel",
            )
        else:
            fields = channel_select(
                guild,
                "Send logs to",
                selected[0] if selected else None,
                disable=kind not in ("flash", "automation"),
            )
        if kind in ("flash", "automation", "advice", "confessions"):
            enabled = " checked" if saved.get("logging", saved.get("enabled")) else ""
            fields += (
                f'<label class="check"><input type="checkbox" name="enabled"{enabled}>'
                " Enable logging</label>"
            )
        if kind in ("flash", "automation"):
            fields += event_fields(saved)
        fields += f'<input type="hidden" name="target" value="{escape(key, quote=True)}">'
        context = (
            f'<p class="log-destination-context">{escape(label)}</p>'
            if kind in ("tickets", "transcripts")
            else ""
        )
        card = form("destination", "Log Destination", context + fields, "Save destinations")
        if key.isdecimal():
            card = f'<div data-source-card="{key}">{card}</div>'
        cards.append(card)
    if not cards:
        return add_source or "<p>Set up this feature before choosing its log destination.</p>"
    if kind in ("flash", "automation", "advice", "confessions", "checklists"):
        sources = {int(key) for key, *_ in rows}
        active = [cid for cid in sources if str(cid) == selected_source]
        picker = channel_picker(
            guild,
            "Source channel",
            active,
            channels=(ch for ch in guild.text_channels if ch.id in sources),
            placeholder="Choose a source channel",
        )
        explanation = {
            "flash": "Choose the channel where flashes happen. "
            "Its staff log channel is set separately.",
            "automation": "These logs are for channels with an active AutoDelete rule. "
            "They track selected message and reaction events. An enabled NSFW Flash log "
            "takes precedence for the same channel.",
        }.get(kind, "")
        description = f"<p>{explanation}</p>" if explanation else ""
        return (
            '<div class="log-source-group" data-log-sources><section class="setting">'
            f"<h2>Source Channel</h2>{description}{picker}</section>"
            f"{''.join(cards)}</div>{add_source}"
        )
    return "".join(cards)


async def save_destination(bot, guild, kind, fields, *, saved=None):
    reserved = await reserved_destinations(bot, guild, kind, saved)
    cog, rows = await targets(bot, guild, kind, reserved)
    target = fields.get("target")
    if kind == "flash" and cog is not None and fields.get("new_source") == "1":
        allowed = {
            str(channel.id)
            for channel in available_flash_sources(guild, cog.service.logs, reserved)
        }
    else:
        allowed = {key for key, *_ in rows}
    if not isinstance(target, str) or target not in allowed:
        raise ValueError("Choose an eligible source in this server.")
    channels = list(
        dict.fromkeys(snowflake(value) for value in fields.getall("channel", []) if value)
    )
    if kind in ("tickets", "transcripts"):
        revision, config = await cog.store.config(guild.id)
        key = "log_channels" if kind == "tickets" else "transcript_channels"
        if target == "defaults":
            config["defaults"][key] = channels
        else:
            group, token = target.split(":", 1)
            overrides = config[group][token].setdefault("overrides", {})
            if "inherit" in fields:
                overrides.pop(key, None)
            else:
                overrides[key] = channels
        for cid in channels:
            cog.validate_log_destination(guild.get_channel(cid))
        for type_id, entry in config["types"].items():
            if not entry["enabled"]:
                continue
            for panel_id in (None, *config["panels"]):
                settings = effective(config, type_id, panel_id)
                for cid in settings[key]:
                    await cog.validate_log(guild.get_channel(cid), settings)
        await cog.store.configure(guild.id, revision, config)
        return
    if len(channels) > 1:
        raise ValueError("Choose one destination.")
    cid = channels[0] if channels else 0
    channel = destination(guild, cid, private=kind in ("advice", "confessions")) if cid else None
    if kind in ("advice", "confessions"):
        source = snowflake(target)
        if kind == "advice":
            async with cog.store.lock:
                revision, config = await cog.store._config(guild.id, source)
        else:
            revision, config = await cog.store.config(guild.id, source)
        if cid and cid in (source, config.get("queue_channel"), config.get("access_channel")):
            raise ValueError("Choose a separate author log channel.")
        if "enabled" in fields and not cid:
            raise ValueError("Choose a private destination before enabling author logs.")
        changes = {"log_channel": cid, "logging": "enabled" in fields}
        await cog.store.configure(guild.id, source, revision, **changes)
    elif kind == "askdm":
        revision, config = await cog.store.config(guild.id)
        if cid:
            await cog.check_channel(channel, logs=True)
        await cog.store.configure(guild.id, revision, log_channel=cid)
    elif kind == "checklists":
        if channel:
            cog.service.check_permissions(channel, logs=True)
        cog.service.store.update_board(snowflake(target), log_channel=cid)
    else:
        source = snowflake(target)
        if not channel or cid == source:
            raise ValueError("Choose a separate log channel.")
        logs = cog.service.logs
        event_types = fields.getall("events", [])
        enabled = "enabled" in fields
        if kind == "flash":
            flash = bot.get_cog("NSFWFlashLogs")
            if flash is None:
                raise ValueError("NSFW Flash Logs is unavailable.")
            await flash.destination(guild.id, cid, source)
            source_channel = guild.get_channel(source)
            if enabled and not source_channel.is_nsfw():
                raise ValueError(
                    "Enable age restriction on the source before turning on Flash logs."
                )
            permissions = source_channel.permissions_for(guild.me)
            if enabled and not (permissions.view_channel and permissions.read_message_history):
                raise ValueError(
                    "KY BOT needs View Channel and Read Message History in the source."
                )
            logs.save_flash(guild.id, source, cid, event_types, enabled)
        else:
            row = logs.config(guild.id, source) or {}
            logs.save(
                guild.id,
                source,
                cid,
                event_types,
                row.get("title"),
                row.get("color"),
                enabled,
            )
