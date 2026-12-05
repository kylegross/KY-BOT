"""Private dashboard appearance drafts over the Command Center's native profiles."""

import asyncio
import copy
import json
from types import SimpleNamespace
from urllib.parse import urlencode

import discord
from aiohttp import web

from ky_bot.design.editor import DesignSession, validate_scope
from ky_bot.design.embed_styling import resolve
from ky_bot.design.embed_styling import validate as validate_style
from ky_bot.design.menu_design import default_profile, normalized_upload, render_menu

from . import ROOT, STATIC
from .automation import digest
from .automation_drafts import Drafts
from .tickets import submitted

FEATURE = "menu-appearance"
BASE = ROOT + "manage/{guild:[0-9]{1,20}}/" + FEATURE
COLOR_TARGETS = {
    "overall": "Overall style",
    "header": "Header artwork",
    "footer": "Footer artwork",
    "headerText": "Header lettering",
    "footerArtworkText": "Footer artwork lettering",
    "title": "Section headings",
    "lines": "Section lines",
}
COLOR_FIELDS = (
    "style",
    "header_finish",
    "footer_finish",
    "header_palette",
    "footer_palette",
    "header_text_color",
    "footer_text_color",
    "text_color",
    "line_color",
    "saved_colors",
    "text_palette",
    "header_text_palette",
    "footer_text_palette",
)
EDIT_FIELDS = {
    "title",
    "height",
    "dim",
    "footer_text",
    "footer_content",
    "framed",
    "header_source",
    "footer_source",
    "styling",
}


def color_source(profile):
    return digest({key: profile.get(key) for key in COLOR_FIELDS})


def colors(profile, palettes=None, saved_colors=None):
    state = profile.get("_dashboard_colors")
    if not state or profile.get("_dashboard_color_source") != color_source(profile):
        state = dict(
            version=2,
            overall=dict(mode=profile["style"], palette=None),
            overrides={},
            saved={},
            colors=profile.get("saved_colors", {}),
        )
        for target, part in (("header", "header"), ("footer", "footer")):
            palette, finish = profile.get(part + "_palette"), profile.get(part + "_finish")
            if palette:
                state["overrides"][target] = dict(mode="custom", palette=palette)
            elif finish and finish != profile["style"]:
                state["overrides"][target] = dict(mode=finish, palette=None)
        for target, field in (
            ("headerText", "header_text_color"),
            ("footerArtworkText", "footer_text_color"),
            ("title", "text_color"),
            ("lines", "line_color"),
        ):
            if profile.get(field):
                palette = profile.get(field.removesuffix("_color") + "_palette")
                if palette and palette["base"].upper() != profile[field].upper():
                    palette = None
                state["overrides"][target] = dict(
                    mode="custom" if palette else "solid",
                    palette=palette or dict(base=profile[field]),
                )
    state = copy.deepcopy(state)
    state["saved"] = (palettes or {}) | state["saved"]
    state["colors"] = (saved_colors or {}) | state["colors"]
    return validate_style(state)


def apply_colors(profile, raw):
    state = validate_style(raw)
    if state is None or set(state["overrides"]) - (COLOR_TARGETS.keys() - {"overall"}):
        raise ValueError("Choose an available menu color element.")
    profile["style"], palette, color = resolve(state, "title")
    profile["text_palette"] = palette
    profile["text_color"] = color if palette else None
    for part in ("header", "footer"):
        profile[part + "_finish"], profile[part + "_palette"], _ = resolve(state, part)
    profile["header_text_color"] = resolve(state, "headerText")[2]
    profile["header_text_palette"] = resolve(state, "headerText")[1]
    profile["footer_text_color"] = resolve(state, "footerArtworkText")[2]
    profile["footer_text_palette"] = resolve(state, "footerArtworkText")[1]
    profile["line_color"] = resolve(state, "lines")[2]
    profile["saved_colors"] = copy.deepcopy(state["colors"])
    profile["_dashboard_colors"] = state
    profile["_dashboard_color_source"] = color_source(profile)


