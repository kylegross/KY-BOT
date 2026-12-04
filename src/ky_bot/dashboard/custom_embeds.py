"""Administrator-only saved embed editing over the existing publishing service."""

import asyncio
import copy
import json
import re
from html import escape
from types import SimpleNamespace
from urllib.parse import urlencode

import discord
from aiohttp import web

from ky_bot.custom_embeds.artwork import standard_image
from ky_bot.custom_embeds.model import defaults, image_upload, render, validate
from ky_bot.design.controls import FIELD_STYLES
from ky_bot.design.typography import HEADING_LAYOUTS

from . import ROOT, STATIC
from .channel_picker import channel_picker
from .role_editor import preview_html, section
from .roles import hidden, select
from .styling import editor as styling_editor

BASE = ROOT + "manage/{guild:[0-9]{1,20}}/custom-embeds"
TOKEN = re.compile(r"[a-f0-9]{32}\Z")


def field(name, label, value="", *, maximum=200, multiline=False):
    if multiline:
        return (
            f'<label>{label}<textarea name="{name}" maxlength="{maximum}">'
            f"{escape(value)}</textarea></label>"
        )
    return (
        f'<label>{label}<input name="{name}" maxlength="{maximum}" '
        f'value="{escape(str(value), quote=True)}"></label>'
    )


def new_data():
    return defaults() | dict(
        header_mode="ky",
        footer_mode="ky",
        dashboard_artwork=True,
        header=standard_image("header", "silver_neon"),
        footer=standard_image("footer", "silver_neon"),
        header_finish="silver_neon",
        footer_finish="silver_neon",
        text_finish="silver_neon",
        color="D6E2F3",
        title_style="decorative",
    )


def parse(fields, previous):
    data = copy.deepcopy(previous)
    for key in (
        "name",
        "title",
        "body",
        "footer_text",
        "title_style",
        "body_style",
        "footer_style",
        "header_title",
        "footer_image_text",
        "header_mode",
        "footer_mode",
        "footer_content",
    ):
        data[key] = str(fields.get(key, data[key]))
    for key in ("line_layout", "title_line_layout", "body_line_layout", "footer_line_layout"):
        data[key] = fields.get(key) or None
    for key in ("header_frame", "footer_frame", "header_tint", "footer_tint"):
        data[key] = fields.get(key) == "on"
    data["dashboard_artwork"] = True
    data["header_title"] = data["header_title"].upper()
    for key in ("header_mode", "footer_mode"):
        if data[key] not in {"ky", "custom", "none"}:
            raise ValueError("Choose a supported artwork mode.")
    if data["footer_content"] not in {"emblem", "text", "icon", "none"}:
        raise ValueError("Choose supported footer content.")
    try:
        data["channel"] = int(fields.get("channel") or 0)
        data["sticky_every"] = int(fields.get("sticky_every") or 0) if fields.get("sticky") else 0
    except (ValueError, TypeError):
        raise ValueError("Choose a valid channel and sticky message count.") from None
    if data["channel"] < 0 or data["channel"] >= 2**64:
        raise ValueError("Choose a channel in this server.")
    data["styling"] = fields.get("styling") or None
    try:
        data["sections"] = json.loads(fields.get("sections", "[]"))
    except (ValueError, TypeError):
        raise ValueError("Reload the custom sections editor.") from None
    for kind in ("header", "footer", "footer_icon"):
        upload = fields.get("image_" + kind)
        if isinstance(upload, web.FileField) and upload.filename:
            raw = upload.file.read(8 * 1024 * 1024 + 1)
            data[kind] = image_upload(raw)
            if kind != "footer_icon":
                data[kind + "_mode"] = "custom"
        if kind != "footer_icon" and data[kind + "_mode"] == "ky" and not data[kind]:
            data[kind] = standard_image(kind, "silver_neon")
    return validate(data)


