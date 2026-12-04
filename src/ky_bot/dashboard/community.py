"""Guild-authorized Community Features views over existing native feature services."""

import asyncio
import copy
import re
from html import escape
from types import SimpleNamespace
from urllib.parse import urlencode

import discord
from aiohttp import web

from . import ROOT, STATIC
from .community_config import channel, number, parse, text
from .community_drafts import Drafts
from .community_editor import FEATURES, editor, navigation
from .role_editor import preview_html
from .roles import hidden, select
from .styling import save_palettes
from .tickets import submitted

TOKEN = re.compile(r"[a-f0-9]{32}\Z")


async def receipt(*args, **kwargs):
    """Native service acknowledgements are displayed by the dashboard response."""


def interaction(guild, member):
    return SimpleNamespace(
        guild=guild,
        guild_id=guild.id,
        user=member,
        message=None,
        response=SimpleNamespace(is_done=lambda: True, defer=receipt),
        followup=SimpleNamespace(send=receipt),
    )


class DashboardCommunity:
    def __init__(self, center):
        self.center = center
        self.locks = {}

    def register(self, router):
        router.add_get(ROOT + "community.js", self.script)
        for key in FEATURES:
            base = ROOT + "manage/{guild:[0-9]{1,20}}/community-" + key
            router.add_get(base, self.page)
            router.add_post(base, self.save)
            router.add_post(base + "/preview", self.preview)

    async def script(self, request):
        return web.FileResponse(STATIC / "community.js")

    @staticmethod
    def feature(request):
        return request.path.rstrip("/").removesuffix("/preview").rsplit("/community-", 1)[1]

    def cog(self, feature):
        cog = self.center.bot.get_cog(FEATURES[feature][1])
        if cog is None:
            raise web.HTTPServiceUnavailable(
                text=FEATURES[feature][0] + " is temporarily unavailable."
            )
        return cog

    def origin(self, request):
        if request.headers.get("Origin") != self.center.dashboard.settings.origin:
            raise web.HTTPForbidden()

    async def load(self, guild, feature, entry):
        if feature in {"confessions", "advice"}:
            if entry:
                channel(guild, entry)
            return await self.cog(feature).store.config(guild.id, entry)
        if entry:
            raise ValueError("Choose this server’s feature settings.")
        return await self.cog(feature).store.config(guild.id)

    @staticmethod
    def working(live, draft):
        value = copy.deepcopy(draft["data"] if draft else live)
        for key in ("message", "published_channel", "panel_channel", "retired_panels"):
            if key in live:
                value[key] = live[key]
        if isinstance(live.get("panel"), int):
            value["panel"] = live["panel"]
        return value

    async def palettes(self, guild):
        repository = getattr(getattr(self.center.bot, "server_settings", None), "repository", None)
        return await repository.get_palettes(guild) if repository else {}

    def layout(self, guild, member, feature, content, notice="", error=False):
        return self.center.layout(
            guild, member.id, "community-" + feature, content, notice=notice, error=error
        )

    async def page(self, request):
        guild, member = await self.center.administrator(request)
        feature, entry, view = self.feature(request), 0, request.query.get("view", "setup")
        try:
            entry = number(request.query, "entry")
            revision, live = await self.load(guild, feature, entry)
            draft = await Drafts(self.cog(feature).store, feature).get(guild.id, entry)
            if view == "setup":
                config = self.working(live, draft)
                channels = (
                    await self.cog(feature).store.channels(guild.id)
                    if feature in {"confessions", "advice"}
                    else []
                )
                if feature in {"confessions", "advice"}:
                    known = {row[1] for row in channels}
                    for cid in await Drafts(self.cog(feature).store, feature).entries(guild.id):
                        if cid not in known and guild.get_channel(cid):
                            channels.append((guild.id, cid, {}))
                content = editor(
                    guild,
                    feature,
                    entry,
                    config,
                    revision,
                    draft,
                    channels,
                    await self.palettes(guild.id),
                )
            elif view == "access" and feature == "advice":
                content = self.access_review(guild, entry, revision, live)
            elif view in {"queue", "reports", "bans"} and feature in {"confessions", "advice"}:
                if feature == "advice" and view != "queue":
                    raise web.HTTPNotFound()
                content = await self.moderation(guild, feature, entry, view, request.query)
            else:
                raise web.HTTPNotFound()
            notice = request.query.get("notice", "")
            if draft and draft["base_revision"] != revision:
                notice = (
                    "Live settings changed since this draft. Review all settings before publishing."
                )
            return self.layout(guild, member, feature, content, notice)
        except ValueError as error:
            return self.layout(
                guild, member, feature, navigation(feature, entry, view), str(error), True
            )

    async def parsed(self, guild, feature, fields, *, preview=False):
        entry = number(fields, "entry")
        if feature in {"confessions", "advice"} and not entry:
            entry = channel(guild, number(fields, "channel"))
        revision, live = await self.load(guild, feature, entry)
        draft = await Drafts(self.cog(feature).store, feature).get(guild.id, entry)
        value = await asyncio.to_thread(
            parse, feature, fields, self.working(live, draft), guild, preview=preview
        )
        return entry, revision, value

    async def preview(self, request):
        self.origin(request)
        guild, member = await self.center.administrator(request)
        feature = self.feature(request)
        try:
            async with submitted(request) as fields:
                entry, _, config = await self.parsed(guild, feature, fields, preview=True)
                view, files = await self.render_preview(
                    guild, member, feature, entry, config, fields.get("surface", "entry")
                )
                try:
                    return web.json_response(
                        dict(
                            html=preview_html(view, files),
                            color=str(view.children[0].accent_colour),
                        )
                    )
                finally:
                    view.stop()
                    for file in files:
                        file.close()
        except (ValueError, TypeError, KeyError, IndexError) as error:
            return web.json_response(dict(error=str(error)), status=400)

    async def render_preview(self, guild, member, feature, entry, config, surface):
        return await asyncio.to_thread(
            self._render_preview, guild, member, feature, entry, config, surface
        )

    def _render_preview(self, guild, member, feature, entry, config, surface):
        if feature == "askdm":
            from ky_bot.askdm.design import customize, defaults
            from ky_bot.askdm.views import Form, Inbox, PublicPanel

            if surface == "entry":
                view = PublicPanel(self.cog(feature))
            elif surface == "form":
                view = Form(self.cog(feature), member.id, guild.id)
            elif surface == "inbox":
                view = Inbox(self.cog(feature), guild.id, member.id, [])
            else:
                raise ValueError("Choose a supported request preview.")
            files = customize(view, config.get("design") or defaults())
        elif feature == "media-removal":
            from ky_bot.media_removal.views import render_panel

            if surface == "entry":
                view, files = render_panel(guild.id, config, preview=True)
            elif surface in {"confirm", "result"}:
                from ky_bot.custom_embeds.model import render

                data = copy.deepcopy(config["panel"])
                data.update(
                    title="CONFIRM YOUR MEDIA CLEANUP"
                    if surface == "confirm"
                    else "CLEANUP STATUS",
                    body=(
                        "Your own uploaded image/video posts and their captions will be removed. "
                        "Text-only messages and other excluded content stay. Deletion is permanent."
                        if surface == "confirm"
                        else "Your cleanup result appears here."
                    ),
                    sections=[],
                )
                view, files = render(data)
                view.children[0].add_item(
                    discord.ui.ActionRow(
                        discord.ui.Button(
                            label="Delete my media" if surface == "confirm" else "Return to panel",
                            disabled=True,
                        )
                    )
                )
            else:
                raise ValueError("Choose a supported cleanup preview.")
        else:
            example = dict(
                id="a" * 32,
                guild=guild.id,
                channel=entry,
                author=member.id,
                parent="b" * 32 if surface in {"reply", "response"} else None,
                state="published",
                body="Your anonymous submission appears here.",
                data=dict(number=1, parent_number=1),
            )
            if feature == "advice":
                from ky_bot.advice.panels import access_panel, post_panel, submission_panel

                if surface == "access":
                    view = access_panel(entry, config, preview=True)
                elif surface == "entry":
                    view = submission_panel(entry, config, preview=True)
                elif surface in {"post", "response"}:
                    view = post_panel(example, config)
                else:
                    raise ValueError("Choose a supported advice preview.")
                files = view.uploads()
            else:
                from ky_bot.confessions.cards import Card, post_card, uploads
                from ky_bot.confessions.command import Action

                if surface == "entry":
                    view = Card(
                        config,
                        config["panel_title"],
                        config["panel_text"],
                        submission_prompt=True,
                        buttons=[Action(entry, "submit", label=config["submit_label"])],
                    )
                elif surface == "post":
                    view = post_card(config, example)
                elif surface == "reply":
                    detail = (
                        "-# Administrator approval is on. Administrators can see your identity "
                        "in the private review queue."
                        if config["approval"]
                        else None
                    )
                    view = Card(
                        config,
                        "ANONYMOUS REPLY",
                        "Your words get the spotlight—your name "
                        "and avatar stay off the public post.",
                        detail=detail,
                    )
                else:
                    raise ValueError("Choose a supported confession preview.")
                files = uploads(config, view)
        for item in view.walk_children():
            control = getattr(item, "item", item)
            if hasattr(control, "disabled"):
                control.disabled = True
        return view, files

    async def preflight(self, guild, member, feature, entry, config):
        from ky_bot.confessions.command import destination

        if feature in {"confessions", "advice"}:
            if not entry:
                raise ValueError("Choose the feature’s channel before saving a draft.")
            destination(guild, entry)
            for key in ("log_channel", "queue_channel"):
                if config[key]:
                    if config[key] in {entry, config.get("access_channel")}:
                        raise ValueError("Use separate private log and review destinations.")
                    destination(guild, config[key], private=True)
            if feature == "advice":
                if config["enabled"]:
                    await self.cog(feature).validate_setup(guild, entry, config)
                for block in config["sections"]:
                    for row in block["rows"]:
                        if row["emoji"]:
                            from ky_bot.admin_functions.autoreact.service import parse_emojis

                            if len(parse_emojis(row["emoji"], guild)) != 1:
                                raise ValueError(
                                    "Choose one available emoji for each advice button."
                                )
        elif feature == "askdm":
            for key in ("channel", "log_channel"):
                if config[key]:
                    target = await self.cog(feature).channel(config[key], guild.id)
                    await self.cog(feature).check_channel(target, logs=key == "log_channel")
        elif config["channel"]:
            destination(guild, config["channel"])
        surface = "access" if feature == "advice" else "entry"
        view, files = await self.render_preview(guild, member, feature, entry, config, surface)
        view.stop()
        for file in files:
            file.close()

    async def save(self, request):
        self.origin(request)
        guild, member = await self.center.administrator(request)
        feature, entry = self.feature(request), 0
        saved_revision = draft_revision = None
        applied = False
        try:
            async with submitted(request) as fields:
                entry = number(fields, "entry")
                async with self.locks.setdefault((guild.id, feature), asyncio.Lock()):
                    action = fields.get("action")
                    if action in {"save", "publish"}:
                        entry, revision, config = await self.parsed(guild, feature, fields)
                        if (fields.get("revision") or None) != revision:
                            raise ValueError("Live settings changed. Reload before saving.")
                        await self.preflight(guild, member, feature, entry, config)
                        drafts = Drafts(self.cog(feature).store, feature)
                        draft_revision = await drafts.save(
                            guild.id, entry, fields.get("draft_revision") or None, revision, config
                        )
                        if action == "publish":
                            store = self.cog(feature).store
                            saved_revision, config = (
                                await store.configure(guild.id, entry, revision, **config)
                                if feature in {"confessions", "advice"}
                                else await store.configure(guild.id, revision, **config)
                            )
                            applied = True
                            if config["enabled"]:
                                await self.publish(
                                    guild,
                                    member,
                                    feature,
                                    entry,
                                    config,
                                    saved_revision,
                                    fields.get("publish_target", "both"),
                                )
                            await drafts.delete(guild.id, entry, draft_revision)
                        style = (
                            config.get("styling")
                            if feature in {"confessions", "advice"}
                            else config["design"]["panel"].get("styling")
                            if feature == "askdm"
                            else config["panel"].get("styling")
                        )
                        await save_palettes(self.center.bot, guild.id, style)
                        notice = (
                            "Draft saved. Live settings and published panels are unchanged."
                            if action == "save"
                            else "Panel published."
                            if config["enabled"]
                            else "Feature disabled. Published controls will reject new requests."
                        )
                    elif action in {
                        "approve",
                        "reject",
                        "remove",
                        "ban",
                        "dismiss",
                        "unban",
                        "apply-access",
                    }:
                        notice = await self.perform_action(guild, member, feature, entry, fields)
                    else:
                        raise ValueError("Choose a supported community action.")
                raise web.HTTPSeeOther(
                    request.path + "?" + urlencode(dict(entry=entry, notice=notice))
                )
        except (ValueError, TypeError, KeyError, discord.HTTPException) as error:
            detail = str(error)
            if applied:
                detail = "Settings were applied, but publishing did not finish: " + detail
            if request.headers.get("Accept") == "application/json":
                if applied and draft_revision:
                    current, live = await self.load(guild, feature, entry)
                    try:
                        if current != saved_revision:
                            raise ValueError("Live settings changed during publication.")
                        draft_revision = await Drafts(self.cog(feature).store, feature).save(
                            guild.id,
                            entry,
                            draft_revision,
                            current,
                            self.working(live, {"data": config}),
                        )
                        saved_revision = current
                    except ValueError:
                        detail += " Another editor changed this draft; reload before retrying."
                        saved_revision = draft_revision = None
                return web.json_response(
                    dict(
                        error=detail,
                        entry=entry,
                        revision=saved_revision,
                        draft_revision=draft_revision,
                    ),
                    status=400,
                )
            response = self.layout(
                guild,
                member,
                feature,
                '<a class="button" href="?entry=' + str(entry) + '">Reload feature settings</a>',
                detail,
                True,
            )
            response.set_status(400)
            return response

    async def publish(self, guild, member, feature, entry, config, revision, target):
        cog = self.cog(feature)
        if feature == "confessions":
            await cog.publish_panel(guild, entry, expected=revision)
        elif feature == "advice":
            if target not in {"both", "entry", "access"}:
                raise ValueError("Choose which advice panels to publish.")
            for access in [True, False] if target == "both" else [target == "access"]:
                await cog.publish_panel(
                    guild, entry, access=access, configure_access=False, expected=revision
                )
        elif feature == "askdm":
            await cog.publish(guild, expected=revision)
        else:
            await cog.publish(interaction(guild, member), str(guild.id), revision)

    def access_review(self, guild, entry, revision, config):
        if not entry:
            raise ValueError(
                "Publish or configure an advice setup before reviewing channel access."
            )
        target = guild.get_channel(entry)
        role = guild.get_role(config["access_role"])
        return (
            navigation("advice", entry, "setup")
            + '<article class="setting"><h2>Review channel access</h2>'
            + "<p>Only # "
            + escape(target.name)
            + " will be updated. @everyone will be denied View Channel; "
            + escape(role.name if role else "the selected View Advice role")
            + " will be granted it. "
            'Unrelated channel permission flags are preserved.</p><form method="post">'
            + hidden("entry", entry)
            + hidden("revision", revision or "")
            + hidden("access_role", config["access_role"])
            + '<label class="check"><input type="checkbox" name="confirm" required value="yes">'
            'I confirm the listed channel and role changes.</label><div class="setting-actions">'
            '<button class="button" name="action" value="apply-access">'
            "Apply reviewed access</button>"
            "</div></form></article>"
        )

    async def moderation(self, guild, feature, entry, view, query):
        content = navigation(feature, entry, view)
        if not entry:
            return content + "<p>Choose a channel setup first.</p>"
        revision, _ = await self.load(guild, feature, entry)
        if view == "bans":
            return (
                content
                + '<article class="setting"><form method="post">'
                + hidden("entry", entry)
                + hidden("revision", revision or "")
                + '<label>Member ID<input name="member" maxlength="20" required></label>'
                '<label>Reason<textarea name="reason" maxlength="400"></textarea></label>'
                '<div class="setting-actions">'
                '<button class="button" name="action" value="ban">Ban from confessions</button>'
                '<button class="button" name="action" value="unban">Lift confession ban</button>'
                "</div></form></article>"
            )
        store = self.cog(feature).store
        if view == "reports":
            async with store.lock:
                records = await store.execute(
                    "SELECT DISTINCT post FROM confession_reports WHERE guild=? AND state='open'",
                    (guild.id,),
                    many=True,
                )
            rows = [await store.post(row[0]) for row in records]
            rows = [
                row for row in rows if row and row["guild"] == guild.id and row["channel"] == entry
            ]
        else:
            rows = await store.pending(guild.id, entry)
        if not rows:
            return (
                content
                + "<p>No "
                + ("open reports." if view == "reports" else "pending approvals.")
                + "</p>"
            )
        selected = query.get("post", "")
        content += '<form method="get">' + hidden("entry", entry) + hidden("view", view)
        content += (
            select(
                "post",
                "Submission",
                [(row["id"], row["body"][:90]) for row in rows[:25]],
                selected or rows[0]["id"],
            )
            + '<div class="setting-actions"><button class="button">Review</button></div></form>'
        )
        post = next((row for row in rows if row["id"] == selected), rows[0])
        content += '<article class="setting"><p><strong>Private review · Author: ' + str(
            post["author"] or "Unavailable"
        )
        content += "</strong></p><p>" + escape(post["body"]).replace("\n", "<br>") + "</p>"
        if view == "reports":
            async with store.lock:
                reports = await store.execute(
                    "SELECT reporter,reason FROM confession_reports WHERE post=? AND state='open'",
                    (post["id"],),
                    many=True,
                )
            content += "".join(
                "<p>Reporter " + str(author) + ": " + escape(reason) + "</p>"
                for author, reason in reports
            )
        content += (
            '<form method="post">'
            + hidden("entry", entry)
            + hidden("revision", revision or "")
            + hidden("post", post["id"])
        )
        content += (
            '<label>Reason<textarea name="reason" maxlength="400"></textarea></label>'
            '<div class="setting-actions">'
        )
        actions = (
            ("approve", "reject", "ban")
            if view == "queue" and feature == "confessions"
            else (("remove", "ban", "dismiss") if view == "reports" else ("approve", "reject"))
        )
        content += "".join(
            f'<button class="button" name="action" value="{action}">{action.title()}</button>'
            for action in actions
        )
        return content + "</div></form></article>"

    async def perform_action(self, guild, member, feature, entry, fields):
        revision, config = await self.load(guild, feature, entry)
        if (fields.get("revision") or None) != revision:
            raise ValueError("Settings changed. Reload this review.")
        action = fields["action"]
        if action == "apply-access":
            if (
                feature != "advice"
                or fields.get("confirm") != "yes"
                or number(fields, "access_role") != config["access_role"]
            ):
                raise ValueError("Review and confirm the saved channel access settings first.")
            await self.cog(feature).apply_access(guild, entry, config)
            return "Reviewed channel access applied."
        if feature not in {"confessions", "advice"}:
            raise ValueError("This action is not available for this feature.")
        reason = text(fields, "reason", "", 400)
        token = fields.get("post", "")
        if not token and action in {"ban", "unban"} and feature == "confessions":
            ident = number(fields, "member")
            if not ident:
                raise ValueError("Choose a member to restrict or restore.")
            await guild.fetch_member(ident)
            if action == "ban" and not reason.strip():
                raise ValueError("Give a reason for the confession ban.")
            await self.cog(feature).store.set_ban(
                guild.id, member.id, reason, member=ident, remove=action == "unban"
            )
        else:
            if not TOKEN.fullmatch(token):
                raise ValueError("Choose a submission from this server.")
            post = await self.cog(feature).store.post(token)
            if not post or post["guild"] != guild.id or post["channel"] != entry:
                raise ValueError("Choose a submission from this channel setup.")
            if feature == "advice":
                if action not in {"approve", "reject"}:
                    raise ValueError("Choose approve or reject for advice submissions.")
                await self.cog(feature).action(interaction(guild, member), token, action)
            else:
                await self.cog(feature).moderate(interaction(guild, member), token, action, reason)
        return "Action completed."
