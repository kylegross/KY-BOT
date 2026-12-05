"""Guild-scoped Leveling dashboard over the native XP store, rewards and card renderer."""

import asyncio
import base64
import copy
import json
import secrets
from html import escape
from types import SimpleNamespace
from urllib.parse import urlencode

import discord
from aiohttp import web

from ky_bot.leveling.artwork import announcement, level_card
from ky_bot.leveling.service import role_allowed
from ky_bot.leveling.store import MAX_LEVEL, MAX_XP, level_for, threshold, validate
from ky_bot.leveling.styling import validate as validate_styling

from . import ROOT, STATIC
from .automation import digest
from .automation_drafts import Drafts
from .checklists import number
from .tickets import submitted

BASE = ROOT + "manage/{guild:[0-9]{1,20}}/leveling"
VIEWS = {
    "setup": "XP Setup",
    "rewards": "Role Rewards",
    "messages": "Level-Up Messages",
    "leaderboard": "Leaderboard",
    "members": "Member XP",
}
SETUP_FIELDS = {
    "enabled",
    "message_enabled",
    "message_min",
    "message_max",
    "message_cooldown",
    "voice_enabled",
    "voice_xp",
    "voice_interval",
    "excluded_channels",
    "excluded_roles",
}
MESSAGE_FIELDS = {
    "announcement_channel",
    "card_title",
    "announcement_text",
    "card_height",
    "title_size",
    "name_size",
    "card_styling",
}
EXCLUSION_TYPES = {
    discord.ChannelType.text,
    discord.ChannelType.voice,
    discord.ChannelType.forum,
    discord.ChannelType.stage_voice,
}


def integer(value, name, low=0, high=2**63 - 1):
    try:
        result = int(value)
    except (ValueError, TypeError):
        raise ValueError(f"Enter a whole number for {name}.") from None
    if not low <= result <= high:
        raise ValueError(f"{name}: use a whole number from {low:,} to {high:,}.")
    return result


def parse(fields, state, view):
    state = copy.deepcopy(state)
    value = state["config"]
    if view == "setup":
        for key in ("enabled", "message_enabled", "voice_enabled"):
            value[key] = fields.get(key) == "on"
        for key in ("message_min", "message_max", "message_cooldown", "voice_xp", "voice_interval"):
            value[key] = integer(fields.get(key, value[key]), key.replace("_", " "))
        for key in ("excluded_channels", "excluded_roles"):
            value[key] = list(dict.fromkeys(number(v) for v in fields.getall(key, []) if v))
    elif view == "rewards":
        raw = fields.get("rewards", "{}")
        if not isinstance(raw, str) or len(raw) > 8000:
            raise ValueError("Reload the role rewards editor.")
        try:
            value["rewards"] = json.loads(raw)
        except ValueError:
            raise ValueError("Reload the role rewards editor.") from None
        if isinstance(value["rewards"], dict):
            value["rewards"] = {
                key: integer(role, "reward role", 1) for key, role in value["rewards"].items()
            }
    elif view == "messages":
        for key in ("card_title", "announcement_text"):
            value[key] = str(fields.get(key, value[key])).strip()
        for key in ("card_height", "title_size", "name_size"):
            value[key] = integer(fields.get(key, value[key]), key.replace("_", " "))
        state["announcements"] = fields.get("announcements") == "on"
        value["announcement_channel"] = (
            number(fields.get("announcement_channel"), optional=True)
            if state["announcements"]
            else None
        )
        if fields.get("styling_changed") == "1":
            value["card_styling"] = validate_styling(fields.get("styling"))
            if value["card_styling"] is None:
                raise ValueError("Choose a card palette before saving.")
    else:
        raise ValueError("Choose a Leveling configuration view.")
    state["config"] = validate(value)
    return state


