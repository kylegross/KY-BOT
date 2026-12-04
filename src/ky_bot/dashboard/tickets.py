"""Administrator-only ticketing configuration backed by the existing ticket service."""

import asyncio
import copy
import json
import re
import uuid
from contextlib import asynccontextmanager
from html import escape
from urllib.parse import urlencode

import discord
from aiohttp import web

from ky_bot.tickets.artwork import normalize, public_files
from ky_bot.tickets.opening import (
    CONTROL_NAMES,
    STYLE_FIELDS,
    TEXT_FIELDS,
    OpenedPanel,
    example_ticket,
    opening_design,
    validate_opening,
)
from ky_bot.tickets.sections import new_section
from ky_bot.tickets.store import new_panel, new_type, validate
from ky_bot.tickets.styling import apply as apply_styling
from ky_bot.tickets.views import PublicPanel

from . import ROOT, STATIC
from .role_editor import preview_html
from .styling import save_palettes
from .ticket_editor import (
    STATUS_LABELS,
    builder,
    defaults_editor,
    navigation,
    panel_library,
    type_editor,
)
from .ticket_settings import parse_settings

BASE = ROOT + "manage/{guild:[0-9]{1,20}}/tickets"
TOKEN = re.compile(r"[a-f0-9]{32}\Z")


@asynccontextmanager
async def submitted(request):
    fields = await request.clone(client_max_size=64 * 1024 * 1024).post()
    try:
        yield fields
    finally:
        for field in fields.values():
            if isinstance(field, web.FileField):
                field.file.close()


def token(value):
    if not isinstance(value, str) or not TOKEN.fullmatch(value):
        raise ValueError("Choose an entry from this server’s ticketing menu.")
    return value


def text(fields, name, fallback="", limit=200):
    value = str(fields.get(name, fallback) or "")
    if len(value) > limit:
        raise ValueError(
            "Keep " + name.split(".")[-1].replace("_", " ") + f" under {limit} characters."
        )
    return value


def json_field(fields, name, default):
    raw = fields.get(name)
    if raw is None:
        return copy.deepcopy(default)
    if not isinstance(raw, str) or len(raw) > 64000:
        raise ValueError("Reload this ticket editor before saving.")
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        raise ValueError("Reload this ticket editor before saving.") from None


def emoji_value(fields, name, guild):
    from ky_bot.admin_functions.autoreact.service import parse_emojis

    value = text(fields, name, limit=100)
    if value == "custom":
        value = text(fields, name + "_custom", limit=100)
    if value and len(parse_emojis(value, guild)) != 1:
        raise ValueError("Choose exactly one available emoji for each button.")
    return value


