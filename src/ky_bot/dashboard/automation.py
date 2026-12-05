"""AutoDelete and AutoThread configuration, using the native rule stores and workers."""

import asyncio
import hashlib
import json
from urllib.parse import urlencode

import discord
from aiohttp import web

from ky_bot.admin_functions.autodelete.autodelete_logging import TYPES
from ky_bot.admin_functions.autodelete.autodelete_service import (
    check_permissions as delete_permissions,
)
from ky_bot.admin_functions.autodelete.autodelete_store import LABELS, normalize
from ky_bot.admin_functions.autothread.service import check_permissions as thread_permissions
from ky_bot.admin_functions.autothread.store import defaults, validate

from . import ROOT, STATIC
from .automation_drafts import Drafts
from .checklists import number
from .tickets import submitted

FEATURES = {"autodelete": "AutoDelete", "autothread": "AutoThread"}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def fresh(feature):
    return (
        dict(channels=[], content=[], seconds=86400)
        if feature == "autodelete"
        else defaults() | dict(channels=[])
    )


def parse(fields, feature, *, partial=False):
    channels = list(dict.fromkeys(number(value) for value in fields.getall("channels", [])))
    if len(channels) > 500 or any(not channel for channel in channels):
        raise ValueError("Choose available server channels.")
    if feature == "autodelete":
        keys = [
            str(fields.get(key))
            for key in ("messages", "threads", "media")
            if fields.get(key) and fields.get(key) != "specific"
        ]
        for group in ("threads", "media"):
            if fields.get(group) == "specific":
                values = fields.getall(group + "_specific", [])
                permitted = {
                    key
                    for key in LABELS
                    if key.startswith(group + "_") and not key.endswith("_all")
                }
                if not values or not set(values) <= permitted:
                    raise ValueError("Choose the specific content types to match.")
                keys += values
        for kind in ("image", "video"):
            action = fields.get("bot_" + kind, "")
            if action:
                if action not in {"keep", "delete"}:
                    raise ValueError("Choose Keep or Delete for bot media.")
                keys.append(f"botmedia_{action}_{kind}")
        if partial and not any(not key.startswith("botmedia_keep_") for key in keys):
            content = [key for key in normalize(keys + ["messages_all"]) if key != "messages_all"]
        else:
            content = normalize(keys)
        seconds = (
            number(fields.get("minutes")) * 60
            if fields.get("seconds") == "custom"
            else number(fields.get("seconds", "86400"))
        )
        if not 60 <= seconds <= 31536000:
            raise ValueError("Choose a timeframe from one minute to one year.")
        return dict(channels=channels, content=content, seconds=seconds)
    value = defaults() | dict(
        content=list(fields.getall("content", [])),
        require_attachment=fields.get("require_attachment") == "on",
        media_only=fields.get("media_only") == "on",
        ignore_webhooks=fields.get("ignore_webhooks") == "on",
        archive=number(fields.get("archive", "1440")),
        starter_message=str(fields.get("starter_message", defaults()["starter_message"])),
        embed_color=number(fields.get("embed_color"), optional=True),
    )
    if partial and not value["content"]:
        return validate(value | dict(content=["image"])) | dict(content=[], channels=channels)
    return validate(value) | dict(channels=channels)


