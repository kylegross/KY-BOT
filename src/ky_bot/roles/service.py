"""Reviewed role changes with current permissions, exact role endpoints and durable progress."""

import asyncio
import time

import discord

SENSITIVE = (
    "administrator",
    "manage_guild",
    "manage_roles",
    "manage_channels",
    "manage_webhooks",
    "ban_members",
    "kick_members",
    "moderate_members",
    "manage_messages",
    "manage_threads",
    "manage_events",
    "manage_expressions",
    "mention_everyone",
    "view_audit_log",
    "mute_members",
    "deafen_members",
    "move_members",
    "manage_nicknames",
)


def role_objects(guild, ids, actor, bot, *, public=False):
    if not ids or len(ids) > 25:
        raise ValueError("Choose between 1 and 25 roles.")
    result = []
    for role_id in dict.fromkeys(ids):
        role = guild.get_role(role_id)
        if role is None or role.is_default() or role.managed:
            raise ValueError(
                "Choose existing roles that are not managed by Discord or integrations."
            )
        if role >= bot.top_role:
            raise ValueError("Move KY BOT’s highest role above every selected role.")
        if actor is not None and actor.id != guild.owner_id and role >= actor.top_role:
            raise ValueError("Your highest role must be above every selected role.")
        if public and any(getattr(role.permissions, permission, False) for permission in SENSITIVE):
            raise ValueError(
                "Self-assign menus cannot offer roles with staff or management permissions."
            )
        result.append(role)
    return result


async def authority(guild, actor_id=None):
    if guild is None or guild.me is None:
        raise ValueError("Use Role Management inside a server.")
    bot = await guild.fetch_member(guild.me.id)
    actor = await guild.fetch_member(actor_id) if actor_id is not None else None
    # Fetch current positions and permissions before trusting selected role IDs.
    roles = {role.id: role for role in await guild.fetch_roles()}
    for member in (actor, bot):
        if member is not None:
            permissions = discord.Permissions.none()
            for role in member.roles:
                if role.id in roles:
                    permissions.value |= roles[role.id].permissions.value
            if actor is member and member.id != guild.owner_id and not permissions.administrator:
                raise ValueError("Administrator access is required for Role Management.")
            if bot is member and not (permissions.manage_roles or permissions.administrator):
                raise ValueError("KY BOT needs Manage Roles.")
    return actor, bot, roles


def selected(member, data):
    if data["kind"] == "humans" and member.bot or data["kind"] == "bots" and not member.bot:
        return False
    roles = {role.id for role in member.roles}
    if member.id in data.get("exclude_members", []) or roles & set(data.get("exclude_roles", [])):
        return False
    if data["scope"] == "selected":
        return member.id in data["members"]
    if data["scope"] == "roles":
        return bool(roles & set(data["filter_roles"]))
    return data["scope"] == "everyone"


async def change(member, roles, action, reason):
    present = {role.id for role in member.roles}
    changes = [role for role in roles if (role.id in present) == (action == "remove")]
    if not changes:
        return False
    method = member.remove_roles if action == "remove" else member.add_roles
    # Atomic endpoints modify only these roles; unrelated concurrent role edits are preserved.
    await method(*changes, reason=reason[:512], atomic=True)
    return True


