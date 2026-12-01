"""Edit feature-owned log destinations using their existing settings and validators."""

import json
from html import escape

from ky_bot.admin_functions.autodelete.autodelete_logging import TYPES
from ky_bot.confessions.command import destination
from ky_bot.tickets.store import effective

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


async def targets(bot, guild, kind):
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
        sources = (channel.id for channel in guild.text_channels if channel.is_nsfw())
        read = logs.flash_config
    else:
        sources = sorted(logs.active_channels(guild.id))
        read = logs.config
    rows = []
    for source in sources:
        config = read(guild.id, source) or {}
        rows.append(
            (str(source), channel_label(guild, source), [config.get("destination")], config)
        )
    return cog, rows


def channel_label(guild, cid):
    channel = guild.get_channel(cid)
    return "#" + channel.name if channel else f"Channel {cid}"


async def destination_forms(bot, guild, kind):
    _, rows = await targets(bot, guild, kind)
    cards = []
    for key, label, selected, saved in rows:
        if kind in ("tickets", "transcripts"):
            options = "".join(
                option(channel.id, "#" + channel.name, channel.id in selected)
                for channel in guild.text_channels
            )
            fields = (
                '<label>Destinations<select name="channel" multiple size="5">'
                f"{options}</select></label>"
            )
            if key != "defaults":
                fields += (
                    '<label class="check"><input type="checkbox" name="inherit">'
                    " Inherit destination settings</label>"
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
            event_types = json.loads(saved["types"]) if saved.get("types") else TYPES
            options = "".join(
                option(key, label, key in event_types) for key, label in TYPES.items()
            )
            fields += (
                f'<label>Events<select name="events" multiple size="5">{options}</select></label>'
            )
        fields += f'<input type="hidden" name="target" value="{escape(key, quote=True)}">'
        cards.append(form("destination", escape(label), fields, "Save destinations"))
    return "".join(cards) or "<p>Set up this feature before choosing its log destination.</p>"


async def save_destination(bot, guild, kind, fields):
    cog, rows = await targets(bot, guild, kind)
    target = fields.get("target")
    if not isinstance(target, str) or target not in {key for key, *_ in rows}:
        raise ValueError("Choose a configured feature in this server.")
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
            permissions = guild.get_channel(source).permissions_for(guild.me)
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
