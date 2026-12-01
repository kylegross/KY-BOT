"""Source-channel exclusions shared by Discord menus and web settings."""

import discord

LOG_TYPES = {
    "server": "Server Events",
    "members": "Members & Invites",
    "flash": "NSFW Flash Logs",
    "confessions": "Confession Author Logs",
    "advice": "Advice Author Logs",
    "askdm": "Ask to DM/FR Logs",
    "checklists": "Checklist Completion Logs",
    "tickets": "Ticket Activity Logs",
    "transcripts": "Ticket Transcripts",
    "automation": "Automation Activity Logs",
}
CHANNEL_TYPES = (
    discord.ChannelType.text,
    discord.ChannelType.category,
    discord.ChannelType.forum,
    discord.ChannelType.voice,
    discord.ChannelType.stage_voice,
)


async def configured_destinations(bot, guild_id, settings):
    destinations = {kind: set() for kind in LOG_TYPES}
    if settings.log_channel_id:
        destinations["server"].add(settings.log_channel_id)
    if settings.member_log_channel_id:
        destinations["members"].add(settings.member_log_channel_id)
    for kind, cog_name in (("advice", "Advice"), ("confessions", "Confessions")):
        if (cog := bot.get_cog(cog_name)) is not None:
            destinations[kind].update(
                config["log_channel"]
                for _, _, config in await cog.store.channels(guild_id)
                if config["log_channel"]
            )
    if (cog := bot.get_cog("AskDM")) is not None:
        _, config = await cog.store.config(guild_id)
        if config["log_channel"]:
            destinations["askdm"].add(config["log_channel"])
    if (cog := bot.get_cog("Checklists")) is not None:
        destinations["checklists"].update(
            board["log_channel"]
            for board in cog.service.store.boards()
            if board["guild"] == guild_id and board["log_channel"]
        )
    if (cog := bot.get_cog("Tickets")) is not None:
        _, config = await cog.store.config(guild_id)
        if config["types"]:
            groups = [config["defaults"]] + [
                entry.get("overrides", {})
                for group in ("panels", "types")
                for entry in config[group].values()
            ]
            for kind, key in (("tickets", "log_channels"), ("transcripts", "transcript_channels")):
                destinations[kind].update(
                    cid for group in groups for cid in group.get(key, []) if cid
                )
    if (cog := bot.get_cog("AutoDelete")) is not None:
        destinations.update(cog.service.logs.log_destinations(guild_id))
    return destinations


async def excluded(bot, guild_id, kind, source_id):
    """Check the source, its thread parent, and its category when available."""
    service = getattr(bot, "server_settings", None)
    if not source_id or service is None:
        return False
    channels = await service.repository.get_log_exclusions(guild_id, kind)
    if not channels:
        return False
    if source_id in channels:
        return True
    guild = bot.get_guild(guild_id)
    if guild is None:
        return False
    source = guild.get_channel_or_thread(source_id)
    if source is None:
        try:
            source = await bot.fetch_channel(source_id)
        except (discord.NotFound, discord.Forbidden):
            return False
        if getattr(getattr(source, "guild", None), "id", None) != guild_id:
            return False
    parent = getattr(source, "parent", None)
    parent_id = getattr(source, "parent_id", None)
    if parent_id in channels or getattr(source, "category_id", None) in channels:
        return True
    if parent is None and parent_id:
        parent = guild.get_channel(parent_id)
    return getattr(parent, "category_id", None) in channels
