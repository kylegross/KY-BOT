"""Guild-scoped dashboard controls backed by the Command Center's services."""

import re
from html import escape

import discord
from aiohttp import web

from ky_bot.design.footers import MAX_UPLOAD

from . import ROOT

MANAGE = ROOT + "manage/"
SECTIONS = {
    "overview": "Command Center Setup",
    "welcome": "Welcome Experience",
    "logs": "Logs",
}
EXCLUDABLE = {
    discord.ChannelType.text,
    discord.ChannelType.category,
    discord.ChannelType.forum,
    discord.ChannelType.voice,
    discord.ChannelType.stage_voice,
}


def option(value, label, selected=False):
    return f'<option value="{value}"{" selected" if selected else ""}>{escape(label)}</option>'


def form(action, title, fields, button, *, upload=False):
    enctype = ' enctype="multipart/form-data"' if upload else ""
    return (
        f'<article class="setting"><h2>{title}</h2><form method="post"{enctype}>'
        f'<input type="hidden" name="action" value="{action}">{fields}'
        f'<button class="button primary" type="submit">{button}</button></form></article>'
    )


def channel_select(guild, label, selected, *, disable=True):
    options = option("", "Disabled" if disable else "Choose a text channel", selected is None)
    options += "".join(
        option(channel.id, "#" + channel.name, channel.id == selected)
        for channel in guild.text_channels
    )
    return (
        f'<label>{label}<select name="channel"{" required" if not disable else ""}>'
        f"{options}</select></label>"
    )


def field(name, label, value, attributes=""):
    return f'<label>{label}<input name="{name}" value="{escape(str(value))}" {attributes}></label>'


def snowflake(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value):
        raise ValueError("Choose a valid Discord channel or server.")
    number = int(value)
    if number >= 2**64:
        raise ValueError("Choose a valid Discord channel or server.")
    return number


