"""Entry-role gating without changing access for established members."""

import discord

from ky_bot.tickets.threads import validate_parent


def allowed_channels(config):
    return ({config["channel"], config.get("initial_channel", 0)} - {0}) | (
        {config["rules_channel"]}
        if config["public_rules"]
        else {config["rules_message_channel"]}
        if config.get("rules_message")
        else set()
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
    entry, _ = await cog.roles.checked_roles(
        guild, actor.id, [config["entry_role"], config["verified_role"]], public=True
    )
    if config["entry_role"] == config["verified_role"]:
        raise ValueError("Choose different entry and verified roles.")
    if (
        config["entry_role"] in config["staff_roles"]
        or config["verified_role"] in config["staff_roles"]
    ):
        raise ValueError("Member roles cannot also be verification staff roles.")
    parent = guild.get_channel(config["channel"])
    if config.get("require_staff", True):
        parent = validate_parent(parent)
    else:
        from ky_bot.confessions.command import destination

        parent = destination(guild, config["channel"])
    for key in config["staff_roles"]:
        role = guild.get_role(key)
        if role is None or role.is_default():
            raise ValueError("Reselect the verification staff roles.")
        if config.get("require_staff", True):
            validate_parent(parent, role)
    for channel in await channel_records(guild):
        if channel["type"] in {4, 20}:
            continue
        permitted = int(channel["id"]) in allowed_channels(config)
        if entry_can_view(channel, guild, entry) is not permitted:
            detail = (
                "can still view a channel outside the welcome setup"
                if not permitted
                else "cannot view a selected welcome channel"
            )
            name = discord.utils.escape_markdown(channel.get("name") or "Unnamed channel")
            raise ValueError(
                f"Newcomer access needs attention: <@&{entry.id}> {detail}: "
                f"**#{name}** (channel ID: {channel['id']}). "
                "Go to Roles & Access → Apply access, then try again. "
                "This protects access before entry; it does not turn on staff verification."
            )
    if config["public_rules"]:
        channel = guild.get_channel(config["rules_channel"])
        if not isinstance(channel, discord.TextChannel) or channel.id == parent.id:
            raise ValueError("Choose a separate text channel for optional permanent rules.")
    if config["log_enabled"]:
        validate_log(guild.get_channel(config["log_channel"]), config["staff_roles"])


async def apply_gate(cog, guild, actor, config):
    """Change only the selected entry-role overwrite; never edit categories."""
    validate_destinations(guild, config)
    entry, _ = await cog.roles.checked_roles(
        guild, actor.id, [config["entry_role"], config["verified_role"]], public=True
    )
    if entry.id == config["verified_role"]:
        raise ValueError("Choose different entry and verified roles.")
    if {entry.id, config["verified_role"]} & set(config["staff_roles"]):
        raise ValueError("Member roles cannot also be verification staff roles.")
    if not isinstance(guild.get_channel(config["channel"]), discord.TextChannel):
        raise ValueError("Choose the welcome verification channel first.")
    allowed = allowed_channels(config)
    for channel in await channel_records(guild):
        if channel["type"] in {4, 20}:
            continue
        ident = int(channel["id"])
        await restrict_channel(cog, guild, ident, entry, ident in allowed, actor.id)


async def channel_records(guild):
    # Server Hub (type 20) is a Discord-managed page, not a role-gated channel.
    # Guild.fetch_channels constructs library channel classes and crashes on
    # newer Discord channel types. Inspect every REST record without dropping
    # unsupported types from the access check or applying a full-channel edit.
    return await guild._state.http.get_all_guild_channels(guild.id)


def entry_can_view(channel, guild, entry):
    """Evaluate fresh channel overwrites instead of demanding bot-created overrides."""
    value = guild.default_role.permissions.value | entry.permissions.value
    if discord.Permissions(value).administrator:
        return True
    overwrites = permission_snapshot(channel)
    for ident in (guild.id, entry.id):
        allow, deny = overwrites.get("role:" + str(ident), (0, 0))
        value = (value & ~deny) | allow
    return discord.Permissions(value).view_channel


def entry_overwrite(channel, role_id):
    allow, deny = permission_snapshot(channel).get("role:" + str(role_id), (0, 0))
    return discord.PermissionOverwrite.from_pair(
        discord.Permissions(allow), discord.Permissions(deny)
    )


def permission_snapshot(channel):
    if "permission_overwrites" not in channel:
        raise ValueError(
            "Discord did not return this channel's permissions. No update was attempted."
        )
    # The public mapping omits uncached members; retain every REST target.
    return {
        ("role:" if int(overwrite["type"]) == 0 else "member:") + str(overwrite["id"]): [
            int(overwrite.get("allow", 0)),
            int(overwrite.get("deny", 0)),
        ]
        for overwrite in channel.get("permission_overwrites", ())
    }


async def restrict_channel(cog, guild, channel_id, entry, allowed, actor_id=None):
    """Persist a fresh snapshot, PUT one role, then verify all other targets."""
    http = guild._state.http
    channel = await http.get_channel(channel_id)
    if int(channel.get("guild_id", guild.id)) != guild.id:
        raise ValueError("The channel no longer belongs to this server.")
    if channel["type"] in {4, 20}:
        return
    before = permission_snapshot(channel)
    overwrite = entry_overwrite(channel, entry.id)
    overwrite.view_channel = allowed
    if allowed:
        overwrite.read_message_history = True
        overwrite.send_messages = False
        overwrite.send_messages_in_threads = True
    if channel["type"] in (2, 13):
        overwrite.connect = False
    if overwrite.pair() == entry_overwrite(channel, entry.id).pair():
        return
    token = await cog.store.record_permission_change(
        guild.id, channel_id, entry.id, actor_id, before
    )
    # This uses PUT /channels/{channel}/permissions/{entry-role}; no full
    # channel overwrite map, category edit, or permission-sync request is sent.
    allow, deny = overwrite.pair()
    await http.edit_channel_permissions(
        channel_id,
        entry.id,
        str(allow.value),
        str(deny.value),
        0,
        reason="Welcome verification: Unverified role only",
    )
    after = permission_snapshot(await http.get_channel(channel_id))
    key = "role:" + str(entry.id)
    unchanged = {k: v for k, v in before.items() if k != key} == {
        k: v for k, v in after.items() if k != key
    }
    expected = [permission.value for permission in overwrite.pair()]
    success = unchanged and after.get(key) == expected
    await cog.store.finish_permission_change(token, after, "verified" if success else "conflict")
    if not success:
        raise ValueError(
            f"Permission verification failed for channel {channel_id}. Stopped further changes. "
            "The before/after records were saved; no automatic rollback was attempted."
        )


def audit_member(member, config):
    """Another explicit role allow can override an entry-role deny in Discord."""
    leaks = [
        c
        for c in member.guild.channels
        # Category visibility alone grants no access to its children. The gate
        # intentionally updates child channels only, preserving category settings.
        if getattr(getattr(c, "type", None), "value", getattr(c, "type", None)) not in {4, 20}
        and c.id not in allowed_channels(config)
        and c.permissions_for(member).view_channel
    ]
    if leaks:
        raise ValueError(
            "A member role overrides newcomer access restrictions. Ask an administrator "
            "to review Roles & Access before continuing."
        )