class Service:
    def __init__(self, bot, store):
        self.bot, self.store = bot, store
        self.member_locks = {}

    def lock(self, guild, member):
        return self.member_locks.setdefault((guild, member), asyncio.Lock())

    async def checked_roles(self, guild, actor_id, ids, *, public=False):
        actor, bot, current = await authority(guild, actor_id)

        # Use fetched roles for hierarchy checks as the guild cache can lag a role edit.
        class Roles:
            owner_id = guild.owner_id

            def get_role(self, role_id):
                return current.get(role_id)

        for member in (actor, bot):
            if member is not None:
                # A small proxy keeps fresh role positions without mutating Discord's cache.
                from types import SimpleNamespace

                fresh = SimpleNamespace(
                    id=member.id,
                    top_role=max(current[role.id] for role in member.roles if role.id in current),
                )
                if member is actor:
                    actor_proxy = fresh
                else:
                    bot_proxy = fresh
        return role_objects(Roles(), ids, actor_proxy if actor else None, bot_proxy, public=public)

    async def preview(self, guild, actor, data):
        await self.checked_roles(guild, actor, data["roles"])
        if data["scope"] == "selected" and not data["members"]:
            raise ValueError("Choose at least one member.")
        if data["scope"] == "roles" and not data["filter_roles"]:
            raise ValueError("Choose the roles used to filter members.")
        targets = []
        if data["scope"] == "selected":
            for member_id in dict.fromkeys(data["members"]):
                try:
                    member = await guild.fetch_member(member_id)
                except discord.NotFound:
                    continue
                if selected(member, data):
                    targets.append(member.id)
        else:
            async for member in guild.fetch_members(limit=None):
                if selected(member, data):
                    targets.append(member.id)
        if not targets:
            raise ValueError("No members match these selections.")
        return data | dict(
            targets=targets, cursor=0, changed=0, skipped=0, failed=0, failures=[], error=""
        )

    async def run_batch(self, job):
        token, guild_id, actor, data, lease = job
        guild = self.bot.get_guild(guild_id)
        try:
            if guild is None:
                raise ValueError("KY BOT is no longer in this server.")
            for _ in range(10):
                if not await self.store.owns(token, lease):
                    break
                if data["cursor"] >= len(data["targets"]):
                    break
                # Recheck the initiating administrator and role hierarchy during long operations.
                roles = await self.checked_roles(guild, actor, data["roles"])
                member_id = data["targets"][data["cursor"]]
                async with self.lock(guild_id, member_id):
                    try:
                        member = await guild.fetch_member(member_id)
                        if (
                            not selected(member, data)
                            or member.pending
                            and data["action"] == "assign"
                        ):
                            data["skipped"] += 1
                        else:
                            changed = await change(
                                member,
                                roles,
                                data["action"],
                                f"KY BOT | Role Management by {actor} | {data['reason']}",
                            )
                            data["changed" if changed else "skipped"] += 1
                    except discord.NotFound:
                        data["skipped"] += 1
                    except discord.HTTPException as error:
                        data["failed"] += 1
                        data["failures"].append(member_id)
                        data["error"] = (
                            f"Discord error {error.status}; failed members can be retried."
                        )
                data["cursor"] += 1
                await self.store.progress(token, lease, data)
        except (ValueError, discord.HTTPException) as error:
            data["error"] = str(error)[:300]
            await self.store.cancel(guild_id, token)
        finally:
            await self.store.progress(
                token, lease, data, done=data["cursor"] >= len(data["targets"]), release=True
            )

    async def enqueue_join(self, member, *, screening_completed=False):
        _, config = await self.store.config(member.guild.id)
        joined = member.joined_at.timestamp() if member.joined_at else time.time()
        for rule in config["autoroles"]:
            if not rule["enabled"]:
                continue
            if screening_completed and not rule["screening"]:
                continue
            if rule["kind"] == "humans" and member.bot or rule["kind"] == "bots" and not member.bot:
                continue
            due = -1 if member.pending and rule["screening"] else time.time() + rule["delay"]
            await self.store.schedule(member.guild.id, member.id, rule["id"], joined, due)

    async def autorole(self, pending):
        guild_id, member_id, rule_id, joined, due = pending
        guild = self.bot.get_guild(guild_id)
        _, config = await self.store.config(guild_id)
        rule = next((item for item in config["autoroles"] if item["id"] == rule_id), None)
        if guild is None or rule is None or not rule["enabled"]:
            return await self.store.forget(guild_id, member_id, rule_id)
        try:
            async with self.lock(guild_id, member_id):
                member = await guild.fetch_member(member_id)
                if member.joined_at and abs(member.joined_at.timestamp() - joined) > 1:
                    return await self.store.forget(guild_id, member_id, rule_id)
                if member.pending and rule["screening"]:
                    return await self.store.schedule(
                        guild_id, member_id, rule_id, joined, -(time.time() + 30)
                    )
                # Waiting timers begin when screening completes, including after restarts.
                if due < 0:
                    return await self.store.schedule(
                        guild_id, member_id, rule_id, joined, time.time() + rule["delay"]
                    )
                roles = await self.checked_roles(guild, rule["actor"], rule["roles"])
                if set(rule["exclude_roles"]) & {role.id for role in member.roles}:
                    outcome = "Excluded"
                else:
                    applied = await change(member, roles, "assign", "KY BOT | Autoroles")
                    outcome = "Assigned" if applied else "Already assigned"
                await self.store.history(
                    guild_id,
                    rule["actor"],
                    "Autoroles",
                    dict(member=member_id, roles=rule["roles"], result=outcome),
                )
        except discord.NotFound:
            pass
        except (ValueError, discord.HTTPException) as error:
            await self.store.history(
                guild_id,
                rule["actor"],
                "Autoroles failed",
                dict(member=member_id, roles=rule["roles"], error=str(error)[:300]),
            )
        await self.store.forget(guild_id, member_id, rule_id)

    async def self_assign(self, interaction, panel_id, values):
        guild = interaction.guild
        if guild is None:
            raise ValueError("Use role menus inside their server.")
        async with self.lock(guild.id, interaction.user.id):
            _, config = await self.store.config(guild.id)
            panel = next((p for p in config["panels"] if p["id"] == panel_id), None)
            if (
                not panel
                or not panel["enabled"]
                or (
                    panel["message"] != interaction.message.id
                    or panel["channel"] != interaction.channel_id
                )
            ):
                raise ValueError(
                    "This role menu is no longer active. Ask an administrator to refresh it."
                )
            offer = panel.get("published", panel)
            if "categories" in offer:
                raise ValueError("This menu has been updated. Use its emoji choices instead.")
            if not set(values) <= set(offer["roles"]) or offer["single"] and len(values) > 1:
                raise ValueError("Choose only the roles offered by this menu.")
            roles = await self.checked_roles(guild, offer["actor"], offer["roles"], public=True)
            member = await guild.fetch_member(interaction.user.id)
            if member.pending:
                raise ValueError(
                    "Complete the server’s membership screening before choosing roles."
                )
            selected_roles = [role for role in roles if role.id in values]
            removed_roles = [role for role in roles if role.id not in values]
            try:
                await change(member, removed_roles, "remove", "KY BOT | Self-assign roles")
                if selected_roles:
                    await change(member, selected_roles, "assign", "KY BOT | Self-assign roles")
            except discord.HTTPException as error:
                await self.store.history(
                    guild.id,
                    member.id,
                    "Self-assign failed",
                    dict(
                        roles=values,
                        error=f"Discord error {error.status}; some changes may have applied.",
                    ),
                )
                raise ValueError(
                    "Some roles could not be updated. Review your roles and try again."
                )
            await self.store.history(guild.id, member.id, "Self-assign roles", dict(roles=values))

    async def role_offer(self, interaction, panel_id):
        if interaction.guild is None:
            raise ValueError("Use role menus inside their server.")
        _, config = await self.store.config(interaction.guild.id)
        panel = next((p for p in config["panels"] if p["id"] == panel_id), None)
        if (
            not panel
            or not panel["enabled"]
            or panel["message"] != interaction.message.id
            or (panel["channel"] != interaction.channel_id)
        ):
            raise ValueError(
                "This role menu is no longer active. Ask an administrator to refresh it."
            )
        offer = panel.get("published", panel)
        if "categories" not in offer:
            raise ValueError("Use this menu’s original role selector.")
        return offer

    async def role_choice(self, interaction, panel_id, choice_id, *, desired=None):
        guild = interaction.guild
        if guild is None:
            raise ValueError("Use role menus inside their server.")
        async with self.lock(guild.id, interaction.user.id):
            offer = await self.role_offer(interaction, panel_id)
            group, selected_choice = next(
                (
                    (group, item)
                    for group in offer["categories"]
                    for item in group["choices"]
                    if item["id"] == choice_id
                ),
                (None, None),
            )
            if selected_choice is None:
                raise ValueError("Choose a role offered by this menu.")
            roles = await self.checked_roles(guild, offer["actor"], offer["roles"], public=True)
            member = await guild.fetch_member(interaction.user.id)
            present = {role.id for role in member.roles}
            if member.pending:
                raise ValueError("Complete membership screening before choosing roles.")
            if member.bot and offer.get("exclude_bots", True):
                raise ValueError("This menu is for human members.")
            if set(offer.get("blocked_roles", [])) & present or (
                offer.get("required_roles") and not set(offer["required_roles"]) & present
            ):
                raise ValueError("You do not meet this menu’s role requirements.")
            target = next(role for role in roles if role.id == selected_choice["role"])
            assign = target.id not in present if desired is None else desired
            try:
                if assign:
                    await change(member, [target], "assign", "KY BOT | Self-assign choice")
                    if group["single"]:
                        others = {item["role"] for item in group["choices"]} - {target.id}
                        await change(
                            member,
                            [role for role in roles if role.id in others],
                            "remove",
                            "KY BOT | Single-choice category",
                        )
                else:
                    await change(member, [target], "remove", "KY BOT | Self-assign choice")
            except discord.HTTPException as error:
                await self.store.history(
                    guild.id,
                    member.id,
                    "Self-assign failed",
                    dict(
                        roles=[target.id], error=f"Discord error {error.status}; retry this choice."
                    ),
                )
                raise ValueError(
                    "Discord could not finish this role change. Please try again."
                ) from error
            await self.store.history(
                guild.id,
                member.id,
                "Self-assign roles",
                dict(
                    panel=panel_id,
                    category=group["id"],
                    roles=[target.id],
                    action="assign" if assign else "remove",
                ),
            )
            return assign