class DashboardCommandCenter:
    def __init__(self, dashboard, bot):
        self.dashboard = dashboard
        self.bot = bot

    def register(self, router):
        router.add_get(MANAGE, self.select)
        path = MANAGE + r"{guild:[0-9]{1,20}}/"
        router.add_get(path + "welcome/preview", self.preview)
        router.add_get(path + "{section}", self.page)
        router.add_post(path + "{section}", self.save)

    def selector(self, user_id, selected=None):
        eligible = []
        for guild in self.bot.guilds:
            if guild.unavailable:
                continue
            member = guild.get_member(user_id)
            if guild.owner_id == user_id or (
                member is not None and not member.bot and member.guild_permissions.administrator
            ):
                eligible.append(guild)
        eligible.sort(key=lambda guild: guild.name.casefold())
        options = option("", "Command guide only", selected is None)
        options += "".join(option(guild.id, guild.name, guild.id == selected) for guild in eligible)
        notice = (
            "" if eligible else "<p>No servers with KY BOT and Administrator access were found.</p>"
        )
        return (
            f'<div class="server-picker"><form method="get" action="{MANAGE}">'
            '<label for="dashboard-server">Select a server</label>'
            f'<select id="dashboard-server" name="server">{options}</select>'
            '<button class="button" type="submit">Open</button></form>'
            f"{notice}</div>"
        )

    def signed_in_user(self, request):
        user_id = self.dashboard.session_user(request)
        if user_id is None:
            raise web.HTTPSeeOther(ROOT)
        return user_id

    async def server_member(self, guild_id, user_id):
        if not self.bot.is_ready():
            raise web.HTTPServiceUnavailable(
                text="KY BOT is connecting to Discord. Try again soon."
            )
        guild = self.bot.get_guild(guild_id)
        if guild is None or guild.unavailable:
            raise web.HTTPNotFound(text="This server is unavailable to KY BOT.")
        try:
            member = await guild.fetch_member(user_id)
        except (discord.NotFound, discord.Forbidden):
            raise web.HTTPForbidden(text="Choose a server you belong to.") from None
        except discord.HTTPException:
            raise web.HTTPServiceUnavailable(text="Discord could not verify your access.") from None
        if member.bot:
            raise web.HTTPForbidden()
        return guild, member

    async def administrator(self, request):
        user = self.signed_in_user(request)
        try:
            guild_id = snowflake(request.match_info["guild"])
        except ValueError:
            raise web.HTTPNotFound() from None
        guild, member = await self.server_member(guild_id, user)
        if not member.guild_permissions.administrator:
            raise web.HTTPForbidden(text="Server administrator permission is required.")
        return guild, member

    async def select(self, request):
        user_id = self.signed_in_user(request)
        selected = request.query.get("server", "")
        if not selected:
            raise web.HTTPSeeOther(ROOT)
        try:
            guild_id = snowflake(selected)
        except ValueError:
            raise web.HTTPBadRequest(text="Choose a valid server.") from None
        guild, member = await self.server_member(guild_id, user_id)
        if not member.guild_permissions.administrator:
            raise web.HTTPForbidden(text="Server administrator permission is required.")
        raise web.HTTPSeeOther(f"{MANAGE}{guild.id}/overview")

    def layout(self, guild, user_id, title, content, *, notice="", error=False):
        links = "".join(
            f'<a href="{MANAGE}{guild.id}/{key}">{label}</a>' for key, label in SECTIONS.items()
        )
        status_code = 400 if error else 200
        status = (
            f'<p role="{"alert" if error else "status"}">{escape(notice)}</p>' if notice else ""
        )
        return web.Response(
            content_type="text/html",
            status=status_code,
            text=f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · KY BOT</title><link rel="stylesheet" href="{ROOT}dashboard.css">
<link rel="icon" href="{ROOT}art/ky-bot-icon.png" type="image/png"></head>
<body class="dashboard">
<a class="skip-link" href="#configuration">Skip to configuration</a>
<aside class="sidebar">
<a class="brand" href="{ROOT}"><img class="brand-icon" src="{ROOT}art/ky-bot-icon.png" alt="">
<img class="brand-wordmark" src="{ROOT}art/ky-bot-wordmark.png" alt="KY BOT">
<span>Dashboard</span></a>
<nav aria-label="Dashboard"><a href="{ROOT}">Command Guide</a>
<div class="nav-group"><p class="nav-heading">
<img src="{ROOT}art/command-center.png" alt="Command Center"></p>{links}</div></nav>
<form class="sign-out" method="post" action="{ROOT}auth/logout">
<button class="button" type="submit">Sign out</button></form></aside>
<main id="configuration">{self.selector(user_id, guild.id)}
<header class="settings-heading"><h1>{title}</h1><p>{escape(guild.name)}</p></header>
{status}{content}</main></body></html>""",
        )

    async def settings_page(self, request, guild, member, *, notice="", error=False):
        section = request.match_info["section"]
        saved = await self.bot.server_settings.repository.get(guild.id)
        if section == "overview":
            channel = saved.command_center_channel_id
            message = saved.command_center_message_id
            link = (
                f'<p><a href="https://discord.com/channels/{guild.id}/{channel}/{message}">'
                "Open the posted Command Center in Discord</a></p>"
                if channel and message
                else ""
            )
            fields = channel_select(guild, "Command Center channel", channel, disable=False)
            content = link + form("publish", "Publish Command Center", fields, "Publish to Discord")
        elif section == "welcome":
            content = self.welcome_forms(guild, saved)
        else:
            content = self.log_forms(guild, saved)
        return self.layout(guild, member.id, SECTIONS[section], content, notice=notice, error=error)

    async def page(self, request):
        if request.match_info["section"] not in SECTIONS:
            raise web.HTTPNotFound()
        guild, member = await self.administrator(request)
        return await self.settings_page(
            request, guild, member, notice="Settings saved." if request.query.get("saved") else ""
        )

    def welcome_forms(self, guild, saved):
        appearance = (
            field("title", "Title", saved.welcome_title, 'required maxlength="48"')
            + field("accent", "Accent color", "#" + saved.welcome_accent, 'required maxlength="7"')
            + field(
                "dim",
                "Background darkening",
                saved.welcome_dim,
                'type="number" required min="0" max="80"',
            )
        )
        return (
            '<div class="settings-grid">'
            + form(
                "channel",
                "Welcome Channel",
                channel_select(guild, "Send welcomes to", saved.welcome_channel_id),
                "Save channel",
            )
            + form(
                "message",
                "Welcome Message",
                "<label>Message ({member} and {server} supported)"
                f'<textarea name="message" required maxlength="1500" rows="4">'
                f"{escape(saved.welcome_message)}</textarea></label>",
                "Save message",
            )
            + form("appearance", "Welcome Image Appearance", appearance, "Save appearance")
            + form(
                "background",
                "Welcome Background",
                "<label>Background image (up to 8 MB)"
                '<input type="file" name="background" accept="image/png,image/jpeg,image/webp"'
                " required></label>",
                "Upload background",
                upload=True,
            )
            + form("reset", "Standard Artwork", "", "Restore silver floral background")
            + f'<article class="setting"><h2>Preview</h2><a class="button" '
            f'href="{MANAGE}{guild.id}/welcome/preview">Preview welcome card</a></article></div>'
        )

    def log_forms(self, guild, saved):
        options = "".join(
            option(channel.id, channel.name, channel.id in saved.log_excluded_channel_ids)
            for channel in guild.channels
            if channel.type in EXCLUDABLE
        )
        return (
            '<div class="settings-grid">'
            + form(
                "activity",
                "Server Events",
                channel_select(guild, "Send server events to", saved.log_channel_id),
                "Save channel",
            )
            + form(
                "members",
                "Members &amp; Invites",
                channel_select(
                    guild, "Send member and invite logs to", saved.member_log_channel_id
                ),
                "Save channel",
            )
            + form(
                "exclusions",
                "Server Event Exclusions",
                "<label>Excluded channels or categories"
                f'<select name="excluded" multiple size="6">{options}</select></label>',
                "Save exclusions",
            )
            + "</div>"
        )

    async def preview(self, request):
        _, member = await self.administrator(request)
        artwork = await self.bot.server_settings.render_welcome_card(member)
        return web.Response(body=artwork, content_type="image/png")

    async def save(self, request):
        if request.headers.get("Origin") != self.dashboard.settings.origin:
            raise web.HTTPForbidden()
        section = request.match_info["section"]
        if section not in SECTIONS:
            raise web.HTTPNotFound()
        guild, member = await self.administrator(request)
        fields = await request.post()
        try:
            await self.save_setting(section, guild, fields)
        except ValueError as error:
            return await self.settings_page(request, guild, member, notice=str(error), error=True)
        except discord.HTTPException:
            return await self.settings_page(
                request, guild, member, notice="Discord could not complete the change.", error=True
            )
        raise web.HTTPSeeOther(f"{MANAGE}{guild.id}/{section}?saved=1")

    async def save_setting(self, section, guild, fields):
        service = self.bot.server_settings
        repo = service.repository
        action = fields.get("action")
        if not isinstance(action, str):
            raise ValueError("Choose a settings action.")
        if (section, action) == ("overview", "publish"):
            await service.command_center_panels.publish(guild, snowflake(fields.get("channel")))
        elif (section, action) == ("welcome", "message"):
            await service.set_welcome_message(guild.id, str(fields.get("message", "")))
        elif (section, action) == ("welcome", "appearance"):
            await service.set_welcome_appearance(
                guild.id,
                str(fields.get("title", "")),
                str(fields.get("accent", "")),
                str(fields.get("dim", "")),
            )
        elif (section, action) == ("welcome", "background"):
            upload = fields.get("background")
            if not isinstance(upload, web.FileField):
                raise ValueError("Choose a background image.")
            raw = upload.file.read(MAX_UPLOAD + 1)
            if len(raw) > MAX_UPLOAD:
                raise ValueError("Use an image under 8 MB.")
            await service.set_welcome_background(guild.id, raw)
        elif (section, action) == ("welcome", "reset"):
            await repo.set_welcome_background(guild.id, None)
        elif (section, action) == ("logs", "exclusions"):
            chosen = set(map(snowflake, fields.getall("excluded", [])))
            available = {channel.id for channel in guild.channels if channel.type in EXCLUDABLE}
            if len(chosen) > 25 or not chosen <= available:
                raise ValueError("Choose up to 25 channels or categories from this server.")
            await repo.set_log_exclusions(guild.id, sorted(chosen))
        else:
            handlers = {
                ("welcome", "channel"): (
                    service.set_welcome_channel,
                    lambda guild_id: repo.set_welcome_channel(guild_id, None),
                ),
                ("logs", "activity"): (service.set_log_channel, repo.clear_log_channel),
                ("logs", "members"): (
                    service.set_member_log_channel,
                    repo.clear_member_log_channel,
                ),
            }
            if (section, action) not in handlers or "channel" not in fields:
                raise ValueError("Choose a settings action.")
            set_channel, clear_channel = handlers[section, action]
            if fields["channel"] == "":
                await clear_channel(guild.id)
            else:
                await set_channel(guild, snowflake(fields["channel"]))