class DashboardEmbeds:
    def __init__(self, center):
        self.center = center

    def register(self, router):
        router.add_get(ROOT + "custom-embeds.js", self.script)
        router.add_post(BASE + "/preview", self.preview)
        router.add_get(BASE, self.page)
        router.add_post(BASE, self.save)

    async def script(self, request):
        return web.FileResponse(STATIC / "custom-embeds.js")

    def cog(self):
        cog = self.center.bot.get_cog("CustomEmbeds")
        if cog is None:
            raise web.HTTPServiceUnavailable(text="Custom Embeds is temporarily unavailable.")
        return cog

    def origin(self, request):
        if request.headers.get("Origin") != self.center.dashboard.settings.origin:
            raise web.HTTPForbidden()

    async def record(self, guild, token):
        if token and not TOKEN.fullmatch(token):
            raise ValueError("Choose a saved embed from this server.")
        return await self.cog().store.get(guild.id, token) if token else None

    async def page(self, request):
        guild, member = await self.center.administrator(request)
        try:
            row = await self.record(guild, request.query.get("entry", ""))
            screen = request.query.get("view", "editor")
            content = (
                await self.library(guild, screen)
                if screen in {"library", "sticky"}
                else self.editor(guild, row, palettes=await self.palettes(guild.id))
            )
            return self.center.layout(
                guild, member.id, "custom-embeds", content, notice=request.query.get("notice", "")
            )
        except ValueError as error:
            return self.center.layout(
                guild, member.id, "custom-embeds", "", notice=str(error), error=True
            )

    async def library(self, guild, screen):
        rows = []
        for ident, name, channel, message, deleted in await self.cog().store.listing(guild.id):
            if deleted:
                continue
            row = await self.cog().store.get(guild.id, ident)
            if screen == "sticky" and not row["draft"]["sticky_every"]:
                continue
            rows.append(
                '<article class="setting"><h2>'
                + escape(name)
                + "</h2><p>"
                + ("Published" if message else "Saved draft")
                + (
                    f" · Repost after {row['draft']['sticky_every']} messages"
                    if row["draft"]["sticky_every"]
                    else ""
                )
                + f'</p><div class="setting-actions"><a class="button" href="?entry={ident}">'
                "Edit embed</a></div></article>"
            )
        return self.navigation(screen) + ("".join(rows) or "<p>No saved embeds yet.</p>")

    @staticmethod
    def navigation(screen="editor"):
        return (
            '<nav class="role-rail embed-navigation" aria-label="Embed menus">'
            + "".join(
                f'<a class="button" href="?view={key}"'
                f"{' aria-current=page' if key == screen else ''}>{label}</a>"
                for key, label in (
                    ("editor", "Create Embed"),
                    ("library", "Saved Embeds"),
                    ("sticky", "Sticky Messages"),
                )
            )
            + "</nav>"
        )

    async def palettes(self, guild):
        repository = getattr(getattr(self.center.bot, "server_settings", None), "repository", None)
        return await repository.get_palettes(guild) if repository else {}

    def editor(self, guild, row, *, data=None, palettes=None):
        data = data or (row["draft"] if row else new_data())
        content = "".join(
            field(key, label, data[key], maximum=maximum, multiline=multi)
            + (
                select(key + "_style", label + " style", FIELD_STYLES.items(), data[key + "_style"])
                if key in {"title", "body"}
                else ""
            )
            for key, label, maximum, multi in (
                ("title", "Embed title", 200, False),
                ("body", "Message", 3500, True),
            )
        )
        content += field("footer_text", "Footer text", data["footer_text"])
        content += select(
            "footer_style", "Footer text style", FIELD_STYLES.items(), data["footer_style"]
        )
        destination = field("name", "Saved embed name", data["name"], maximum=64)
        destination += channel_picker(guild, "Destination channel", [data["channel"]])
        groups = section("Destination & details", "Name and channel", destination)
        groups += section("Content", "Title, message and footer", content, opened=True)
        for kind in ("header", "footer"):
            body = select(
                kind + "_mode",
                "Artwork",
                [("ky", "KY BOT design"), ("custom", "Uploaded image"), ("none", "No image")],
                data[kind + "_mode"],
            )
            key = "header_title" if kind == "header" else "footer_image_text"
            body += field(
                key,
                "Header text · all caps" if kind == "header" else "Footer artwork text",
                data[key],
                maximum=80,
            )
            body += (
                f'<label>Upload image<input type="file" name="image_{kind}" '
                'accept="image/png,image/jpeg,image/webp"></label>'
            )
            for flag, label in (
                ("frame", "Show frame"),
                ("tint", "Apply palette to uploaded artwork"),
            ):
                body += f'<label class="check"><input type="checkbox" name="{kind}_{flag}"'
                body += (" checked" if data[kind + "_" + flag] else "") + f">{label}</label>"
            if kind == "footer":
                body += select(
                    "footer_content",
                    "Footer content",
                    [
                        ("emblem", "KY BOT emblem"),
                        ("text", "Custom text"),
                        ("icon", "Custom icon"),
                        ("none", "None"),
                    ],
                    data["footer_content"],
                )
                body += (
                    '<label>Custom footer icon<input type="file" name="image_footer_icon" '
                    'accept="image/png,image/jpeg,image/webp"></label>'
                )
            groups += section(kind.title() + " artwork", "Image, wording and frame", body)
        groups += section(
            "Custom sections",
            "Up to five sections",
            "<div data-embed-sections></div>"
            '<div class="setting-actions"><button type="button" class="button" '
            "data-embed-add-section>Add section</button></div>",
        )
        groups += styling_editor(data, palettes=palettes)
        layouts = "".join(
            select(key, label, [("", "Follow default"), *HEADING_LAYOUTS.items()], data[key] or "")
            for key, label in (
                ("line_layout", "Default lettering layout"),
                ("title_line_layout", "Main title layout"),
                ("body_line_layout", "Message lettering layout"),
                ("footer_line_layout", "Footer lettering layout"),
            )
        )
        groups += section("Lettering layout", "Default and individual layouts", layouts)
        sticky = '<label class="check"><input type="checkbox" name="sticky"'
        sticky += (
            " checked" if data["sticky_every"] else ""
        ) + ">Keep this embed near the bottom of its channel</label>"
        sticky += field(
            "sticky_every",
            "Repost after this many new messages",
            data["sticky_every"] or 5,
            maximum=5,
        )
        groups += section("Sticky delivery", "Repost after a message count", sticky)
        groups = groups.replace("<details name=", '<details class="setting" name=')
        actions = (
            '<div class="setting-actions"><button class="button" name="action" '
            'value="save">Save draft</button><button class="button primary" name="action" '
            'value="publish">Publish embed</button></div>'
        )
        if row:
            actions += (
                '<details class="embed-delete"><summary>Delete embed</summary>'
                "<p>Removes the saved embed and its published copy.</p>"
                '<button class="button" name="action" value="delete">Confirm delete</button>'
                "</details>"
            )
        return (
            self.navigation() + '<section class="embed-editor" data-custom-embed-editor>'
            "<div data-embed-preview></div>"
            '<p data-embed-status role="status"></p>'
            '<form method="post" enctype="multipart/form-data">'
            + hidden("entry", row["id"] if row else "")
            + hidden("revision", row["revision"] if row else "")
            + hidden("sections", json.dumps(data["sections"]))
            + groups
            + actions
            + "</form></section>"
        )

    async def preview(self, request):
        self.origin(request)
        guild, _ = await self.center.administrator(request)
        try:
            fields = await request.clone(client_max_size=32 * 1024 * 1024).post()
            row = await self.record(guild, fields.get("entry", ""))
            data = await asyncio.to_thread(parse, fields, row["draft"] if row else new_data())
            example = copy.deepcopy(data)
            if not example["title"]:
                example.update(title="YOUR EMBED TITLE", title_style="decorative")
            if example["header_mode"] != "none" and not example["header_title"]:
                example["header_title"] = "YOUR HEADER"
            if not example["body"]:
                example["body"] = "Your message appears here as you make changes below."
            view, files = await asyncio.to_thread(render, example)
            try:
                return web.json_response(
                    dict(html=preview_html(view, files), color=str(view.children[0].accent_colour))
                )
            finally:
                view.stop()
                for file in files:
                    file.close()
        except (ValueError, TypeError, KeyError) as error:
            return web.json_response(dict(error=str(error)), status=400)

    async def save(self, request):
        self.origin(request)
        guild, member = await self.center.administrator(request)
        fields = await request.clone(client_max_size=32 * 1024 * 1024).post()
        row, data = None, None
        try:
            cog = self.cog()
            row = await self.record(guild, fields.get("entry", ""))
            action = fields.get("action")
            if action not in {"save", "publish", "delete"}:
                raise ValueError("Choose save, publish, or delete.")
            if row and (row["revision"] != fields.get("revision") or row["deleted"]):
                raise ValueError("This embed changed. Refresh before saving.")
            if action == "delete":
                if not row:
                    raise ValueError("Choose a saved embed first.")
                async with cog.lock(row["id"]):
                    await cog.store.delete(guild.id, row["id"], row["revision"])
                    removed = await cog.clean(guild.id, row["id"])
                notice = (
                    "Embed deleted."
                    if removed
                    else "Removal queued; check access to the old channel."
                )
                raise web.HTTPSeeOther("?" + urlencode(dict(view="library", notice=notice)))
            data = await asyncio.to_thread(parse, fields, row["draft"] if row else new_data())
            if data["channel"] and not any(
                channel.id == data["channel"] for channel in guild.text_channels
            ):
                raise ValueError("Choose a text channel from this server.")
            if action == "publish":
                validate(data, publish=True)
            ident = row["id"] if row else await cog.store.create(guild.id)
            row = await cog.store.get(guild.id, ident)
            revision = await cog.store.save(
                guild.id,
                ident,
                fields["revision"] if fields.get("entry") else row["revision"],
                **data,
            )
            notice = "Draft saved."
            from .styling import save_palettes

            await save_palettes(self.center.bot, guild.id, data["styling"])
            if action == "publish":
                context = SimpleNamespace(guild=guild, guild_id=guild.id, user=member)
                notice = await cog.publish(context, ident, revision)
            raise web.HTTPSeeOther("?" + urlencode(dict(entry=ident, notice=notice)))
        except (ValueError, discord.HTTPException) as error:
            if row:
                row = await self.cog().store.get(guild.id, row["id"])
            notice = (
                str(error)
                if isinstance(error, ValueError)
                else "Discord could not complete this action. Your draft is saved; "
                "check channel permissions and try again."
            )
            return self.center.layout(
                guild,
                member.id,
                "custom-embeds",
                self.editor(guild, row, data=data),
                notice=notice,
                error=True,
            )
