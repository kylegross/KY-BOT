"""Entry-role gating without changing access for established members."""

import discord

from ky_bot.tickets.threads import validate_parent


def allowed_channels(config):
    return ({config["channel"], config.get("initial_channel", 0)} - {0}) | (
        {config["rules_channel"]} if config["public_rules"] else set()
    )


def validate_destinations(guild, config):
    for key in ("initial_channel", "role_channel", "landing_channel"):
        if not config.get(key):
            continue
        channel = guild.get_channel(config[key])
        if not isinstance(channel, discord.TextChannel):
            raise ValueError("Choose a text channel in this server for each welcome destination.")
        if key == "initial_channel":
            if channel.id == config["channel"]:
                raise ValueError("Choose separate initial welcome and verification channels.")
            permissions = channel.permissions_for(guild.me)
            if not all(
                getattr(permissions, p)
                for p in (
                    "view_channel",
                    "send_messages",
                    "attach_files",
                    "embed_links",
                    "read_message_history",
                )
            ):
                raise ValueError(
                    "KY BOT needs viewing, sending, history, embeds and files "
                    "in the initial welcome channel."
                )
        if key == "role_channel" and channel.id in allowed_channels(config):
            raise ValueError(
                "Choose a role-selection channel separate from newcomer welcome and rules channels."
            )


def validate_log(channel, roles):
    if not isinstance(channel, discord.TextChannel):
        raise ValueError("Choose a private text channel for verification logs.")
    guild = channel.guild
    if channel.permissions_for(guild.default_role).view_channel:
        raise ValueError("Verification logs must be hidden from @everyone.")
    for target, overwrite in channel.overwrites.items():
        if overwrite.view_channel is not True or target.id in {*roles, guild.me.id}:
            continue
        if isinstance(target, discord.Role) and target.permissions.administrator:
            continue
        if isinstance(target, discord.Member) and target.guild_permissions.administrator:
            continue
        raise ValueError("Remove non-staff viewing permissions from the verification log channel.")
    permissions = channel.permissions_for(guild.me)
    if not all(
        getattr(permissions, p)
        for p in (
            "view_channel",
            "send_messages",
            "attach_files",
            "embed_links",
            "read_message_history",
        )
    ):
        raise ValueError(
            "KY BOT needs viewing, sending, history, embeds and file access in the log channel."
        )


async def validate_setup(cog, guild, actor, config):
    validate_destinations(guild, config)
    from .model import design, rules_body

    rules = rules_body(config)
    if (config["require_rules"] or config["public_rules"]) and not (
        rules
        if rules is not None
        else design(config, "rules", published=False)["appearance"]["body"]
    ).strip():
        raise ValueError(
            "Add at least one rule before enabling the rules check or reference panel."
        )
    await cog.roles.checked_roles(
        guild, actor.id, [config["entry_role"], config["verified_role"]], public=True
    )
    if config["entry_role"] == config["verified_role"]:
        raise ValueError("Choose different entry and verified roles.")
    if (
        config["entry_role"] in config["staff_roles"]
        or config["verified_role"] in config["staff_roles"]
    ):
        raise ValueError("Member roles cannot also be verification staff roles.")
    parent = validate_parent(guild.get_channel(config["channel"]))
    for key in config["staff_roles"]:
        role = guild.get_role(key)
        if role is None or role.is_default():
            raise ValueError("Reselect the verification staff roles.")
        validate_parent(parent, role)
    entry = guild.get_role(config["entry_role"])
    for channel in guild.channels:
        permitted = channel.id in allowed_channels(config)
        if channel.overwrites_for(entry).view_channel is not permitted:
            raise ValueError("Apply Roles & Access permissions before enabling verification.")
    if config["public_rules"]:
        channel = guild.get_channel(config["rules_channel"])
        if not isinstance(channel, discord.TextChannel) or channel.id == parent.id:
            raise ValueError("Choose a separate text channel for optional permanent rules.")
    if config["log_enabled"]:
        validate_log(guild.get_channel(config["log_channel"]), config["staff_roles"])


async def apply_gate(cog, guild, actor, config):
    validate_destinations(guild, config)
    roles = await cog.roles.checked_roles(
        guild, actor.id, [config["entry_role"], config["verified_role"]], public=True
    )
    entry = roles[0]
    if not guild.me.guild_permissions.manage_channels:
        raise ValueError("KY BOT needs Manage Channels to set up newcomer access.")
    if not isinstance(guild.get_channel(config["channel"]), discord.TextChannel):
        raise ValueError("Choose the welcome verification channel first.")
    for channel in guild.channels:
        allowed = channel.id in allowed_channels(config)
        overwrite = channel.overwrites_for(entry)
        overwrite.view_channel = allowed
        overwrite.send_messages = False
        overwrite.create_public_threads = False
        overwrite.create_private_threads = False
        overwrite.send_messages_in_threads = allowed
        overwrite.read_message_history = allowed
        if isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            overwrite.connect = False
        await channel.set_permissions(
            entry, overwrite=overwrite, reason="Welcome verification newcomer access"
        )


def audit_member(member, config):
    """Another explicit role allow can override an entry-role deny in Discord."""
    leaks = [
        c
        for c in member.guild.channels
        if c.id not in allowed_channels(config) and c.permissions_for(member).view_channel
    ]
    if leaks:
        raise ValueError(
            "A member role overrides newcomer access restrictions. Ask an administrator "
            "to review Roles & Access before continuing."
        )