class DashboardAutomation:
    def __init__(self, center):
        self.center = center
        self.locks = {}

    def register(self, router):
        router.add_get(ROOT + "automation.js", self.script)
        for feature in FEATURES:
            path = ROOT + "manage/{guild:[0-9]{1,20}}/" + feature
            router.add_get(path, self.page)
            router.add_post(path, self.save)
            router.add_post(path + "/preview", self.preview)

    async def script(self, request):
        return web.FileResponse(STATIC / "automation.js")

    @staticmethod
    def feature(request):
        return request.path.removesuffix("/preview").rsplit("/", 1)[1]

    def cog(self, feature):
        cog = self.center.bot.get_cog(FEATURES[feature])
        if cog is None:
            raise web.HTTPServiceUnavailable(
                text=FEATURES[feature] + " is temporarily unavailable."
            )
        return cog

    @property
    def drafts(self):
        return Drafts(self.center.bot.server_settings.repository.connection)

    def origin(self, request):
        if request.headers.get("Origin") != self.center.dashboard.settings.origin:
            raise web.HTTPForbidden()

    def channel(self, guild, member, ident):
        channel = guild.get_channel(ident)
        if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
            raise ValueError("Choose an existing text channel in this server.")
        if not channel.permissions_for(member).view_channel:
            raise ValueError("You can no longer view a selected channel.")
        return channel

    def destinations(self, guild, member, feature, value, *, enabling=True):
        if not value["channels"]:
            raise ValueError("Select at least one channel.")
        channels = [self.channel(guild, member, ident) for ident in value["channels"]]
        if enabling:
            for channel in channels:
                if feature == "autodelete":
                    delete_permissions(channel, value["content"], member)
                else:
                    thread_permissions(channel, value["media_only"])
                    if not channel.permissions_for(guild.me).manage_threads:
                        raise ValueError("KY BOT needs Manage Threads.")
        return channels

    def source(self, guild, feature, entry):
        rules = self.cog(feature).store.list(guild.id)
        if entry:
            rule = next((rule for rule in rules if rule["id"] == entry), None)
            if not rule:
                raise ValueError("This rule was removed. Open a current saved rule.")
            return rule, digest(rule)
        return None, digest(rules)

    def layout(self, guild, member, feature, content, *, notice="", error=False):
        return self.center.layout(guild, member.id, feature, content, notice=notice, error=error)

    @staticmethod
    def base(guild, feature):
        return f"{ROOT}manage/{guild.id}/{feature}"

    def redirect(self, guild, feature, view="rules", notice="", **query):
        return web.HTTPSeeOther(
            self.base(guild, feature)
            + "?"
            + urlencode(dict(view=view, notice=notice) | query, doseq=True)
        )

    async def page(self, request):
        from .automation_editor import editor

        feature = self.feature(request)
        guild, member = await self.center.administrator(request)
        try:
            entry = number(request.query.get("entry", "0"))
            original, source = self.source(guild, feature, entry)
            if original:
                self.channel(guild, member, original["channel"])
            draft = await self.drafts.get(guild.id, member.id, feature, entry)
            value = dict(original, channels=[original["channel"]]) if original else fresh(feature)
            if draft:
                value, source = draft["data"], draft["source"]
            selected = [number(c) for c in request.query.getall("channel", [])]
            if selected:
                for channel in selected:
                    self.channel(guild, member, channel)
                value["channels"] = selected
            rules = self.cog(feature).store.list(guild.id)
            content = editor(
                guild,
                feature,
                value,
                original,
                source,
                draft,
                rules,
                view=request.query.get("view", "setup"),
                page=number(request.query.get("page", "0")),
                selected_only=request.query.get("scope") == "selected",
                logs=self.cog(feature).service.logs if feature == "autodelete" else None,
            )
            return self.layout(
                guild, member, feature, content, notice=request.query.get("notice", "")
            )
        except ValueError as error:
            return self.layout(guild, member, feature, "", notice=str(error), error=True)

    async def preview(self, request):
        feature = self.feature(request)
        self.origin(request)
        guild, member = await self.center.administrator(request)
        try:
            async with submitted(request) as fields:
                value = parse(fields, feature, partial=True)
                for channel in value["channels"]:
                    self.channel(guild, member, channel)
                from .automation_editor import preview

                result = dict(html=preview(feature, value, guild))
                if feature == "autodelete" and fields.get("scope_changed") == "1":
                    logs = self.cog(feature).service.logs
                    result["logs_source"] = digest(
                        [(channel, logs.config(guild.id, channel)) for channel in value["channels"]]
                    )
                return web.json_response(result)
        except ValueError as error:
            return web.json_response(dict(error=str(error)), status=400)

    async def save(self, request):
        self.origin(request)
        feature = self.feature(request)
        guild, member = await self.center.administrator(request)
        try:
            async with submitted(request) as fields:
                action = fields.get("action")
                async with self.locks.setdefault((guild.id, feature), asyncio.Lock()):
                    if action == "confirm-cleanup" and feature == "autodelete":
                        return await self.cleanup(guild, member, fields)
                    if action in {
                        "review-cleanup",
                        "logs-save",
                        "logs-disable",
                        "toggle",
                        "remove",
                    }:
                        return await self.operation(request, guild, member, feature, fields)
                    entry = number(fields.get("entry", "0"))
                    original, source = self.source(guild, feature, entry)
                    if original:
                        self.channel(guild, member, original["channel"])
                    draft = await self.drafts.get(guild.id, member.id, feature, entry)
                    if (draft["revision"] if draft else "") != fields.get("draft_revision", ""):
                        raise ValueError("This draft changed. Reload before saving.")
                    if action == "discard":
                        if not draft:
                            raise ValueError("No draft is available to discard.")
                        await self.drafts.delete(
                            guild.id, member.id, feature, entry, draft["revision"]
                        )
                        return self.redirect(
                            guild, feature, "setup", "Draft discarded.", entry=entry
                        )
                    if action not in {"draft", "apply"}:
                        raise ValueError("Choose an available automation action.")
                    if source != fields.get("source"):
                        raise ValueError(
                            "Saved rules changed. Reload or discard your stale draft before"
                            " applying."
                        )
                    value = parse(fields, feature, partial=action == "draft")
                    if value["channels"] or action == "apply":
                        self.destinations(guild, member, feature, value, enabling=action == "apply")
                    if original and value["channels"] != [original["channel"]]:
                        raise ValueError("Keep the saved rule’s original channel when editing.")
                    if action == "draft":
                        await self.drafts.save(
                            guild.id,
                            member.id,
                            feature,
                            entry,
                            fields.get("draft_revision", ""),
                            source,
                            value,
                        )
                        return self.redirect(
                            guild, feature, "setup", "Draft saved. No rules activated.", entry=entry
                        )
                    store = self.cog(feature).store
                    if feature == "autodelete":
                        if original:
                            store.update_rule(
                                guild.id,
                                original,
                                value["content"],
                                value["seconds"],
                                f"{value['seconds'] // 60} minutes",
                                member.id,
                            )
                        else:
                            store.save(
                                guild.id,
                                value["channels"],
                                value["content"],
                                value["seconds"],
                                f"{value['seconds'] // 60} minutes",
                                member.id,
                            )
                    else:
                        store.save_configuration(
                            guild.id,
                            value["channels"],
                            {key: value[key] for key in defaults()},
                            original,
                        )
                    if draft:
                        await self.drafts.delete(
                            guild.id, member.id, feature, entry, draft["revision"]
                        )
                    return self.redirect(
                        guild, feature, notice="Rules applied. Existing paused rules stay paused."
                    )
        except (ValueError, discord.HTTPException) as error:
            if request.headers.get("X-Automation-Request") == "json":
                return web.json_response(dict(error=str(error)), status=400)
            return self.layout(guild, member, feature, "", notice=str(error), error=True)

    async def operation(self, request, guild, member, feature, fields):
        action, cog = fields.get("action"), self.cog(feature)
        rules = cog.store.list(guild.id)
        channels = list(dict.fromkeys(number(value) for value in fields.getall("channels", [])))
        if not channels or len(channels) > 500:
            raise ValueError("Select channels for this action.")
        for channel in channels:
            self.channel(guild, member, channel)
        if action == "review-cleanup" and feature == "autodelete":
            value = parse(fields, feature)
            self.destinations(guild, member, feature, value)
            window = fields.get("window", "within")
            scan = number(fields.get("scan", "100"))
            if window not in {"within", "older"} or scan not in {0, 100, 250, 500, 1000}:
                raise ValueError("Choose a valid cleanup window and scan limit.")
            if scan == 0 and window != "within":
                raise ValueError("All in time window requires Within the past timeframe.")
            value.update(window=window, scan=scan)
            token = await self.drafts.review(guild.id, member.id, value)
            from .automation_editor import cleanup_review

            html = cleanup_review(self.base(guild, feature), token, value, guild)
            if request.headers.get("X-Automation-Request") == "json":
                return web.json_response(dict(review_html=html))
            return self.layout(guild, member, feature, html)
        if action == "remove":
            original, source = self.source(guild, feature, number(fields.get("entry")))
            if source != fields.get("source") or fields.get("confirm") != "remove":
                raise ValueError("Review and confirm removal of the current saved rule.")
            if channels != [original["channel"]]:
                raise ValueError("Choose the saved rule’s channel.")
            cog.store.delete(
                guild.id, original["id"], original
            ) if feature == "autodelete" else cog.store.delete(guild.id, original["id"])
            return self.redirect(
                guild, feature, notice="Rule removed. Existing posts and threads are kept."
            )
        if action == "toggle":
            selected = [rule for rule in rules if rule["channel"] in channels]
            if digest(selected) != fields.get("source"):
                raise ValueError("Selected rules changed. Reload before changing their status.")
            enabled = fields.get("enabled")
            if enabled not in {"on", "off"}:
                raise ValueError("Choose On or Off.")
            if enabled == "on":
                for rule in selected:
                    self.destinations(
                        guild, member, feature, rule | dict(channels=[rule["channel"]])
                    )
            count = cog.store.toggle(guild.id, channels, enabled == "on")
            return self.redirect(
                guild,
                feature,
                notice=f"{count} rules {'enabled' if enabled == 'on' else 'paused'}.",
            )
        if action in {"logs-save", "logs-disable"} and feature == "autodelete":
            logs = cog.service.logs
            state = [(channel, logs.config(guild.id, channel)) for channel in channels]
            if digest(state) != fields.get("source"):
                raise ValueError("Logging settings changed. Reload before saving.")
            if action == "logs-disable" or fields.get("log_enabled") != "on":
                with logs.db:
                    for channel in channels:
                        logs.db.execute(
                            "UPDATE activity_log_config SET enabled=0 WHERE guild=? AND source=?",
                            (guild.id, channel),
                        )
            else:
                destination = self.channel(guild, member, number(fields.get("destination")))
                permissions = destination.permissions_for(guild.me)
                if not all(
                    getattr(permissions, key)
                    for key in (
                        "view_channel",
                        "send_messages",
                        "embed_links",
                        "attach_files",
                        "read_message_history",
                    )
                ):
                    raise ValueError(
                        "KY BOT needs viewing, sending, embeds, files and history in the log"
                        " channel."
                    )
                types = list(fields.getall("log_types", []))
                title = str(fields.get("log_title", "CHANNEL ACTIVITY LOG")).strip()
                if not types or not set(types) <= TYPES.keys() or not 1 <= len(title) <= 100:
                    raise ValueError("Choose activity types and a log title of 1–100 characters.")
                active = logs.active_channels(guild.id)
                if any(channel not in active or channel == destination.id for channel in channels):
                    raise ValueError(
                        "Choose enabled AutoDelete sources, separate from the log destination."
                    )
                for channel in channels:
                    logs.save(guild.id, channel, destination.id, types, title=title, color=0xBDC3CA)
            return self.redirect(
                guild, feature, "logs", "Logging saved. Existing logs are kept.", channel=channels
            )
        raise ValueError("Choose an available automation action.")

    async def cleanup(self, guild, member, fields):
        token = str(fields.get("review_token", ""))
        value = await self.drafts.reviewed(token, guild.id, member.id)
        if fields.get("confirm") != "cleanup":
            raise ValueError("Confirm this reviewed cleanup before deleting matching posts.")
        channels = self.destinations(guild, member, "autodelete", value)
        await self.drafts.claim(token, guild.id, member.id)
        results = []
        for channel in channels:
            try:
                scanned, deleted, threads = await self.cog("autodelete").service.cleanup(
                    channel,
                    value["content"],
                    value["seconds"],
                    value["scan"],
                    member,
                    age_mode=value["window"],
                )
                results.append(
                    f"#{channel.name}: {scanned} scanned, "
                    f"{deleted} posts and {threads} threads deleted."
                )
            except (ValueError, discord.HTTPException):
                results.append(
                    f"#{channel.name}: cleanup stopped. Earlier deletions may have completed; "
                    "review again before retrying."
                )
                break
        return self.redirect(guild, "autodelete", "cleanup", " ".join(results))
