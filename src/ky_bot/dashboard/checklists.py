"""Administrator checklist setup and task management over the existing checklist service."""

import asyncio
import copy
import json
import time
from types import SimpleNamespace

import discord
from aiohttp import web

from ky_bot.checklists.artwork import board_artwork
from ky_bot.checklists.board import BoardView, page_entries
from ky_bot.checklists.schedule import OFFSETS, utc_time
from ky_bot.design.embed_styling import resolve
from ky_bot.design.embed_styling import validate as validate_styling
from ky_bot.design.menu_design import board_with_profile, default_profile, profile_for

from . import ROOT, STATIC
from .role_editor import preview_html
from .styling import save_palettes
from .tickets import submitted

BASE = ROOT + "manage/{guild:[0-9]{1,20}}/checklists"


def number(value, *, optional=False):
    if optional and value in (None, "", "0"):
        return None
    try:
        result = int(value)
    except (TypeError, ValueError):
        raise ValueError("Choose a valid checklist item.") from None
    if result < 0 or result >= 2**63:
        raise ValueError("Choose a valid checklist item.")
    return result


def fresh():
    return dict(
        name="ADMIN CHECKLIST",
        channel=0,
        log_channel=0,
        role_id=0,
        profile=default_profile("settings:checklists"),
    )


def apply_colors(profile, value):
    style = validate_styling(value)
    profile["styling"] = style
    profile["style"] = resolve(style)[0]
    for target, prefix in (("header", "header"), ("footer", "footer")):
        finish, palette, _ = resolve(style, target)
        profile[prefix + "_finish"] = finish
        profile[prefix + "_palette"] = palette
    for target, field in (
        ("title", "text_color"),
        ("headerText", "header_text_color"),
        ("footerArtworkText", "footer_text_color"),
        ("lines", "line_color"),
        ("accent", "accent_color"),
    ):
        profile[field] = resolve(style, target)[2]
    profile["text_palette"] = resolve(style, "title")[1]