def changes(fields):
    try:
        changed = json.loads(fields.get("changed", "[]"))
    except (ValueError, TypeError):
        raise ValueError("Reload the appearance editor before saving.") from None
    if not isinstance(changed, list) or any(not isinstance(k, str) for k in changed):
        raise ValueError("Reload the appearance editor before saving.")
    if set(changed) - EDIT_FIELDS:
        raise ValueError("Choose an available appearance setting.")
    result = {}
    for key in set(changed):
        value = fields.get(key, "")
        if not isinstance(value, str):
            raise ValueError("Choose valid appearance settings.")
        if key in {"title", "footer_text"}:
            value = value.strip()
            if len(value) > (48 if key == "title" else 80) or any(ord(c) < 32 for c in value):
                raise ValueError("Use a single-line header title (48 characters) or footer (80).")
            result[key] = value or (None if key == "title" else "")
        elif key in {"height", "dim"}:
            try:
                value = int(value)
            except ValueError:
                raise ValueError("Enter a valid header height or background darkening.") from None
            if not (240 <= value <= 800 if key == "height" else 0 <= value <= 80):
                raise ValueError("Header height must be 240–800; welcome darkening must be 0–80.")
            result[key] = value
        elif key == "framed":
            result[key] = value == "on"
        elif key == "styling":
            result[key] = validate_style(value)
        elif key.endswith("_source"):
            if value not in {"ky", "custom"}:
                raise ValueError("Choose KY BOT artwork or an uploaded image.")
            result[key] = value
        else:
            if value not in {"emblem", "text", "icon"}:
                raise ValueError("Choose an available footer content option.")
            result[key] = value
    for part in ("header", "footer", "footer_icon"):
        upload = fields.get("image_" + part)
        if isinstance(upload, web.FileField) and upload.filename:
            raw = upload.file.read(8 * 1024 * 1024 + 1)
            result[part + "_background" if part != "footer_icon" else part] = normalized_upload(
                raw, icon=part == "footer_icon"
            )
    return result


def edit_profiles(data, updates):
    data = copy.deepcopy(data)
    for key in data["selected"]:
        profile = data["drafts"][key]
        ordered = sorted(
            updates,
            key=lambda name: (
                2 if name == "footer_content" else 1 if name.endswith("_source") else 0
            ),
        )
        for field in ordered:
            value = updates[field]
            if field == "styling":
                apply_colors(profile, value)
            elif field.endswith("_source"):
                if value == "ky":
                    profile[field.removesuffix("_source") + "_background"] = None
                elif not updates.get(
                    field.removesuffix("_source") + "_background"
                ) and not profile.get(field.removesuffix("_source") + "_background"):
                    raise ValueError("Upload an image before choosing custom artwork.")
            elif field == "footer_content":
                if value != "text":
                    profile["footer_text"] = ""
                if value == "emblem":
                    profile["footer_icon"] = None
                elif value == "icon" and not (updates.get("footer_icon") or profile["footer_icon"]):
                    raise ValueError("Upload a footer icon first.")
            else:
                profile[field] = copy.deepcopy(value)
        if updates.get("footer_content") == "text" and not profile["footer_text"]:
            raise ValueError("Enter footer text or choose the KY BOT emblem.")
    if len(json.dumps(data)) > 32 * 1024 * 1024:
        raise ValueError("Edit fewer menus together when using large uploaded images.")
    return data


