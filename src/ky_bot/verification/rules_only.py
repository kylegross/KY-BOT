"""Explicit rules acceptance grants membership without creating a ticket."""

import asyncio
import copy

import discord

from ky_bot.errors import send_private
from ky_bot.log_style import send_log

from .model import design, live_routes
from .panels import button, render_panel
from .permissions import audit_member, validate_log


async def enter(cog, i, generation, *, accepted=False):
    async with cog.join_locks.setdefault(i.guild_id, asyncio.Lock()):
        _, config = await cog.store.config(i.guild_id)
        config = live_routes(config)
        if not config["enabled"]:
            raise ValueError("New member entry is paused. Please contact an administrator.")
        if (
            not config["enabled"]
            or config.get("require_staff", True)
            or generation != config["generation"]
        ):
            raise ValueError("Welcome settings changed. Use the current welcome panel.")
        member = await i.guild.fetch_member(i.user.id)
        if member.bot or member.guild_permissions.administrator:
            raise ValueError("This welcome panel is for new members.")
        ids = {role.id for role in member.roles}
        joined = member.joined_at.timestamp() if member.joined_at else 0
        record = await cog.store.rules_acceptance(i.guild_id, member.id, generation, joined)
        if config["verified_role"] in ids and not (record and config["entry_role"] in ids):
            return await send_private(i, "You already have access to the server.")
        if not record:
            await cog.entry_role(member, config)
            member = await i.guild.fetch_member(member.id)
            ids = {role.id for role in member.roles}
            audit_member(member, config)
        if not accepted and config["require_rules"]:
            spec = design(config, "entry_rules")
            view, files = render_panel(
                "entry_rules",
                config,
                i.guild,
                controls=[button(generation, "accept", spec, label=spec["ack_label"])],
            )
            try:
                return await i.followup.send(
                    view=view,
                    files=files,
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            finally:
                view.stop()
                for file in files:
                    file.close()
        if config["log_enabled"]:
            validate_log(i.guild.get_channel(config["log_channel"]), config["staff_roles"])
        entry, verified = await cog.roles.checked_roles(
            i.guild, None, [config["entry_role"], config["verified_role"]], public=True
        )
        await cog.store.rules_acceptance(
            i.guild_id, member.id, generation, joined, state="accepted"
        )
        if verified.id not in ids:
            await member.add_roles(
                verified,
                atomic=True,
                reason=(
                    "Server rules accepted"
                    if config["require_rules"]
                    else "Welcome entry completed"
                ),
            )
        if entry.id in {role.id for role in member.roles}:
            await member.remove_roles(
                entry,
                atomic=True,
                reason=(
                    "Server rules accepted"
                    if config["require_rules"]
                    else "Welcome entry completed"
                ),
            )
        await cog.store.rules_acceptance(
            i.guild_id, member.id, generation, joined, state="completed"
        )
        if config["log_enabled"] and not (record and record[1] == "completed"):
            embed = discord.Embed(title="VERIFICATION", colour=0xBDC3CA)
            embed.add_field(name="Member", value=member.mention)
            embed.add_field(
                name="Outcome",
                value=(
                    "Rules accepted · entry granted" if config["require_rules"] else "Entry granted"
                ),
                inline=False,
            )
            await send_log(i.guild.get_channel(config["log_channel"]), embed)
        # The same customizable success panel and post-verification role link.
        sample = dict(
            owner=member.id, verification=dict(config=copy.deepcopy(config), outcome="approved")
        )
        view, files = render_panel("approved", config, i.guild, sample)
        try:
            await i.followup.send(
                view=view,
                files=files,
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        finally:
            view.stop()
            for file in files:
                file.close()