class DashboardLeveling:
    def __init__(self, center):
        self.center = center
        self.locks = {}

    @property
    def drafts(self):
        return Drafts(self.center.bot.server_settings.repository.connection)

    def cog(self):
        cog = self.center.bot.get_cog("Leveling")
        if cog is None or not getattr(cog, "store", None):
            raise web.HTTPServiceUnavailable(text="Leveling is temporarily unavailable.")
        return cog

    def register(self, router):
        router.add_get(ROOT + "leveling.js", self.script)
        router.add_get(BASE, self.page)
        router.add_post(BASE, self.save)
        router.add_post(BASE + "/preview", self.preview)

    async def script(self, request):
        return web.FileResponse(STATIC / "leveling.js")

    def origin(self, request):
        if request.headers.get("Origin") != self.center.dashboard.settings.origin:
            raise web.HTTPForbidden()

    @staticmethod
    def view(value):
        if not isinstance(value, str) or value not in VIEWS:
            raise ValueError("Choose an existing Leveling view.")
        return value

    async def load(self, guild, member, view):
        revision, config = await self.cog().store.config(guild.id)
        current = digest([revision, config])
        draft = await self.drafts.get(guild.id, member.id, "leveling-" + view, 0)
        state = (
            draft["data"]
            if draft
            else dict(config=config, announcements=bool(config["announcement_channel"]))
        )
        return revision, config, draft, copy.deepcopy(state), draft["source"] if draft else current

    @staticmethod
    def check(fields, revision, config, draft, source):
        if fields.get("draft_revision", "") != (draft["revision"] if draft else ""):
            raise ValueError("This private draft changed in another tab. Reload before continuing.")
        if fields.get("source") != source or source != digest([revision, config]):
            raise ValueError(
                "Leveling settings changed. Discard a saved draft and reload before saving."
            )

    def scope(self, guild, value, view, *, applying=False, state=None, actor=None):
        if view == "setup":
            for ident in value["excluded_channels"]:
                channel = guild.get_channel(ident)
                if (
                    channel is None
                    or channel.guild.id != guild.id
                    or channel.type not in EXCLUSION_TYPES
                ):
                    raise ValueError(
                        "Choose existing text, voice, forum or stage channels in this server."
                    )
            if any(guild.get_role(ident) is None for ident in value["excluded_roles"]):
                raise ValueError("Choose excluded roles belonging to this server.")
        if view == "rewards":
            for ident in value["rewards"].values():
                role = guild.get_role(ident)
                if role is None or role.guild.id != guild.id:
                    raise ValueError("Choose reward roles belonging to this server.")
                if applying:
                    role_allowed(guild, role)
        if view == "messages":
            ident = value["announcement_channel"]
            if applying and state["announcements"] and not ident:
                raise ValueError("Choose an announcement channel or turn off announcements.")
            if ident:
                channel = guild.get_channel(ident)
                if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
                    raise ValueError("Choose an existing text channel in this server.")
                if actor is not None and not channel.permissions_for(actor).view_channel:
                    raise ValueError("You can no longer view the announcement channel.")

    async def card_preview(self, config):
        raw = await asyncio.to_thread(level_card, "EXAMPLE MEMBER", 1, "EXAMPLE", None, config)
        image = "data:image/png;base64," + base64.b64encode(raw).decode()
        text = announcement(
            config, SimpleNamespace(mention="@Example member", display_name="Example member"), 1
        )
        return (
            '<p class="leveling-announcement">'
            + escape(text)
            + "</p>"
            + (
                f'<img class="leveling-card" src="{image}" '
                'alt="Sample level-up card for an example member">'
            )
        )

    async def page(self, request):
        guild, member = await self.center.administrator(request)
        view = request.query.get("view", "setup")
        try:
            self.view(view)
            from .leveling_editor import configuration, leaderboard, member_editor

            if view in {"setup", "rewards", "messages"}:
                revision, config, draft, state, source = await self.load(guild, member, view)
                content = await configuration(self, guild, view, draft, state, source)
                notice = request.query.get("notice", "")
                if source != digest([revision, config]):
                    notice = "Draft is out of date. Discard it to load the latest settings."
            elif view == "leaderboard":
                page = integer(request.query.get("page", "0"), "page", high=1000000000)
                ranking = await self.cog().store.leaderboard(guild.id, page)
                content = await leaderboard(self, guild, ranking)
                notice = request.query.get("notice", "")
            else:
                ident = number(
                    request.query.get("member_id") or request.query.get("member"), optional=True
                )
                target = await self.cog().service.resolve_member(guild, ident) if ident else None
                xp = await self.cog().store.member_xp(guild.id, ident) if target else 0
                content = member_editor(guild, target, xp)
                notice = request.query.get("notice", "")
            return self.layout(guild, member, view, content, notice=notice)
        except (ValueError, discord.HTTPException) as error:
            return self.layout(guild, member, view, "", notice=str(error), error=True)

    def layout(self, guild, member, view, content, *, notice="", error=False):
        from .leveling_editor import navigation

        return self.center.layout(
            guild,
            member.id,
            "leveling",
            navigation(view) + '<section class="leveling-editor" '
            f'data-leveling-editor data-base="{ROOT}manage/{guild.id}/leveling">'
            + content
            + '<p data-leveling-status class="leveling-status" '
            'role="status" aria-live="polite"></p>' + "</section>",
            notice=notice,
            error=error,
        )

    async def preview(self, request):
        guild, member = await self.center.administrator(request)
        self.origin(request)
        try:
            async with submitted(request) as fields:
                view = self.view(fields.get("view", "messages"))
                if view != "messages":
                    raise ValueError("Choose Level-Up Messages to preview a card.")
                revision, config, draft, state, source = await self.load(guild, member, view)
                self.check(fields, revision, config, draft, source)
                state = parse(fields, state, view)
                self.scope(guild, state["config"], view, state=state, actor=member)
                return web.json_response(dict(html=await self.card_preview(state["config"])))
        except (ValueError, discord.HTTPException) as error:
            return web.json_response(dict(error=str(error)), status=400)

    async def save(self, request):
        guild, member = await self.center.administrator(request)
        self.origin(request)
        try:
            async with submitted(request) as fields:
                async with self.locks.setdefault(guild.id, asyncio.Lock()):
                    action = fields.get("action", "")
                    if action in {"review-adjustment", "confirm-adjustment"}:
                        return await self.adjustment(guild, member, fields)
                    view = self.view(fields.get("view", "setup"))
                    if view not in {"setup", "rewards", "messages"}:
                        raise ValueError("Choose an editable Leveling view.")
                    revision, config, draft, state, source = await self.load(guild, member, view)
                    if action == "discard":
                        if not draft or fields.get("draft_revision") != draft["revision"]:
                            raise ValueError("Reload before discarding the current private draft.")
                        await self.drafts.delete(
                            guild.id, member.id, "leveling-" + view, 0, draft["revision"]
                        )
                        return self.redirect(
                            guild, view, "Private draft discarded. Live settings are unchanged."
                        )
                    if action not in {"draft", "apply"}:
                        raise ValueError("Choose Save Draft or Save & Apply.")
                    self.check(fields, revision, config, draft, source)
                    state = parse(fields, state, view)
                    value = state["config"]
                    self.scope(
                        guild, value, view, applying=action == "apply", state=state, actor=member
                    )
                    if view == "messages":
                        await self.card_preview(value)
                        if action == "apply" and value["announcement_channel"]:
                            await self.center.bot.server_settings.validate_channel(
                                guild, value["announcement_channel"], require_images=True
                            )
                    if action == "draft":
                        await self.drafts.save(
                            guild.id,
                            member.id,
                            "leveling-" + view,
                            0,
                            draft["revision"] if draft else "",
                            source,
                            state,
                        )
                        return self.redirect(
                            guild, view, "Private draft saved. Live settings are unchanged."
                        )
                    keys = (
                        SETUP_FIELDS
                        if view == "setup"
                        else MESSAGE_FIELDS
                        if view == "messages"
                        else {"rewards"}
                    )
                    await self.cog().store.configure(
                        guild.id, revision, **{key: value[key] for key in keys}
                    )
                    self.cog().service.invalidate_voice(guild.id)
                    if draft:
                        await self.drafts.delete(
                            guild.id, member.id, "leveling-" + view, 0, draft["revision"]
                        )
                    notice = "Leveling settings applied. Existing XP and member roles are kept."
                    if view == "messages" and value["card_styling"]:
                        from .styling import save_palettes

                        try:
                            await save_palettes(self.center.bot, guild.id, value["card_styling"])
                        except ValueError:
                            notice += " Shared color name conflict; the card keeps its palette."
                    return self.redirect(guild, view, notice)
        except (ValueError, discord.HTTPException) as error:
            return web.json_response(dict(error=str(error)), status=400)

    async def adjustment(self, guild, member, fields):
        from .leveling_editor import adjustment_review

        if fields.get("action") == "review-adjustment":
            ident = number(fields.get("member"))
            target = await self.cog().service.resolve_member(guild, ident)
            action = fields.get("adjustment")
            if action not in {"add", "remove", "level"}:
                raise ValueError("Choose Add XP, Remove XP, or Set level.")
            amount = integer(
                fields.get("amount"),
                "adjustment",
                0 if action == "level" else 1,
                MAX_LEVEL if action == "level" else MAX_XP,
            )
            revision, _ = await self.cog().store.config(guild.id)
            before = await self.cog().store.member_xp(guild.id, ident)
            after = (
                threshold(amount)
                if action == "level"
                else (min(MAX_XP, before + amount) if action == "add" else max(0, before - amount))
            )
            value = dict(
                kind="leveling-adjustment",
                member=ident,
                adjustment=action,
                amount=amount,
                before=before,
                after=after,
                revision=revision,
                operation=secrets.randbits(62) + 1,
            )
            token = await self.drafts.review(guild.id, member.id, value)
            return web.json_response(
                dict(review_html=adjustment_review(guild, target, token, value))
            )
        token = fields.get("review", "")
        try:
            value = await self.drafts.reviewed(token, guild.id, member.id)
        except ValueError:
            raise ValueError(
                "This XP adjustment review expired or was used. Review it again."
            ) from None
        if value.get("kind") != "leveling-adjustment" or fields.get("confirm") != "adjust":
            raise ValueError("Review and explicitly confirm this XP adjustment.")
        await self.cog().service.resolve_member(guild, value["member"])
        try:
            await self.drafts.claim(token, guild.id, member.id)
        except ValueError:
            raise ValueError(
                "This XP adjustment was already confirmed or expired. Review it again."
            ) from None
        result = await self.cog().service.adjust_member(
            guild,
            value["member"],
            value["adjustment"],
            value["amount"],
            actor=member.id,
            operation=value["operation"],
            expected=(value["before"], value["revision"]),
        )
        return self.redirect(
            guild,
            "members",
            f"Member XP updated: {result['before_xp']:,} → "
            f"{result['xp']:,} XP · Level {level_for(result['xp'])}.",
            member=value["member"],
        )

    @staticmethod
    def redirect(guild, view, notice, **extra):
        return web.HTTPSeeOther(
            ROOT
            + f"manage/{guild.id}/leveling?"
            + urlencode(dict(view=view, notice=notice, **extra))
        )