class DashboardAppearance:
    def __init__(self, center):
        self.center = center
        self.locks = {}

    @property
    def repository(self):
        return self.center.bot.server_settings.repository

    @property
    def drafts(self):
        return Drafts(self.repository.connection)

    def register(self, router):
        router.add_get(ROOT + "menu-appearance.js", self.script)
        router.add_get(BASE, self.page)
        router.add_post(BASE, self.save)
        router.add_post(BASE + "/preview", self.preview)

    async def script(self, request):
        return web.FileResponse(STATIC / "menu-appearance.js")

    def interaction(self, guild, member):
        return SimpleNamespace(
            user=member,
            guild=guild,
            guild_id=guild.id,
            client=self.center.bot,
            permissions=member.guild_permissions,
            channel=None,
            channel_id=None,
        )

    async def session(self, guild, member):
        revision, profiles = await self.repository.get_designs(guild.id)
        return DesignSession(
            self.interaction(guild, member), self.center.bot.server_settings, revision, profiles
        )

    async def load(self, guild, member, selected=None, editing=None):
        session = await self.session(guild, member)
        draft = await self.drafts.get(guild.id, member.id, FEATURE, 0)
        if draft:
            data, source = draft["data"], draft["source"]
        else:
            selected = list(dict.fromkeys(selected or ["settings:general"]))
            self.scope(session, selected)
            await session.select(selected)
            data = dict(
                selected=session.selected,
                drafts=session.drafts,
                editing=editing if editing in selected else selected[0],
            )
            source = digest([session.revision, session.profiles])
        self.scope(session, data["selected"])
        return session, draft, copy.deepcopy(data), source

    @staticmethod
    def scope(session, selected):
        if (
            not selected
            or len(selected) > 25
            or any(key not in session.targets for key in selected)
        ):
            raise ValueError("Choose up to 25 menus belonging to this server.")
        validate_scope(selected)
        if "welcome_image" in selected and len(selected) != 1:
            raise ValueError("Edit the welcome image separately from header/footer menus.")

    def origin(self, request):
        if request.headers.get("Origin") != self.center.dashboard.settings.origin:
            raise web.HTTPForbidden()

    async def page(self, request):
        guild, member = await self.center.administrator(request)
        try:
            session, draft, data, source = await self.load(
                guild, member, request.query.getall("selected", []), request.query.get("editing")
            )
            from .appearance_editor import editor

            content = await editor(self, guild, member, session, draft, data, source)
            return self.center.layout(
                guild, member.id, FEATURE, content, notice=request.query.get("notice", "")
            )
        except ValueError as error:
            from .checklist_editor import actions, button, hidden

            draft = await self.drafts.get(guild.id, member.id, FEATURE, 0)
            recovery = (
                f'<form method="post" action="{ROOT}manage/{guild.id}/{FEATURE}">'
                + hidden("draft_revision", draft["revision"])
                + actions(button("Discard unavailable-menu draft", "discard"))
                + "</form>"
                if draft
                else ""
            )
            return self.center.layout(
                guild, member.id, FEATURE, recovery, notice=str(error), error=True
            )

    def check(self, fields, session, draft, source):
        if fields.get("draft_revision", "") != (draft["revision"] if draft else ""):
            raise ValueError("This private draft changed in another tab. Reload before continuing.")
        if fields.get("source") != source or source != digest([session.revision, session.profiles]):
            raise ValueError(
                "Menu designs changed. Discard this draft and reload the latest settings."
            )

    async def rendered(self, guild, member, session, data):
        from .role_editor import preview_html

        key = data["editing"]
        session.selected, session.drafts = data["selected"], data["drafts"]
        interaction = self.interaction(guild, member)
        result = ""

        async def capture(**payload):
            nonlocal result
            view = payload["view"]
            try:
                # Discord sometimes merges approval controls into the sample to fit its limit.
                # Remove those controls by content, preserving the sample's artwork and rows.
                for parent in [view, *list(view.walk_children())]:
                    for child in list(getattr(parent, "children", [])):
                        approval = isinstance(child, discord.ui.TextDisplay) and (
                            child.content == "**DESIGN PREVIEW**"
                        )
                        if isinstance(child, discord.ui.Section):
                            approval = isinstance(child.accessory, discord.ui.Button) and (
                                child.accessory.label
                                in {"Apply design", "Back to editing", "Cancel"}
                            )
                        if isinstance(child, discord.ui.ActionRow):
                            approval = all(
                                isinstance(item, discord.ui.Button)
                                and item.label in {"Apply design", "Back to editing", "Cancel"}
                                or isinstance(item, discord.ui.Select)
                                and item.placeholder == "Preview another selected menu"
                                for item in child.children
                            )
                        if approval:
                            parent.remove_item(child)
                    while getattr(parent, "children", []) and isinstance(
                        parent.children[-1], discord.ui.Separator
                    ):
                        parent.remove_item(parent.children[-1])
                result = preview_html(view, payload["attachments"])
            finally:
                view.stop()

        interaction.edit_original_response = capture
        if key.startswith("checklist") and not getattr(self.center.bot, "checklists", None):
            raise ValueError("Checklists is temporarily unavailable for preview.")
        if key in {
            "askdm",
            "settings:leveling",
            "settings:autodelete",
            "settings:autothread",
            "settings:autoreact",
        }:
            cog = {
                "askdm": "AskDM",
                "settings:leveling": "Leveling",
                "settings:autodelete": "AutoDelete",
                "settings:autothread": "AutoThread",
                "settings:autoreact": "AutoReact",
            }[key]
            if self.center.bot.get_cog(cog) is None:
                raise ValueError(f"{cog} is temporarily unavailable for preview.")
        await session.preview(interaction, key)
        return result

    async def preview(self, request):
        guild, member = await self.center.administrator(request)
        self.origin(request)
        try:
            async with submitted(request) as fields:
                session, draft, data, source = await self.load(
                    guild, member, fields.getall("selected", []), fields.get("editing")
                )
                self.check(fields, session, draft, source)
                data = edit_profiles(data, await asyncio.to_thread(changes, fields))
                return web.json_response(
                    dict(html=await self.rendered(guild, member, session, data))
                )
        except (ValueError, TypeError) as error:
            return web.json_response(dict(error=str(error)), status=400)

    async def validate_render(self, member, data):
        for key in data["selected"]:
            profile = data["drafts"][key]
            if key == "welcome_image":
                await self.center.bot.server_settings.render_welcome_card(member, design=profile)
            else:
                await asyncio.to_thread(render_menu, profile, "PREVIEW")

    async def save(self, request):
        guild, member = await self.center.administrator(request)
        self.origin(request)
        try:
            async with submitted(request) as fields:
                async with self.locks.setdefault(guild.id, asyncio.Lock()):
                    action = fields.get("action", "")
                    if action == "discard":
                        draft = await self.drafts.get(guild.id, member.id, FEATURE, 0)
                        if not draft or fields.get("draft_revision") != draft["revision"]:
                            raise ValueError("Reload before discarding the current draft.")
                        await self.drafts.delete(guild.id, member.id, FEATURE, 0, draft["revision"])
                        return self.redirect(
                            guild, "Private draft discarded. Live menus are unchanged."
                        )
                    session, draft, data, source = await self.load(
                        guild, member, fields.getall("selected", []), fields.get("editing")
                    )
                    self.check(fields, session, draft, source)
                    if action not in {"draft", "apply", "select", "remove", "switch", "restore"}:
                        raise ValueError("Choose an available appearance action.")
                    if action == "restore":
                        for key in data["selected"]:
                            data["drafts"][key] = default_profile(key) | dict(
                                saved_colors=data["drafts"][key].get("saved_colors", {})
                            )
                    else:
                        data = edit_profiles(data, await asyncio.to_thread(changes, fields))
                    if action in {"select", "remove", "switch"}:
                        key = fields.get("target", "")
                        if key not in session.targets:
                            raise ValueError("Choose an existing menu in this server.")
                        if action == "select":
                            selected = list(dict.fromkeys(data["selected"] + [key]))
                            # Incompatible groups require the explicit replace-selection checkbox.
                            if fields.get("replace") == "on":
                                selected = [key]
                            self.scope(session, selected)
                            await session.select(selected)
                            for target in selected:
                                data["drafts"].setdefault(target, session.drafts[target])
                            data["selected"], data["editing"] = selected, key
                        elif action == "remove":
                            if key not in data["selected"] or len(data["selected"]) == 1:
                                raise ValueError("Keep at least one selected menu.")
                            data["selected"].remove(key)
                            if data["editing"] == key:
                                data["editing"] = data["selected"][0]
                        else:
                            if key not in data["selected"]:
                                raise ValueError("Preview a selected menu.")
                            data["editing"] = key
                    await self.validate_render(member, data)
                    if action == "apply":
                        profiles = copy.deepcopy(session.profiles)
                        if "checklist" in data["selected"]:
                            profiles = {
                                k: v
                                for k, v in profiles.items()
                                if not k.startswith("checklist:") or k in data["selected"]
                            }
                        for key in data["selected"]:
                            profiles[key] = data["drafts"][key]
                        await self.repository.apply_designs(guild.id, profiles, session.revision)
                        if draft:
                            await self.drafts.delete(
                                guild.id, member.id, FEATURE, 0, draft["revision"]
                            )
                        notice = await self.refresh(guild, profiles, data["selected"])
                        return self.redirect(guild, notice, data["selected"], data["editing"])
                    await self.drafts.save(
                        guild.id,
                        member.id,
                        FEATURE,
                        0,
                        draft["revision"] if draft else "",
                        source,
                        data,
                    )
                    return self.redirect(guild, "Private draft saved. Live menus are unchanged.")
        except (ValueError, TypeError) as error:
            return web.json_response(dict(error=str(error)), status=400)

    async def refresh(self, guild, profiles, selected):
        from ky_bot.design.menu_design import profile_for

        checklists = getattr(self.center.bot, "checklists", None)
        if checklists:
            for board in checklists.store.boards():
                if board["guild"] == guild.id and (
                    "checklist" in selected or f"checklist:{board['channel']}" in selected
                ):
                    style = profile_for(profiles, f"checklist:{board['channel']}")["style"]
                    checklists.store.update_board(board["channel"], style=style, dirty=1)
            checklists.wakeup.set()
        from .styling import save_palettes

        notice = "Appearance applied. Reopen or refresh server menus to see their updated designs."
        for key in selected:
            state = profiles[key].get("_dashboard_colors")
            if state:
                try:
                    await save_palettes(self.center.bot, guild.id, state)
                except ValueError:
                    notice += " A shared color name conflicts; the design retains its saved colors."
        if "askdm" in selected and (cog := self.center.bot.get_cog("AskDM")):
            try:
                await cog.refresh_design(guild)
            except (discord.HTTPException, ValueError):
                notice += " Refresh the Ask to DM/FR panel after restoring channel access."
        return notice

    @staticmethod
    def redirect(guild, notice, selected=None, editing=None):
        query = dict(notice=notice)
        if selected:
            query.update(selected=selected, editing=editing)
        return web.HTTPSeeOther(
            ROOT + f"manage/{guild.id}/{FEATURE}?" + urlencode(query, doseq=True)
        )