def parse_design(fields, data, prefix, guild, *, opened=False):
    value = copy.deepcopy(data)
    for key, limit in {
        "title": 120,
        "header_title": 80,
        "introduction": 250,
        "description": 1500,
        "footer_banner_text": 80,
        "footer": 200,
        "image": 500,
    }.items():
        value[key] = text(fields, prefix + key, value.get(key) or "", limit)
    value["header_title"] = value["header_title"].upper()
    for side, limit in (("before", 1500), ("after", 1000)):
        for key, maximum in (
            ("_text", limit),
            ("_heading", 80),
            ("_style", 40),
            ("_heading_style", 40),
        ):
            value[side + key] = text(
                fields, prefix + side + key, value.get(side + key) or "", maximum
            )
        if side == "before" and fields.get(prefix + "before_default") == "on":
            value["before_text"] = None
        for part in ("heading", "body"):
            key = side + "_" + part + "_line_layout"
            value[key] = text(fields, prefix + key, value.get(key) or "", 40) or None
        extras = json_field(fields, prefix + side + "_sections", value.get(side + "_sections", []))
        if not isinstance(extras, list) or len(extras) > 3:
            raise ValueError("Use up to three additional sections on each side of the controls.")
        value[side + "_sections"] = []
        allowed = set(new_section())
        for block in extras:
            if not isinstance(block, dict):
                raise ValueError("Reload the section editor.")
            value[side + "_sections"].append(
                new_section() | {key: item for key, item in block.items() if key in allowed}
            )
    for kind in ("header", "footer"):
        value[kind + "_mode"] = text(
            fields, prefix + kind + "_mode", value.get(kind + "_mode", "ky"), 20
        )
    value["footer_content"] = text(
        fields, prefix + "footer_content", value.get("footer_content", "emblem"), 20
    )
    for kind in ("header", "footer", "footer_icon"):
        upload = fields.get(prefix + kind + "_upload")
        if isinstance(upload, web.FileField) and upload.filename:
            raw = upload.file.read(8 * 1024 * 1024 + 1)
            value[kind + "_custom" if kind != "footer_icon" else kind] = normalize(raw, kind)
            if kind == "footer_icon":
                value["footer_content"] = "icon"
            else:
                value[kind + "_mode"] = "custom"
    if fields.get(prefix + "styling"):
        value = apply_styling(value, fields[prefix + "styling"])
    if opened:
        for key in TEXT_FIELDS:
            value[key] = text(fields, prefix + key, value[key], 300)
        for key in STYLE_FIELDS:
            value[key] = text(fields, prefix + key, value[key], 40)
        value["status_labels"] = {
            key: text(
                fields, prefix + "status." + key, value.get("status_labels", {}).get(key, label), 80
            )
            for key, label in STATUS_LABELS.items()
        }
        value["control_labels"] = {}
        for key, label in CONTROL_NAMES.items():
            value["control_labels"][key] = dict(
                label=text(fields, prefix + "button." + key + ".label", label, 80),
                emoji=emoji_value(fields, prefix + "button." + key + ".emoji", guild),
                style=text(fields, prefix + "button." + key + ".style", "gray", 20),
            )
        validate_opening(value)
    return value


def fresh_panel():
    return new_panel("") | dict(
        title="Open a ticket",
        header_title="OPEN A TICKET",
        footer="",
        description="",
        before_text="",
        header_finish="silver_neon",
        footer_finish="silver_neon",
        color="D6E2F3",
        introduction="Choose a topic below to open a private ticket.",
    )


