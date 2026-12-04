"""Welcome verification using the existing durable private-ticket infrastructure."""

import asyncio
import copy
import io
import logging
import time
import uuid

import discord
from discord.ext import commands, tasks

from ky_bot.errors import send_private
from ky_bot.log_style import send_log
from ky_bot.roles.service import Service
from ky_bot.tickets.threads import sync_access, validate_parent

from .model import design, live_routes
from .panels import VerifyButton, button, deliver
from .store import Store

log = logging.getLogger(__name__)


class Verification(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.roles = Service(bot, None)
        self.join_locks = {}

    @property
    def tickets(self):
        cog = self.bot.get_cog("Tickets")
        if cog is None:
            raise ValueError("Ticket tools are temporarily unavailable.")
        return cog

    async def cog_load(self):
        self.store = await Store.open(
            self.bot.settings.database_path, self.bot.settings.database_url
        )
        self.bot.add_dynamic_items(VerifyButton)
        self.join_delivery.start()

    async def cog_unload(self):
        self.join_delivery.cancel()
        self.bot.remove_dynamic_items(VerifyButton)
        await self.store.close()

    async def open_menu(self, i, *, command_center=None):
        from .views import open_menu

        await open_menu(self, i, command_center)

    async def access(self, i, token, *, staff=False):
        ticket = await self.tickets.store.get(token)
        if not ticket or not ticket.get("verification") or i.guild_id != ticket["guild"]:
            raise ValueError("This verification ticket is unavailable here.")
        member = await i.guild.fetch_member(i.user.id)
        if staff:
            if member.id == ticket["owner"] or not (
                member.guild_permissions.administrator
                or {r.id for r in member.roles}.intersection(ticket["settings"]["support_roles"])
            ):
                raise ValueError("Only the verification team can make this decision.")
        elif member.id != ticket["owner"]:
            raise ValueError("Only the newcomer can complete these steps.")
        if ticket.get("thread_archived_at") or ticket["state"] in {"failed", "deleted", "creating"}:
            raise ValueError(
                "This ticket is no longer active. Use the welcome panel to start again."
            )
        return ticket

    async def entry_role(self, member, config):
        if member.bot or member.guild_permissions.administrator:
            return
        if config["verified_role"] in {r.id for r in member.roles}:
            return
        roles = await self.roles.checked_roles(
            member.guild, None, [config["entry_role"]], public=True
        )
        if roles[0].id not in {r.id for r in member.roles}:
            await member.add_roles(*roles, atomic=True, reason="Welcome verification entry role")

    @commands.Cog.listener()
    async def on_member_join(self, member):
        if member.bot:
            return
        _, config = await self.store.config(member.guild.id)
        if config["enabled"]:
            await self.store.enqueue_join(member)
            await self.deliver_join(
                member.guild.id,
                member.id,
                member.joined_at.timestamp() if member.joined_at else None,
            )

    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel):
        _, config = await self.store.config(channel.guild.id)
        role = channel.guild.get_role(config["entry_role"])
        if config["enabled"] and role is not None:
            try:
                from .permissions import restrict_channel

                await restrict_channel(self, channel.guild, channel.id, role, False)
            except (discord.HTTPException, ValueError):
                log.exception("New channel %s needs newcomer access review", channel.id)

    async def deliver_join(self, guild_id, member_id, joined):
        async with self.join_locks.setdefault(guild_id, asyncio.Lock()):
            if await self.store.pending_join(guild_id, member_id, joined):
                await self._deliver_join(guild_id, member_id, joined)

    async def _deliver_join(self, guild_id, member_id, joined):
        try:
            guild = self.bot.get_guild(guild_id)
            if guild is None:
                return
            _, config = await self.store.config(guild_id)
            config = live_routes(config)
            try:
                member = await guild.fetch_member(member_id)
            except discord.NotFound:
                await self.store.finish_join(guild_id, member_id)
                return
            if config["enabled"] and (
                joined is None
                or member.joined_at is None
                or abs(member.joined_at.timestamp() - joined) < 1
            ):
                await self.entry_role(member, config)
                if config.get("initial_channel"):
                    await self.post_journey(guild, config, member=member, repost=True)
            await self.store.finish_join(guild_id, member_id)
        except (discord.HTTPException, ValueError) as error:
            await self.store.finish_join(guild_id, member_id, error=error)

    async def post_journey(self, guild, config, *, member=None, repost=False):
        old_channel, old_message = await self.store.journey_post(guild.id)
        if not config.get("initial_channel"):
            previous = guild.get_channel(old_channel) if old_message else None
            if previous:
                try:
                    await previous.get_partial_message(old_message).delete()
                except discord.NotFound:
                    pass
            if old_message:
                await self.store.save_journey_post(guild.id, 0, 0)
            return
        channel = guild.get_channel(config["initial_channel"])
        if channel is None:
            raise ValueError(
                "Restore the initial welcome channel before welcome delivery can continue."
            )
        message = await deliver(
            channel,
            "journey",
            config,
            guild,
            {"owner": member.id} if member else None,
            message=old_message if old_channel == channel.id and not repost else None,
        )
        await self.store.save_journey_post(guild.id, channel.id, message.id)
        if old_message and (old_channel, old_message) != (channel.id, message.id):
            previous = guild.get_channel(old_channel)
            if previous:
                try:
                    await previous.get_partial_message(old_message).delete()
                except discord.NotFound:
                    pass
                except discord.HTTPException:
                    log.warning("Could not remove previous welcome journey panel %s", old_message)

    @tasks.loop(seconds=60)
    async def join_delivery(self):
        try:
            for guild, member, joined in await self.store.joins():
                await self.deliver_join(guild, member, joined)
        except Exception:
            log.exception("Verification entry-role delivery will retry")

    @join_delivery.before_loop
    async def before_join_delivery(self):
        await self.bot.wait_until_ready()

    async def start(self, i, generation):
        _, current = await self.store.config(i.guild_id)
        current = live_routes(current)
        if not current["enabled"]:
            raise ValueError("New member entry is paused. Please contact an administrator.")
        if not current.get("require_staff", True):
            if (
                not i.message
                or i.message.id != current["panel"]
                or i.channel_id != current["panel_channel"]
            ):
                raise ValueError("Use the current welcome verification panel.")
            from .rules_only import enter

            return await enter(self, i, generation)
        async with self.tickets.lock(i.guild_id):
            _, config = await self.store.config(i.guild_id)
            config = live_routes(config)
            if (
                not config["enabled"]
                or generation != config["generation"]
                or (
                    not i.message
                    or i.message.id != config["panel"]
                    or i.channel_id != config["panel_channel"]
                )
            ):
                raise ValueError("Use the current welcome verification panel.")
            member = await i.guild.fetch_member(i.user.id)
            if (
                member.bot
                or member.guild_permissions.administrator
                or config["verified_role"] in {r.id for r in member.roles}
            ):
                raise ValueError("You already have access; this panel is for new members.")
            await self.entry_role(member, config)
            from .permissions import audit_member

            audit_member(await i.guild.fetch_member(member.id), config)
            parent = validate_parent(i.guild.get_channel(config["channel"]))
            validate_parent(parent, await i.guild.fetch_member(member.id))
            ticket, _ = await self.tickets.store.reserve_verification(
                i.guild_id, member.id, config, username=member.name
            )
            joined = member.joined_at.timestamp() if member.joined_at else 0
            prior = ticket["verification"].get("joined", joined)
            if prior and joined and abs(prior - joined) > 1:
                meta = copy.deepcopy(ticket["verification"])
                meta["outcome"] = "Cancelled · member rejoined"
                ticket = await self.tickets.store.update(ticket, verification=meta)
                if ticket["channel"]:
                    await self.archive(ticket, i.guild, "Previous membership ended")
                else:
                    await self.tickets.store.update(ticket, state="failed")
                    await self.tickets.store.release_verification(ticket)
                ticket, _ = await self.tickets.store.reserve_verification(
                    i.guild_id, member.id, config, username=member.name
                )
            if not ticket["verification"].get("joined"):
                meta = copy.deepcopy(ticket["verification"]) | dict(joined=joined)
                ticket = await self.tickets.store.update(ticket, verification=meta)
            if ticket["state"] == "creating":
                ticket = await self.create_thread(ticket, i.guild)
            channel = await self.tickets.get_channel(ticket)
            await send_private(i, f"Continue your welcome verification in {channel.mention}.")

    async def create_thread(self, ticket, guild):
        parent = validate_parent(guild.get_channel(ticket["verification"]["config"]["channel"]))
        channel = (
            await self.tickets.get_channel(ticket)
            if ticket["channel"]
            else next(
                (
                    thread
                    for thread in await guild.active_threads()
                    if thread.name == f"ky-ticket-{ticket['id']}"
                    and thread.owner_id == guild.me.id
                    and thread.parent_id == parent.id
                    and thread.type == discord.ChannelType.private_thread
                ),
                None,
            )
        )
        if channel is None:
            channel = await parent.create_thread(
                name=f"ky-ticket-{ticket['id']}",
                type=discord.ChannelType.private_thread,
                invitable=False,
                auto_archive_duration=10080,
                reason="Private newcomer verification",
            )
            ticket = await self.tickets.store.update(ticket, channel=channel.id)
        await sync_access(channel, ticket)
        await channel.edit(
            name=f"verification-{ticket['member_number']}-{ticket['owner_username']}"[:100]
        )
        ticket = await self.tickets.store.update(ticket, channel=channel.id, state="waiting_user")
        await self.refresh_intro(ticket, channel)
        return ticket

    async def refresh_intro(self, ticket, channel):
        _, config = await self.store.config(ticket["guild"])
        meta = copy.deepcopy(ticket["verification"])
        for index, (question, answer) in enumerate(ticket["answers"]):
            messages = meta.setdefault("answers_messages", [])
            if index < len(messages):
                continue
            text = (
                f"**{discord.utils.escape_markdown(question)}**\n"
                f"{discord.utils.escape_markdown(answer)}"
            )
            view = discord.ui.LayoutView(timeout=None)
            view.add_item(discord.ui.TextDisplay(text))
            message = await channel.send(view=view, allowed_mentions=discord.AllowedMentions.none())
            messages.append(message.id)
            ticket = await self.tickets.store.update(ticket, verification=meta)
        if meta["config"]["require_rules"]:
            rules = design(config, "entry_rules")
            message = await deliver(
                channel,
                "entry_rules",
                config,
                channel.guild,
                ticket,
                controls=[
                    button(
                        ticket["id"],
                        "ack",
                        rules,
                        label=rules["ack_label"],
                        disabled=meta["acknowledged"] or bool(meta["outcome"]),
                    )
                ],
                message=meta.get("rules_message"),
            )
            meta["rules_message"] = message.id
            ticket = await self.tickets.store.update(ticket, verification=meta)
        controls = []
        if meta["stage"] in {"review", "deciding", "completed"}:
            key = "ticket"
            controls.extend(
                [
                    button(
                        ticket["id"], "approve", label="Approve", disabled=meta["stage"] != "review"
                    ),
                    button(ticket["id"], "deny", label="Deny", disabled=meta["stage"] != "review"),
                ]
            )
            from ky_bot.tickets.views import TicketButton

            spec = design(config, "ticket")
            controls.append(
                TicketButton(
                    ticket["id"], "manage", label=spec["button_label"], emoji=spec["button_emoji"]
                )
            )
        else:
            key = "onboarding"
            controls.append(
                button(
                    ticket["id"],
                    "review",
                    design(config, key),
                    disabled=(meta["stage"] != "ready" or bool(meta["outcome"])),
                )
            )
        message = await deliver(
            channel,
            key,
            config,
            channel.guild,
            ticket,
            controls=controls,
            message=ticket.get("intro_message"),
        )
        meta["refresh_pending"] = False
        await self.tickets.store.update(
            ticket, intro_message=message.id, intro_sent=True, verification=meta
        )

    async def member_action(self, i, token, action, answers=None):
        async with self.tickets.lock(i.guild_id):
            ticket = await self.access(i, token)
            if i.channel_id != ticket["channel"]:
                raise ValueError("Complete these steps in your private verification thread.")
            meta = copy.deepcopy(ticket["verification"])
            if meta["stage"] not in {"rules", "ready"} or meta["outcome"]:
                raise ValueError(
                    "Your verification is already waiting for staff or has been decided."
                )
            if action == "ack":
                if not meta["config"]["require_rules"]:
                    raise ValueError("Rules acknowledgment is not required here.")
                meta.update(acknowledged=True, stage="ready", member_activity=time.time())
            elif action == "review":
                if meta["config"]["require_rules"] and not meta["acknowledged"]:
                    raise ValueError("Read and acknowledge the rules first.")
                questions = meta["config"].get("questions", [])
                if questions and answers is None:
                    raise ValueError("Complete the verification intake questions first.")
                if questions and (
                    len(answers) != len(questions) or any(not a.strip() for a in answers)
                ):
                    raise ValueError("Answer every intake question.")
                meta.update(stage="review", member_activity=time.time())
                if answers and any(len(answer) > 1000 for answer in answers):
                    raise ValueError("Keep each intake answer within 1,000 characters.")
            else:
                raise ValueError("Choose an available verification action.")
            meta["refresh_pending"] = True
            ticket = await self.tickets.store.update(
                ticket,
                verification=meta,
                state="waiting_staff" if meta["stage"] == "review" else "waiting_user",
                answers=list(zip(meta["config"].get("questions", []), answers or [])),
            )
            await self.refresh_intro(ticket, await self.tickets.get_channel(ticket))
        await send_private(
            i,
            "Rules acknowledged. You can now request staff review."
            if action == "ack"
            else "Your verification is ready for staff review.",
        )

    async def record_member_activity(self, message, ticket):
        if message.author.id == ticket["owner"] and not message.author.bot:
            meta = copy.deepcopy(ticket["verification"])
            meta["member_activity"] = time.time()
            await self.tickets.store.update(ticket, verification=meta, last_activity=time.time())

    async def decide(self, i, token, outcome, reason):
        async with self.tickets.lock(i.guild_id):
            ticket = await self.access(i, token, staff=True)
            meta = copy.deepcopy(ticket["verification"])
            if meta["stage"] != "review" or outcome not in {"approved", "denied"}:
                raise ValueError("This request is no longer waiting for a decision.")
            meta.update(
                stage="deciding",
                decision=outcome,
                decision_actor=i.user.id,
                decision_at=time.time(),
            )
            ticket = await self.tickets.store.update(ticket, verification=meta, reason=reason[:500])
            await self.finish_decision(ticket, i.guild)
        await send_private(i, "Decision saved. This completed ticket archives after 12 hours.")

    async def finish_decision(self, ticket, guild):
        meta = copy.deepcopy(ticket["verification"])
        if meta["decision"] == "approved":
            config = meta["config"]
            entry, verified = await self.roles.checked_roles(
                guild, None, [config["entry_role"], config["verified_role"]], public=True
            )
            member = await guild.fetch_member(ticket["owner"])
            joined = meta.get("joined", 0)
            if joined and member.joined_at and abs(member.joined_at.timestamp() - joined) > 1:
                meta["outcome"] = "Cancelled · member rejoined"
                ticket = await self.tickets.store.update(ticket, verification=meta)
                await self.archive(ticket, guild, "Previous membership ended")
                return
            if getattr(member, "pending", False):
                raise ValueError("The newcomer must finish Discord’s membership screening first.")
            if verified.id not in {r.id for r in member.roles}:
                await member.add_roles(verified, atomic=True, reason="Verification approved")
            # Grant first. Never strip the entry role after a failed grant.
            if entry.id in {r.id for r in member.roles}:
                await member.remove_roles(entry, atomic=True, reason="Verification approved")
        meta.update(
            stage="completed", outcome=meta["decision"], archive_at=meta["decision_at"] + 12 * 3600
        )
        meta["refresh_pending"] = True
        ticket = await self.tickets.store.update(ticket, verification=meta)
        await self.decision_message(ticket, guild)

    async def decision_message(self, ticket, guild):
        meta = copy.deepcopy(ticket["verification"])
        if meta["decision_message"]:
            return
        _, config = await self.store.config(guild.id)
        channel = await self.tickets.get_channel(ticket)
        destination = (
            meta["config"].get("landing_channel")
            if meta["outcome"] == "approved" and not live_routes(config).get("role_channel")
            else 0
        )
        controls = []
        if destination:
            spec = design(config, meta["outcome"])
            controls.append(
                discord.ui.Button(
                    label=spec["button_label"],
                    emoji=spec["button_emoji"],
                    url=f"https://discord.com/channels/{guild.id}/{destination}",
                )
            )
        message = await deliver(channel, meta["outcome"], config, guild, ticket, controls=controls)
        meta["decision_message"] = message.id
        ticket = await self.tickets.store.update(ticket, verification=meta)
        await self.refresh_intro(ticket, channel)

    async def return_to_panel(self, i, token):
        _, config = await self.store.config(i.guild_id)
        if token != config["generation"]:
            raise ValueError("Use the current welcome panel.")
        if not config.get("require_staff", True):
            return await send_private(
                i,
                f"[Return to verification](https://discord.com/channels/"
                f"{i.guild_id}/{config['panel_channel']}/{config['panel']})",
            )
        ticket = next(
            (
                t
                for t in await self.tickets.store.listed(i.guild_id)
                if t["owner"] == i.user.id
                and t.get("verification")
                and not t.get("thread_archived_at")
            ),
            None,
        )
        destination = ticket["channel"] if ticket else config["panel_channel"]
        suffix = "" if ticket else f"/{config['panel']}"
        await send_private(
            i,
            f"[Return to verification](https://discord.com/channels/{i.guild_id}/{destination}{suffix})",
        )

    async def publish_rules(self, guild, actor, expected, draft=None):
        """Publish permanent rules without enabling verification or changing channel access."""
        from ky_bot.confessions.command import destination

        from .model import rules_body, validate

        current, live = await self.store.config(guild.id)
        if current != expected:
            raise ValueError("Settings changed. Reload before publishing the rules.")
        config = copy.deepcopy(live)
        source = draft or config
        for key in ("rules_channel", "rules_list", "rules_list_style", "rules_marker"):
            config[key] = copy.deepcopy(source[key])
        config["panels"]["rules"] = copy.deepcopy(design(source, "rules", published=False))
        config["published_panels"]["rules"] = copy.deepcopy(config["panels"]["rules"])
        config["public_rules"] = True
        validate(config)
        body = rules_body(config)
        if not (
            body if body is not None else design(config, "rules")["appearance"]["body"]
        ).strip():
            raise ValueError("Add at least one rule before publishing.")
        target = destination(guild, config["rules_channel"])
        message = await deliver(
            target,
            "rules",
            config,
            guild,
            controls=[],
            message=config["rules_message"]
            if config["rules_message_channel"] == target.id
            else None,
        )
        config.update(rules_message=message.id, rules_message_channel=target.id)
        await self.store.save(guild.id, expected, config)
        return message

    async def archive(self, ticket, guild, reason):
        meta = copy.deepcopy(ticket["verification"])
        meta["archive_reason"] = reason
        ticket = await self.tickets.store.update(ticket, verification=meta)
        saved = meta["config"]
        if saved["log_enabled"] and not meta.get("transcript_message"):
            destination = guild.get_channel(saved["log_channel"])
            if not isinstance(destination, discord.TextChannel):
                raise ValueError("Restore the private verification log channel before archiving.")
            from .permissions import validate_log

            validate_log(destination, saved["staff_roles"])
            body = await self.tickets.transcript(ticket)
            upload = discord.File(
                io.BytesIO(body.encode()), filename=f"verification-{ticket['id']}.html"
            )
            try:
                message = await destination.send(
                    file=upload, allowed_mentions=discord.AllowedMentions.none()
                )
            finally:
                upload.close()
            meta["transcript_message"] = message.id
            ticket = await self.tickets.store.update(ticket, verification=meta)
        if saved["log_enabled"] and not meta["log_message"]:
            embed = discord.Embed(title="VERIFICATION", colour=0xBDC3CA)
            embed.add_field(name="Member", value=f"<@{ticket['owner']}>")
            embed.add_field(name="Outcome", value=meta["outcome"].title() or "Expired")
            embed.add_field(name="Archive reason", value=reason, inline=False)
            embed.add_field(
                name="Transcript",
                value=(
                    f"[View transcript](https://discord.com/channels/"
                    f"{guild.id}/{saved['log_channel']}/{meta['transcript_message']})"
                ),
                inline=False,
            )
            message = await send_log(guild.get_channel(saved["log_channel"]), embed)
            meta["log_message"] = message.id
            ticket = await self.tickets.store.update(ticket, verification=meta)
        channel = await self.tickets.get_channel(ticket)
        await channel.edit(locked=True, archived=True, reason=reason)
        meta["stage"] = "archived"
        ticket = await self.tickets.store.update(
            ticket,
            verification=meta,
            state="closed",
            closed_at=time.time(),
            thread_archived_at=time.time(),
        )
        await self.tickets.store.release_verification(ticket)
        if not meta["outcome"]:
            await self.expiration_dm(ticket, guild)

    async def expiration_dm(self, ticket, guild):
        meta = copy.deepcopy(ticket["verification"])
        if meta["dm_status"] in {"sent", "blocked"}:
            return
        _, config = await self.store.config(guild.id)
        saved = meta["config"]
        target = discord.ui.Button(
            label=design(config, "expired")["button_label"],
            url=(
                f"https://discord.com/channels/{guild.id}/{saved['panel_channel']}/{saved['panel']}"
            ),
        )
        try:
            member = await self.bot.fetch_user(ticket["owner"])
            await deliver(member, "expired", config, guild, ticket, controls=[target])
            meta["dm_status"] = "sent"
        except discord.Forbidden:
            meta["dm_status"] = "blocked"
        except discord.HTTPException:
            meta.update(dm_status="retry", retry_at=time.time() + 300)
        await self.tickets.store.update(ticket, verification=meta)

    async def maintain_ticket(self, ticket):
        if ticket["state"] in {"failed", "deleted"}:
            return
        guild = self.bot.get_guild(ticket["guild"])
        if guild is None:
            return
        meta = ticket["verification"]
        now = time.time()
        if ticket.get("thread_archived_at"):
            if not meta["outcome"] and now >= meta.get("retry_at", 0):
                await self.expiration_dm(ticket, guild)
            return
        if ticket["state"] == "creating":
            await self.create_thread(ticket, guild)
            return
        if meta["outcome"] and meta["outcome"] not in {"approved", "denied"}:
            await self.archive(ticket, guild, "Previous membership ended")
            return
        channel = await self.tickets.get_channel(ticket)
        if getattr(channel, "archived", False):
            await channel.edit(
                archived=False, locked=False, reason="Resume active welcome verification"
            )
        if not ticket.get("intro_sent") or meta.get("refresh_pending"):
            await sync_access(await self.tickets.get_channel(ticket), ticket)
            await self.refresh_intro(ticket, await self.tickets.get_channel(ticket))
            ticket = await self.tickets.store.get(ticket["id"])
            meta = ticket["verification"]
        if meta["stage"] == "deciding":
            await self.finish_decision(ticket, guild)
            return
        if meta["outcome"]:
            await self.decision_message(ticket, guild)
            ticket = await self.tickets.store.get(ticket["id"])
            meta = ticket["verification"]
            if now >= meta["archive_at"]:
                await self.archive(
                    ticket, guild, "Completed verification · 12 hours after decision"
                )
        elif not meta["member_activity"]:
            if now >= ticket["created"] + 86400:
                await self.archive(ticket, guild, "No newcomer response within 24 hours")
            elif (
                not meta["reminder_message"]
                and now >= ticket["created"] + meta["config"]["reminder_hours"] * 3600
            ):
                _, config = await self.store.config(guild.id)
                channel = await self.tickets.get_channel(ticket)
                spec = design(config, "reminder")
                control = discord.ui.Button(
                    label=spec["button_label"],
                    emoji=spec["button_emoji"],
                    url=f"https://discord.com/channels/{guild.id}/{ticket['channel']}",
                )
                message = await deliver(
                    channel, "reminder", config, guild, ticket, ping=True, controls=[control]
                )
                meta = copy.deepcopy(meta)
                meta["reminder_message"] = message.id
                await self.tickets.store.update(ticket, verification=meta)

    async def refresh_entry_panels(self, guild):
        """Refresh existing published messages after an entry-check switch changes."""
        _, config = await self.store.config(guild.id)
        config = live_routes(config)
        from .panels import render_panel

        initial_channel, initial_message = await self.store.journey_post(guild.id)
        for key, channel_id, message_id in (
            ("welcome", config["panel_channel"], config["panel"]),
            ("journey", initial_channel, initial_message),
        ):
            channel = guild.get_channel(channel_id) if channel_id else None
            if channel is None or not message_id:
                continue
            controls = (
                [button(config["generation"], "start", design(config, "welcome"))]
                if key == "welcome"
                else []
            )
            view, files = await asyncio.to_thread(
                render_panel, key, config, guild, controls=controls
            )
            try:
                await channel.get_partial_message(message_id).edit(
                    content=None,
                    embeds=[],
                    view=view,
                    attachments=files,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            except discord.NotFound:
                pass
            finally:
                view.stop()
                for file in files:
                    file.close()

    async def publish(self, guild, actor, revision, config, *, enable=True):
        from .permissions import validate_setup

        await validate_setup(self, guild, actor, config)
        config = copy.deepcopy(config)
        config["panels"].setdefault("entry_rules", design(config, "entry_rules", published=False))
        config["published_panels"] = copy.deepcopy(config["panels"])
        config["generation"] = config["generation"] or uuid.uuid4().hex
        config["journey_routes"] = {
            key: config[key]
            for key in ("initial_channel", "role_channel", "channel", "panel", "panel_channel")
        }
        # Validate every expanded design before changing any published messages.
        from .model import PANELS
        from .panels import render_panel

        for key in PANELS:
            view, files = await asyncio.to_thread(
                render_panel,
                key,
                config,
                guild,
                controls=[
                    button("0" * 32, "start"),
                    button("0" * 32, "ack"),
                    button("0" * 32, "review"),
                ],
            )
            for file in files:
                file.close()
            view.stop()
        channel = guild.get_channel(config["channel"])
        message = await deliver(
            channel,
            "welcome",
            config,
            guild,
            controls=[button(config["generation"], "start", design(config, "welcome"))],
            message=config["panel"] if config["panel_channel"] == channel.id else None,
        )
        config.update(panel=message.id, panel_channel=channel.id, enabled=enable)
        config["journey_routes"] = {
            key: config[key]
            for key in ("initial_channel", "role_channel", "channel", "panel", "panel_channel")
        }
        if config["public_rules"]:
            rules = guild.get_channel(config["rules_channel"])
            message = await deliver(
                rules,
                "rules",
                config,
                guild,
                controls=[],
                message=config["rules_message"]
                if config["rules_message_channel"] == rules.id
                else None,
            )
            config.update(rules_message=message.id, rules_message_channel=rules.id)
        await self.store.save(guild.id, revision, config)
        async with self.join_locks.setdefault(guild.id, asyncio.Lock()):
            await self.post_journey(guild, config)
        # Update existing verification routing and tools without touching support tickets.
        for ticket in await self.tickets.store.listed(guild.id):
            if not ticket.get("verification") or ticket.get("thread_archived_at"):
                continue
            async with self.tickets.lock(guild.id):
                ticket = await self.tickets.store.get(ticket["id"])
                if ticket["state"] in {"failed", "deleted", "creating"} or ticket.get(
                    "thread_archived_at"
                ):
                    continue
                meta = copy.deepcopy(ticket["verification"])
                meta["config"].update(
                    {
                        key: copy.deepcopy(config[key])
                        for key in ("staff_roles", "log_enabled", "log_channel")
                    }
                )
                meta["refresh_pending"] = True
                settings = ticket["settings"] | dict(
                    support_roles=config["staff_roles"],
                    manager_roles=config["staff_roles"],
                    approver_roles=config["staff_roles"],
                    saved_replies=copy.deepcopy(config["saved_replies"]),
                )
                ticket = await self.tickets.store.update(
                    ticket, settings=settings, verification=meta
                )
                channel = await self.tickets.get_channel(ticket)
                await sync_access(channel, ticket)
                await self.refresh_intro(ticket, channel)


async def setup(bot):
    await bot.add_cog(Verification(bot))