class DashboardChecklists:
    def __init__(self, center):
        self.center = center

    def register(self, router):
        router.add_get(ROOT + "checklists.js", self.script)
        router.add_get(BASE, self.page)
        router.add_post(BASE, self.save)
        router.add_post(BASE + "/preview", self.preview)

    async def script(self, request):
        return web.FileResponse(STATIC / "checklists.js")

    def service(self):
        cog = self.center.bot.get_cog("Checklists")
        if not cog or not getattr(cog, "service", None):
            raise web.HTTPServiceUnavailable(text="Checklists are temporarily unavailable.")
        return cog.service

    @property
    def repository(self):
        return self.center.bot.server_settings.repository

    @staticmethod
    def base(guild):
        return f"{ROOT}manage/{guild.id}/checklists"

    def origin(self, request):
        if request.headers.get("Origin") != self.center.dashboard.settings.origin:
            raise web.HTTPForbidden()

    def board(self, guild, member, channel):
        board = self.service().store.board(channel)
        if not board or board["guild"] != guild.id:
            raise ValueError("Choose a checklist from this server.")
        self.channel(guild, member, channel)
        return board

    @staticmethod
    def channel(guild, member, ident):
        channel = guild.get_channel(ident)
        if not isinstance(channel, discord.TextChannel) or channel.guild.id != guild.id:
            raise ValueError("Choose a text channel in this server.")
        if not channel.permissions_for(member).view_channel:
            raise ValueError("You need access to this checklist channel.")
        return channel

    async def state(self, guild, member, ident):
        service = self.service()
        design_revision, profiles = await self.repository.get_designs(guild.id)
        board = service.store.board(ident) if ident else None
        if board:
            self.board(guild, member, ident)
            value = fresh() | {key: board[key] for key in ("name", "channel", "log_channel")}
            value["role_id"] = board["role_id"] or 0
            value["profile"] = profile_for(profiles, f"checklist:{ident}")
            value["name"] = value["profile"]["title"] or board["name"]
            if f"checklist:{ident}" not in profiles and "checklist" not in profiles:
                import base64

                value["profile"].update(
                    style=board["style"],
                    height=board["height"],
                    footer_text=board["footer_text"] or "",
                    **{
                        key: base64.b64encode(board[key]).decode() if board[key] else None
                        for key in ("header_background", "footer_background", "footer_icon")
                    },
                )
        else:
            value = fresh() | dict(channel=ident)
            if ident:
                self.channel(guild, member, ident)
        draft = service.store.dashboard_draft(guild.id, ident)
        if draft:
            value = draft["data"]
            design_revision = value.get("_design_revision", design_revision)
        return board, value, draft, design_revision

    async def page(self, request):
        from .checklist_editor import editor

        guild, member = await self.center.administrator(request)
        try:
            ident = number(request.query.get("channel", "0"))
            board, value, draft, design_revision = await self.state(guild, member, ident)
            boards = [
                b
                for b in self.service().store.boards()
                if b["guild"] == guild.id
                and guild.get_channel(b["channel"])
                and guild.get_channel(b["channel"]).permissions_for(member).view_channel
            ]
            content = editor(
                guild,
                member,
                self.service(),
                board,
                value,
                draft,
                design_revision,
                boards,
                await self.repository.get_palettes(guild.id),
                view=request.query.get("view", "setup"),
                task=number(request.query["task"]) if "task" in request.query else None,
                notice=request.query.get("notice", ""),
            )
            return self.center.layout(guild, member.id, "checklists", content)
        except ValueError as error:
            return self.center.layout(
                guild, member.id, "checklists", "", notice=str(error), error=True
            )

    async def parse(self, fields, previous, guild, member):
        value = copy.deepcopy(previous)
        for key in ("channel", "log_channel", "role_id"):
            value[key] = number(fields.get(key, "0"), optional=True) or 0
        value["name"] = str(fields.get("name", "")).strip()
        if not 1 <= len(value["name"]) <= 64:
            raise ValueError("Use 1–64 characters for the checklist title.")
        if value["channel"]:
            self.channel(guild, member, value["channel"])
        if fields.get("log_enabled") != "on":
            value["log_channel"] = 0
        if value["log_channel"]:
            log = self.channel(guild, member, value["log_channel"])
            if log.id == value["channel"]:
                raise ValueError("Choose a separate checklist log channel.")
            self.service().check_permissions(log, logs=True)
        if value["role_id"]:
            role = guild.get_role(value["role_id"])
            if not role or role.is_default() or role.managed:
                raise ValueError("Choose an available role in this server.")
        profile = value["profile"]
        from ky_bot.checklists.categories import parse_categories

        names = str(fields.get("categories_to_add", "")).strip()
        value["categories_to_add"] = parse_categories(names) if names else []
        profile["title"] = value["name"]
        profile["height"] = number(fields.get("height", profile["height"]))
        if not 120 <= profile["height"] <= 600:
            raise ValueError("Use a banner height between 120 and 600 pixels.")
        profile["footer_text"] = str(fields.get("footer_text", "")).strip()
        if len(profile["footer_text"]) > 200:
            raise ValueError("Keep footer text under 200 characters.")
        kind = fields.get("footer_kind", "emblem")
        if kind not in {"emblem", "text", "icon"}:
            raise ValueError("Choose a footer center style.")
        profile["footer_kind"] = kind
        if kind != "text":
            profile["footer_text"] = ""
        profile["framed"] = fields.get("framed") == "on"
        from ky_bot.design.menu_design import normalized_upload

        for key in ("header_background", "footer_background", "footer_icon"):
            if fields.get("clear_" + key) == "on":
                profile[key] = None
            upload = fields.get(key)
            if isinstance(upload, web.FileField):
                raw = upload.file.read(8 * 1024 * 1024 + 1)
                if raw:
                    if len(raw) > 8 * 1024 * 1024:
                        raise ValueError("Keep each uploaded image under 8 MB.")
                    profile[key] = await asyncio.to_thread(
                        normalized_upload, raw, icon=key == "footer_icon"
                    )
        if kind != "icon":
            profile["footer_icon"] = None
        style = fields.get("styling")
        if style:
            try:
                apply_colors(profile, json.loads(style))
            except (ValueError, TypeError, KeyError):
                raise ValueError("Choose a valid color design.") from None
        return value

    async def preview(self, request):
        self.origin(request)
        guild, member = await self.center.administrator(request)
        try:
            async with submitted(request) as fields:
                ident = number(fields.get("entry", "0"))
                board, value, _, _ = await self.state(guild, member, ident)
                value = await self.parse(fields, value, guild, member)
                board = (
                    board
                    or dict(
                        channel=value["channel"],
                        guild=guild.id,
                        page=0,
                        task_view="open",
                        message=0,
                        revision=0,
                    )
                ) | dict(name=value["name"])
                if fields.get("task_view") in {"open", "completed"}:
                    board["task_view"] = fields["task_view"]
                board["page"] = number(fields.get("page", "0"))
                shown = board_with_profile(board, value["profile"])
                service = self.service()
                categories = service.store.categories(board["channel"])
                tasks = service.store.tasks(board["channel"])
                known = {c["name"].casefold() for c in categories}
                categories += [
                    dict(id=-(index + 1), name=name, position=index)
                    for index, name in enumerate(value["categories_to_add"])
                    if name.casefold() not in known
                ]
                preview_service = copy.copy(service)
                preview_service.store = SimpleNamespace(
                    tasks=lambda _: tasks, categories=lambda _: categories
                )
                view = BoardView(preview_service, shown)
                artwork = await asyncio.to_thread(
                    board_artwork,
                    shown,
                    categories,
                    tasks,
                )
                import io

                files = [
                    discord.File(io.BytesIO(raw), filename=name) for name, raw in artwork.items()
                ]
                try:
                    _, current_page, pages = page_entries(
                        shown,
                        tasks,
                        categories,
                    )
                    return web.json_response(
                        dict(html=preview_html(view, files), page=current_page, pages=pages)
                    )
                finally:
                    view.stop()
                    for file in files:
                        file.close()
        except (ValueError, discord.HTTPException) as error:
            return web.json_response(dict(error=str(error)), status=400)

    async def save(self, request):
        self.origin(request)
        guild, member = await self.center.administrator(request)
        service = self.service()
        try:
            async with submitted(request) as fields:
                ident = number(fields.get("entry", "0"))
                action = fields.get("action", "")
                async with service.lock:
                    if action == "discard-draft":
                        if ident:
                            self.channel(guild, member, ident)
                        draft = service.store.dashboard_draft(guild.id, ident)
                        if not draft or draft["revision"] != fields.get("draft_revision"):
                            raise ValueError("This draft changed. Reload before discarding it.")
                        service.store.clear_dashboard_draft(guild.id, ident)
                        return self.redirect(
                            guild, ident, "setup", "Draft discarded. Published settings kept."
                        )
                    if action in {"draft", "publish"}:
                        board, value, draft, _ = await self.state(guild, member, ident)
                        if (draft["revision"] if draft else "") != fields.get("draft_revision", ""):
                            raise ValueError("This draft changed. Reload before saving.")
                        value = await self.parse(fields, value, guild, member)
                        channel = value["channel"]
                        if not channel:
                            raise ValueError("Choose a checklist channel first.")
                        if ident and channel != ident:
                            raise ValueError(
                                "Choose Create a checklist to use a different channel."
                            )
                        actual = service.store.board(channel)
                        expected = number(fields.get("source_revision"), optional=True)
                        # Revision zero is a real board revision, not an empty value.
                        if fields.get("source_revision") == "0":
                            expected = 0
                        if (actual["revision"] if actual else None) != expected:
                            raise ValueError("This checklist changed. Reload before saving.")
                        if actual and actual["guild"] != guild.id:
                            raise ValueError("Choose a checklist from this server.")
                        if action == "draft":
                            value["_design_revision"] = fields.get("design_revision") or None
                            destination_draft = service.store.dashboard_draft(guild.id, channel)
                            if channel != ident and destination_draft:
                                raise ValueError(
                                    "A draft already exists for that channel. Open it first."
                                )
                            service.store.save_dashboard_draft(
                                guild.id, channel, value, fields.get("draft_revision", ""), expected
                            )
                            return self.redirect(
                                guild, channel, "setup", "Draft saved. Nothing published."
                            )
                        from ky_bot.design.menu_design import render_menu

                        await asyncio.to_thread(render_menu, value["profile"], value["name"])
                        service.check_permissions(self.channel(guild, member, channel))
                        revision, profiles = await self.repository.get_designs(guild.id)
                        if (revision or "") != fields.get("design_revision", ""):
                            raise ValueError("Server artwork changed. Reload before publishing.")
                        await save_palettes(
                            self.center.bot, guild.id, value["profile"].get("styling")
                        )
                        profiles[f"checklist:{channel}"] = value["profile"]
                        await self.repository.apply_designs(guild.id, profiles, revision)
                        service.store.create(
                            channel, guild.id, value["log_channel"], name=value["name"]
                        )
                        service.store.update_board(
                            channel,
                            name=value["name"],
                            role_id=value["role_id"] or None,
                            log_channel=value["log_channel"],
                        )
                        for name in value["categories_to_add"]:
                            service.store.add_category(channel, name)
                        # A successfully saved design remains retryable if Discord delivery fails.
                        await service.render_board(service.store.board(channel))
                        service.store.clear_dashboard_draft(guild.id, channel)
                        service.wakeup.set()
                        return self.redirect(guild, channel, "setup", "Checklist published.")
                    board = self.board(guild, member, ident)
                    return await self.operation(guild, member, board, fields)
        except (ValueError, discord.HTTPException) as error:
            if request.headers.get("X-Checklist-Request") == "json":
                return web.json_response(dict(error=str(error)), status=400)
            return self.center.layout(
                guild, member.id, "checklists", "", notice=str(error), error=True
            )

    def redirect(self, guild, channel, view, notice, *, task=None):
        from urllib.parse import urlencode

        query = dict(channel=channel, view=view, notice=notice)
        if task is not None:
            query["task"] = task
        return web.HTTPSeeOther(self.base(guild) + "?" + urlencode(query))

    async def operation(self, guild, member, board, fields):
        service, channel = self.service(), board["channel"]
        store, action = service.store, fields.get("action")
        view = "tasks"
        task = None
        if action == "category-add":
            category = store.add_category(channel, str(fields.get("category_name", "")))
            service.wakeup.set()
            if fields.get("inline") == "1":
                return web.json_response(
                    dict(id=category, name=store.category(category, channel)["name"])
                )
            view = "categories"
        elif action in {"category-rename", "category-move"}:
            category = number(fields.get("category"))
            revision = number(fields.get("revision"))
            store.category(category, channel)
            if action == "category-rename":
                store.rename_category(
                    category, channel, revision, str(fields.get("category_name", ""))
                )
            else:
                store.reorder(channel, "category", category, str(fields.get("move")), revision)
            view = "categories"
        elif action == "delete-board":
            if fields.get("confirm") != "delete":
                raise ValueError("Confirm checklist deletion first.")
            if not member.guild_permissions.administrator:
                raise web.HTTPForbidden()
            store.delete_board(
                channel,
                guild.id,
                number(fields.get("revision")),
                number(fields.get("message"), optional=True),
            )
            store.clear_dashboard_draft(guild.id, channel)
            if board["message"]:
                try:
                    await (
                        self.channel(guild, member, channel)
                        .get_partial_message(board["message"])
                        .delete()
                    )
                except discord.NotFound:
                    pass
            return self.redirect(
                guild, 0, "setup", "Checklist deleted. Channel, logs and discussions kept."
            )
        else:
            tid = number(fields.get("task"), optional=True)
            task = store.task(tid) if tid else None
            if task and task["channel"] != channel:
                raise ValueError("Choose a task from this checklist.")
            if task and task["revision"] != number(fields.get("revision")):
                raise ValueError("This task changed. Reload before saving.")
            if action == "task-save":
                due = (
                    task["due_at"]
                    if task and task["done"]
                    else (
                        utc_time(str(fields["due_at"]).replace("T", " "))
                        if fields.get("due_at")
                        else None
                    )
                )
                reminder = str(fields.get("reminder", ""))
                if reminder == "custom":
                    reminder = str(fields.get("custom_reminder", "")).replace("T", " ").strip()
                offset = OFFSETS.get(reminder)
                at = utc_time(reminder) if reminder and offset is None else None
                if offset is not None and not due:
                    raise ValueError("Set a due date before choosing a reminder offset.")
                when = due - offset if offset is not None else at
                if when is not None and when <= time.time() and not (task and task["done"]):
                    raise ValueError("Choose a reminder time in the future.")
                category = number(fields.get("category"), optional=True)
                tid = store.save_dashboard_task(
                    channel,
                    member.id,
                    tid=tid,
                    revision=task["revision"] if task else None,
                    title=str(fields.get("title", "")),
                    category=category,
                    priority=str(fields.get("priority", "medium")),
                    due_at=due,
                    reminder_at=at,
                    reminder_before=offset,
                    move=fields.get("move"),
                )
            elif task and action == "task-toggle":
                store.set_done(tid, member.id, task["revision"], not bool(task["done"]))
            elif task and action == "task-delete":
                if fields.get("confirm") != "delete":
                    raise ValueError("Confirm task deletion first.")
                store.delete_task(tid, member.id, task["revision"])
            elif task and action == "discussion":
                thread = await service.ensure_thread(
                    task, self.channel(guild, member, channel), member
                )
                return web.HTTPSeeOther(f"https://discord.com/channels/{guild.id}/{thread.id}")
            elif task and action == "subtask-add":
                store.add_subtask(tid, str(fields.get("subtask_title", "")), member.id)
            elif task and action == "subtask-save":
                sub = store.subtask(number(fields.get("subtask")))
                if sub["task"] != tid:
                    raise ValueError("Choose a subtask from this task.")
                if fields.get("delete") == "1" and fields.get("confirm") != "delete":
                    raise ValueError("Confirm subtask deletion first.")
                store.change_subtask(
                    sub["id"],
                    number(fields.get("subtask_revision")),
                    title=str(fields.get("subtask_title", sub["title"])),
                    done=fields.get("done") == "on",
                    delete=fields.get("delete") == "1",
                    move=fields.get("move") or None,
                )
            else:
                raise ValueError("Choose an available checklist action.")
        service.wakeup.set()
        return self.redirect(
            guild,
            channel,
            view,
            "Changes saved.",
            task=tid if task and action.startswith("subtask") else None,
        )