class DashboardTickets:
    def __init__(self, center):
        self.center = center

    def register(self, router):
        router.add_get(ROOT + "tickets.js", self.script)
        router.add_get(BASE, self.page)
        router.add_post(BASE, self.save)
        router.add_post(BASE + "/preview", self.preview)

    async def script(self, request):
        return web.FileResponse(STATIC / "tickets.js")

    def cog(self):
        cog = self.center.bot.get_cog("Tickets")
        if cog is None:
            raise web.HTTPServiceUnavailable(text="Ticketing is temporarily unavailable.")
        return cog

    def origin(self, request):
        if request.headers.get("Origin") != self.center.dashboard.settings.origin:
            raise web.HTTPForbidden()

    async def palettes(self, guild):
        repository = getattr(getattr(self.center.bot, "server_settings", None), "repository", None)
        return await repository.get_palettes(guild) if repository else {}

    @staticmethod
    def base(guild):
        return f"{ROOT}manage/{guild.id}/tickets"

    def layout(self, guild, member, content, *, notice="", error=False):
        return self.center.layout(guild, member.id, "tickets", content, notice=notice, error=error)

    async def page(self, request):
        guild, member = await self.center.administrator(request)
        revision, config = await self.cog().store.config(guild.id)
        view = request.query.get("view", "builder")
        try:
            if view == "defaults":
                content = defaults_editor(guild, config, revision)
            elif view == "panels":
                content = panel_library(config, revision)
            elif view == "queue":
                content = await self.queue(guild)
            elif view == "access":
                content = self.access_review(
                    guild, config, revision, request.query.get("entry", "")
                )
            elif view in {"builder", "types"}:
                collection = "panels" if view == "builder" else "types"
                ident = request.query.get("entry", "")
                is_new = not ident
                if ident:
                    token(ident)
                    if ident not in config[collection]:
                        raise ValueError("That entry is not available in this server.")
                else:
                    ident = uuid.uuid4().hex
                palettes = await self.palettes(guild.id)
                if view == "builder":
                    content = builder(
                        guild,
                        config,
                        revision,
                        ident,
                        config["panels"].get(ident) or fresh_panel(),
                        palettes,
                        new=is_new,
                        surface=(
                            "opened" if request.query.get("surface") == "opened" else "public"
                        ),
                    )
                else:
                    kind = config["types"].get(ident) or (
                        new_type("") | dict(questions=[], heading_style="decorative")
                    )
                    content = type_editor(
                        guild, config, revision, ident, kind, palettes, new=is_new
                    )
            else:
                raise web.HTTPNotFound()
            if view in {"builder", "types", "defaults"}:
                content += self.access_links(revision, request.query.get("entry", ""), view)
            return self.layout(guild, member, content, notice=request.query.get("notice", ""))
        except ValueError as error:
            return self.layout(guild, member, navigation(view), notice=str(error), error=True)

    def parse(self, fields, config, guild, *, preview=False):
        result = copy.deepcopy(config)
        view = fields.get("view")
        ident = fields.get("entry", "")
        if view == "defaults":
            result["defaults"] = parse_settings(fields, config["defaults"], guild)
            result["enabled"] = fields.get("enabled") == "on"
        elif view == "builder":
            token(ident)
            panel = result["panels"].get(ident)
            if not panel and fields.get("new") != "1":
                raise ValueError("Choose a saved panel from this server.")
            panel = panel or fresh_panel()
            if fields.get("new") == "1" and ident in config["panels"]:
                raise ValueError("This draft was already saved. Reload its saved entry.")
            value = parse_design(fields, panel, "public.", guild)
            value["name"] = text(fields, "panel_name", panel["name"], 80).strip()
            if not preview and not value["name"]:
                raise ValueError("Give the saved panel a name.")
            if not value["title"].strip() and not preview:
                raise ValueError("Give the panel a public title.")
            value["name"] = value["name"] or "Panel preview"
            try:
                value["channel"] = int(fields.get("channel") or 0)
            except (ValueError, TypeError):
                raise ValueError("Choose a text channel from this server.") from None
            if value["channel"] and not any(c.id == value["channel"] for c in guild.text_channels):
                raise ValueError("Choose a text channel from this server.")
            value["enabled"] = fields.get("panel_enabled") == "on"
            value["types"] = list(dict.fromkeys(fields.getall("types", [])))
            if len(value["types"]) > 25 or any(t not in result["types"] for t in value["types"]):
                raise ValueError("Choose up to 25 ticket types from this server.")
            value["overrides"] = parse_settings(fields, config["defaults"], guild, inherited=True)
            welcome = (config["defaults"] | value["overrides"])["welcome"]
            if fields.get("surface") == "opened" or fields.get("opened_changed") == "1":
                value["opening_panel"] = parse_design(
                    fields, opening_design(panel, welcome=welcome), "opened.", guild, opened=True
                )
            result["panels"][ident] = value
        elif view == "types":
            token(ident)
            kind = result["types"].get(ident)
            if not kind and fields.get("new") != "1":
                raise ValueError("Choose a saved ticket type from this server.")
            if fields.get("new") == "1" and ident in config["types"]:
                raise ValueError("This ticket type was already saved. Reload it before editing.")
            value = kind or new_type("")
            for key, limit in (
                ("name", 80),
                ("description", 300),
                ("section_title", 80),
                ("button_label", 80),
                ("heading_style", 40),
                ("description_style", 40),
            ):
                value[key] = text(fields, key, value.get(key) or "", limit)
            value["name"] = value["name"].strip() or ("Topic preview" if preview else "")
            value["section_title"] = value["section_title"].strip() or None
            value["button_label"] = value["button_label"].strip() or None
            value["heading_line_layout"] = text(fields, "heading_line_layout", limit=40) or None
            value["emoji"] = emoji_value(fields, "emoji", guild)
            value["enabled"] = fields.get("enabled") == "on"
            value["questions"] = json_field(fields, "questions", value["questions"])
            if not isinstance(value["questions"], list) or any(
                not isinstance(q, str) for q in value["questions"]
            ):
                raise ValueError("Use a list of up to five intake questions.")
            value["overrides"] = parse_settings(fields, config["defaults"], guild, inherited=True)
            if fields.get("custom_topic_colors") == "on":
                value = apply_styling(value, fields.get("styling"), topic=True)
            else:
                for key in (
                    "styling",
                    "styling_baseline",
                    "heading_finish",
                    "heading_color",
                    "heading_line_color",
                ):
                    value[key] = None
            result["types"][ident] = value
        else:
            raise ValueError("Choose a ticketing view.")
        validate(result)
        return result, ident

    async def preview(self, request):
        self.origin(request)
        guild, _ = await self.center.administrator(request)
        async with submitted(request) as fields:
            return await self.render_preview(fields, guild)

    async def render_preview(self, fields, guild):
        view, files = None, []
        try:
            _, config = await self.cog().store.config(guild.id)
            config, ident = await asyncio.to_thread(self.parse, fields, config, guild, preview=True)
            surface = fields.get("surface", "public")
            if fields["view"] == "types":
                panel = new_panel("Topic preview") | dict(
                    title="",
                    footer="",
                    before_text="",
                    header_mode="none",
                    footer_mode="none",
                    types=[ident],
                    channel=0,
                )
                ident = uuid.uuid4().hex
                config["panels"][ident] = panel
                surface = "public"
            if surface == "opened":
                design = opening_design(config["panels"][ident])
                example = example_ticket(design)
                example["answers"] = [
                    ("How can staff help?", "Your member’s response appears here.")
                ]
                state = fields.get("preview_state", "waiting_staff")
                if state not in {"waiting_staff", "pending_approval", "closed"}:
                    raise ValueError("Choose a supported preview state.")
                example["state"] = state
                view = OpenedPanel(design, example, preview=True)
                files = await asyncio.to_thread(public_files, design)
            else:
                if not config["panels"][ident]["types"]:
                    demo = uuid.uuid4().hex
                    config["types"][demo] = new_type("YOUR TICKET TOPIC") | dict(
                        heading_style="decorative",
                        description="Your topic description appears here.",
                    )
                    config["panels"][ident]["types"] = [demo]
                page = int(fields.get("preview_page") or "0")
                view = PublicPanel(config, ident, preview=True, page=page)
                files = await asyncio.to_thread(
                    public_files, config["panels"][ident], config, ident, page
                )
            html = preview_html(view, files)
            # Preview pagination uses local form state and never opens a live ticket.
            from ky_bot.tickets.presentation import visible_types

            _, current, pages = visible_types(config, ident) if surface != "opened" else ([], 0, 1)
            if surface != "opened":
                _, current, pages = visible_types(
                    config, ident, int(fields.get("preview_page") or "0")
                )
            return web.json_response(
                dict(html=html, color=str(view.panel.accent_colour), page=current, pages=pages)
            )
        except (ValueError, TypeError, KeyError, IndexError) as error:
            return web.json_response(dict(error=str(error)), status=400)
        finally:
            if view is not None:
                view.stop()
            for file in files:
                file.close()

    async def save(self, request):
        self.origin(request)
        guild, member = await self.center.administrator(request)
        async with submitted(request) as fields:
            return await self.save_fields(fields, guild, member)

    async def save_fields(self, fields, guild, member):
        cog = self.cog()
        view, ident = fields.get("view", "builder"), fields.get("entry", "")
        try:
            async with cog.config_lock:
                revision, config = await cog.store.config(guild.id)
                if (fields.get("revision") or None) != revision:
                    raise ValueError("Ticket settings changed. Reload before saving.")
                action = fields.get("action")
                if action == "delete":
                    if fields.get("confirm") != "delete-panel" or ident not in config["panels"]:
                        raise ValueError("Confirm deletion of a saved panel in this server.")
                    await self.delete_panel(guild, config["panels"][ident])
                    del config["panels"][ident]
                    revision = await cog.store.configure(guild.id, revision, config)
                    notice, view, ident = "Ticket panel deleted.", "panels", ""
                elif action in {"save", "publish", "reset"}:
                    if action == "publish" and view != "builder":
                        raise ValueError("Choose a panel before publishing.")
                    if action == "reset" and view not in {"builder", "types"}:
                        raise ValueError(
                            "Choose a panel or ticket type before resetting overrides."
                        )
                    config, ident = await asyncio.to_thread(self.parse, fields, config, guild)
                    if action == "reset":
                        collection = "panels" if view == "builder" else "types"
                        config[collection][ident]["overrides"] = {}
                    revision = await cog.store.configure(guild.id, revision, config)
                    if view == "builder":
                        for data in (
                            config["panels"][ident],
                            config["panels"][ident].get("opening_panel") or {},
                        ):
                            await save_palettes(self.center.bot, guild.id, data.get("styling"))
                    elif view == "types":
                        await save_palettes(
                            self.center.bot, guild.id, config["types"][ident].get("styling")
                        )
                    notice = "Ticket settings saved." if view == "defaults" else "Draft saved."
                elif action == "check-logs":
                    settings = self.scope_settings(config, ident)
                    from ky_bot.tickets.log_access import scope_destinations

                    destinations = scope_destinations(config, ident, settings)
                    if not destinations:
                        raise ValueError("Choose log destinations and save the settings first.")
                    for cid in destinations:
                        await cog.validate_log(guild.get_channel(cid), settings)
                    notice = "Selected log destinations passed the privacy check."
                elif action == "apply-access":
                    if fields.get("confirm_access") != "on":
                        raise ValueError("Review and confirm the listed log access changes first.")
                    from ky_bot.tickets.log_access import scope_destinations

                    settings = self.scope_settings(config, ident)
                    targets = scope_destinations(config, ident, settings)
                    expected = sorted(str(cid) for cid in targets)
                    if sorted(fields.getall("access_channels", [])) != expected:
                        raise ValueError("Log destinations changed. Review channel access again.")
                    notice = ""
                else:
                    raise ValueError("Choose a supported ticketing action.")
            # Publishing acquires the same service lock and rechecks the saved revision.
            if action == "publish":
                await cog.publish(guild, ident, revision)
                notice = "Ticket panel published."
            elif action == "apply-access":
                applied = await cog.apply_log_access(guild, ident or None, settings, revision)
                notice = f"Updated viewing access in {applied} selected log channel(s)."
                view = "defaults"
            query = dict(view=view, notice=notice)
            if ident:
                query["entry"] = ident
            if view == "builder":
                query["surface"] = fields.get("surface", "public")
            raise web.HTTPSeeOther(self.base(guild) + "?" + urlencode(query))
        except (ValueError, TypeError, KeyError, discord.HTTPException) as error:
            message = (
                str(error)
                if not isinstance(error, discord.HTTPException)
                else (
                    "Discord could not complete this action. "
                    "Check the selected channel’s permissions."
                )
            )
            link = self.base(guild) + "?" + urlencode(dict(view=view, entry=ident))
            return self.layout(
                guild,
                member,
                navigation(view)
                + f'<a class="button" href="{escape(link, quote=True)}">Reload ticket editor</a>',
                notice=message,
                error=True,
            )

    async def delete_panel(self, guild, panel):
        if panel["message"]:
            channel = guild.get_channel(panel["published_channel"])
            if channel is None:
                raise ValueError(
                    "The published panel channel is unavailable. Check access before deletion."
                )
            try:
                message = await channel.fetch_message(panel["message"])
                if message.author.id != self.center.bot.user.id:
                    raise ValueError("The saved message does not belong to KY BOT.")
                await message.delete()
            except discord.NotFound:
                pass

    @staticmethod
    def scope_settings(config, ident):
        if ident in config["panels"]:
            return config["defaults"] | config["panels"][ident]["overrides"]
        if ident in config["types"]:
            return config["defaults"] | config["types"][ident]["overrides"]
        if ident:
            raise ValueError("Choose a saved ticketing scope from this server.")
        return config["defaults"]

    @staticmethod
    def access_links(revision, ident, view):
        from .roles import hidden

        form = (
            '<form method="post" class="ticket-access-actions">'
            '<input type="hidden" name="action" value="check-logs">'
            f'<input type="hidden" name="entry" value="{escape(ident)}">'
            + hidden("view", view)
            + hidden("revision", revision)
        )
        return form + (
            '<button class="button" type="submit">Check saved log privacy</button>'
            f'<a class="button" href="?{urlencode(dict(view="access", entry=ident))}">'
            "Review log access changes</a></form>"
        )

    def access_review(self, guild, config, revision, ident):
        from ky_bot.tickets.log_access import channel_viewers, scope_destinations

        from .roles import hidden

        if ident and ident not in config["panels"] and ident not in config["types"]:
            raise ValueError("Choose a saved ticketing scope from this server.")
        settings = self.scope_settings(config, ident)
        targets = scope_destinations(config, ident, settings)
        content = (
            navigation("defaults") + '<article class="setting"><h2>Review log channel access</h2>'
        )
        if not targets:
            return content + "<p>Choose destinations and save the settings first.</p></article>"
        content += (
            "<p>Only the channels listed below will be updated. Viewing will be restricted "
            "to the configured log viewers, Discord administrators, and KY BOT. Other role "
            "and member viewing overrides will be restricted; "
            "unrelated permissions are preserved.</p>"
            "<ul>"
        )
        for cid in sorted(targets):
            channel = guild.get_channel(cid)
            name = channel.name if channel else str(cid)
            roles = channel_viewers(config, cid, settings)
            names = ", ".join(
                guild.get_role(r).name if guild.get_role(r) else str(r) for r in roles
            )
            content += (
                "<li># " + escape(name) + " · " + escape(names or "Administrators only") + "</li>"
            )
        content += '</ul><form method="post">' + hidden("action", "apply-access")
        content += (
            hidden("view", "defaults") + hidden("entry", ident) + hidden("revision", revision)
        )
        content += "".join(hidden("access_channels", cid) for cid in sorted(targets))
        content += (
            '<label class="check"><input type="checkbox" name="confirm_access" required>'
            "I confirm these viewing changes for the listed log channels.</label>"
            '<div class="setting-actions"><a class="button" href="?view=defaults">Cancel</a>'
            '<button class="button primary" type="submit">Apply listed access changes</button>'
            "</div></form></article>"
        )
        return content

    async def queue(self, guild):
        rows = await self.cog().store.listed(guild.id)
        active = [row for row in rows if row["state"] not in {"closed", "deleted", "failed"}]
        content = (
            navigation("queue")
            + f'<article class="setting"><h2>Active tickets</h2><p>{len(active)} active · '
            f"{sum(not row['claimed'] for row in active)} unclaimed</p>"
        )
        closed = [row for row in rows if row["closed_at"]]
        ratings = [row["rating"] for row in closed if row["rating"]]
        times = {
            "Average first reply": [
                (row["first_response"] - row["created"]) / 60
                for row in rows
                if row.get("first_response")
            ],
            "Average resolution": [(row["closed_at"] - row["created"]) / 60 for row in closed],
        }
        for label, values in times.items():
            value = f"{sum(values) / len(values):.0f} min" if values else "—"
            content += f'<p class="ticket-help">{label}: {value}</p>'
        rating = f"{sum(ratings) / len(ratings):.1f}/5" if ratings else "No ratings yet"
        content += f'<p class="ticket-help">{len(closed)} closed · {rating}</p>'
        if not active:
            content += "<p>No active tickets.</p>"
        for row in active:
            content += (
                '<div class="ticket-queue-row"><strong>'
                + escape(row.get("type_name", "Ticket"))
                + "</strong> · "
                + escape(row.get("owner_username", str(row["owner"])))
                + " · "
                + escape(row["state"].replace("_", " "))
                + " · "
                + escape(row["priority"])
                + (f" · Assigned to {row['claimed']}" if row["claimed"] else " · Unclaimed")
                + '<div class="setting-actions"><a class="button" '
                f'href="https://discord.com/channels/{guild.id}/{row["channel"]}" '
                'target="_blank" rel="noopener">Open ticket in Discord</a></div></div>'
            )
        return content + "</article>"
