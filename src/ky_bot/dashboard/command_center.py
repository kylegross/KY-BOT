"""Guild-scoped dashboard controls backed by the Command Center's services."""

import re
from html import escape
from urllib.parse import urlencode

import discord
from aiohttp import web

from ky_bot.admin_functions.autoreact import service as reactions
from ky_bot.admin_functions.autoreact.store import CONTENT, FILTERS, defaults
from ky_bot.design.footers import MAX_UPLOAD
from ky_bot.services.log_exclusions import CHANNEL_TYPES, LOG_TYPES, configured_destinations

from . import ROOT, command_guide, sidebar

MANAGE = ROOT + "manage/"
SECTIONS = {
    "overview": "Command Center Setup",
    "welcome": "Welcome Experience",
    "autoreact": "AutoReact",
    "logs": "Logs",
}
LOG_GROUPS = {
    "Server Activity": ("server", "members"),
    "Feature Logs": (
        "flash",
        "confessions",
        "advice",
        "askdm",
        "checklists",
        "tickets",
        "transcripts",
    ),
    "Automation": ("automation",),
}


def option(value, label, selected=False):
    return f'<option value="{value}"{" selected" if selected else ""}>{escape(label)}</option>'


def server_icon(guild):
    if guild.icon:
        url = guild.icon.with_size(64).with_format("webp").url
        return f'<img class="server-icon" src="{escape(url)}" alt="" width="28" height="28">'
    initials = "".join(word[0] for word in re.findall(r"[^\W_]+", guild.name)[:2]).upper() or "?"
    return f'<span class="server-icon server-initials" aria-hidden="true">{escape(initials)}</span>'


def form(action, title, fields, button, *, upload=False, secondary=""):
    enctype = ' enctype="multipart/form-data"' if upload else ""
    submit = f'<button class="button primary" type="submit">{button}</button>'
    controls = f'<div class="setting-actions">{submit}{secondary}</div>' if secondary else submit
    return (
        f'<article class="setting"><h2>{title}</h2><form method="post"{enctype}>'
        f'<input type="hidden" name="action" value="{action}">{fields}'
        f"{controls}</form></article>"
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
        router.add_get(path + "guide", self.guide)
        router.add_get(path + "{section}", self.page)
        router.add_post(path + "{section}", self.save)

    def selector(self, user_id, selected=None, *, guide=False):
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
        label = '<p id="dashboard-server">Select a server</p>'
        if not eligible:
            return (
                f'<div class="server-picker">{label}'
                "<p>No servers with KY BOT and Administrator access were found.</p></div>"
            )
        guide_icon = (
            '<span class="server-icon server-initials" aria-hidden="true">✦</span>' if guide else ""
        )
        guild = next((guild for guild in eligible if guild.id == selected), None)
        current = (
            server_icon(guild) + f"<span>{escape(guild.name)}</span>"
            if guild is not None
            else f"{guide_icon}<span>Command guide only</span>"
        )
        guide_current = ' aria-current="true"' if guild is None else ""
        destination = "&amp;page=guide" if guide else ""
        options = "".join(
            f'<li><a href="{MANAGE}?server={item.id}{destination}"'
            f"{' aria-current=true' if item.id == selected else ''}>"
            f"{server_icon(item)}<span>{escape(item.name)}</span></a></li>"
            for item in eligible
        )
        picker_class = "server-picker server-picker-selected" if guild else "server-picker"
        if guild or guide:
            action = "Change server" if guild else "Select a server"
            label = f'<p class="server-picker-label" id="dashboard-server">{action}</p>'
        return (
            f'<div class="{picker_class}">{label}<details class="server-select">'
            f'<summary>{current}</summary><ul aria-labelledby="dashboard-server">'
            f'<li><a href="{ROOT}"{guide_current}>{guide_icon}'
            "<span>Command guide only</span></a></li>"
            f"{options}</ul></details></div>"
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
        section = "guide" if request.query.get("page") == "guide" else "overview"
        raise web.HTTPSeeOther(f"{MANAGE}{guild.id}/{section}")

    def server_sidebar(self, guild_id, section=None):
        base = f"{MANAGE}{guild_id}/"
        links = "".join(
            f'<a href="{base}{key}">{label}</a>'
            for key, label in SECTIONS.items()
            if key not in ("autoreact", "logs")
        )
        general = (
            f"<details{' open' if section == 'autoreact' else ''}>"
            "<summary>General Settings</summary>"
            f'<a href="{base}autoreact">AutoReact</a></details>'
        )
        navigation = (
            '<div class="nav-group"><p class="nav-heading">'
            f'<img src="{ROOT}art/command-center.png" alt="Command Center"></p>'
            f"{links}{general}</div>"
        )
        logs = (
            '<div class="nav-group"><p class="nav-heading">'
            f'<img src="{ROOT}art/settings-logs.png" alt="Logs"></p>'
            f'<a href="{base}logs">All Logs</a>'
            + "".join(
                f'<a href="{base}logs#{key}">{escape(label)}</a>'
                for key, label in LOG_TYPES.items()
            )
            + "</div>"
        )
        return sidebar(base + "guide", navigation + logs)

    async def guide(self, request):
        guild, member = await self.administrator(request)
        return command_guide(
            self.server_sidebar(guild.id), self.selector(member.id, guild.id, guide=True)
        )

    def layout(self, guild, user_id, section, content, *, notice="", error=False):
        title = SECTIONS[section]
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
{self.server_sidebar(guild.id, section)}
<main id="configuration">
<header class="settings-heading">{self.selector(user_id, guild.id)}
<h1><img src="{ROOT}art/settings-{section}.png" alt="{title}"></h1></header>
{status}{content}</main><script src="{ROOT}command-guide.js" defer></script></body></html>""",
        )

    async def settings_page(self, request, guild, member, *, notice="", error=False):
        section = request.match_info["section"]
        if section == "autoreact":
            content = self.reaction_forms(guild, request.query.getall("channel", []))
            return self.layout(guild, member.id, section, content, notice=notice, error=error)
        saved = await self.bot.server_settings.repository.get(guild.id)
        if section == "overview":
            channel = saved.command_center_channel_id
            message = saved.command_center_message_id
            link = (
                f'<a class="button dark-silver" '
                f'href="https://discord.com/channels/{guild.id}/{channel}/{message}">'
                "View in Server</a>"
                if channel and message
                else ""
            )
            fields = channel_select(guild, "Command Center channel", channel, disable=False)
            content = form(
                "publish", "Publish Command Center", fields, "Publish to Discord", secondary=link
            )
        elif section == "welcome":
            content = self.welcome_forms(guild, saved)
        else:
            content = await self.log_forms(guild, saved, request.query.get("log"))
        return self.layout(guild, member.id, section, content, notice=notice, error=error)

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

    async def log_forms(self, guild, saved, opened=None):
        repo = self.bot.server_settings.repository
        configured = await configured_destinations(self.bot, guild.id, saved)
        destinations = {
            "server": ("activity", saved.log_channel_id),
            "members": ("members", saved.member_log_channel_id),
        }
        sections = []
        for title, kinds in LOG_GROUPS.items():
            cards = []
            for kind in kinds:
                selected = await repo.get_log_exclusions(guild.id, kind)
                options = "".join(
                    option(channel.id, channel.name, channel.id in selected)
                    for channel in guild.channels
                    if channel.type in CHANNEL_TYPES
                )
                controls = ""
                if kind in destinations:
                    action, channel = destinations[kind]
                    controls = form(
                        action,
                        "Log Destination",
                        channel_select(guild, "Send logs to", channel),
                        "Save channel",
                    )
                else:
                    if saved.command_center_channel_id and saved.command_center_message_id:
                        jump = (
                            f"https://discord.com/channels/{guild.id}/"
                            f"{saved.command_center_channel_id}/{saved.command_center_message_id}"
                        )
                        controls = (
                            f'<p>Manage destinations and delivery in the <a href="{jump}">'
                            "Discord Command Center</a> under Logs.</p>"
                        )
                    else:
                        controls = (
                            "<p>Manage destinations and delivery in the Discord Logs menu.</p>"
                        )
                    names = [
                        "#" + channel.name
                        for channel in guild.text_channels
                        if channel.id in configured[kind]
                    ]
                    if names:
                        controls += f"<p>Destinations: {escape(', '.join(sorted(names)))}</p>"
                if kind == "members":
                    controls += (
                        "<p>Channel exclusions apply to joins with an identifiable invite.</p>"
                    )
                controls += form(
                    "exclusions",
                    "Channel Exclusions",
                    f'<input type="hidden" name="kind" value="{kind}">'
                    "<label>Excluded source channels or categories"
                    f'<select name="excluded" multiple size="5">{options}</select></label>',
                    "Save exclusions",
                )
                state_class = "" if configured[kind] else " log-unconfigured"
                status = "" if configured[kind] else "<small>Not set up in this server yet</small>"
                cards.append(
                    f'<details class="guide-card log-card{state_class}" id="{kind}"'
                    f"{' open' if kind == opened else ''}><summary>"
                    f"<span>{escape(LOG_TYPES[kind])}{status}</span></summary>"
                    f'<div class="log-controls">{controls}</div></details>'
                )
            sections.append(
                f'<section class="logs-group"><h2>{title}</h2>{"".join(cards)}</section>'
            )
        return "".join(sections)

    async def preview(self, request):
        _, member = await self.administrator(request)
        artwork = await self.bot.server_settings.render_welcome_card(member)
        return web.Response(body=artwork, content_type="image/png")

    def reaction_store(self):
        cog = self.bot.get_cog("AutoReact")
        if cog is None:
            raise web.HTTPServiceUnavailable(text="AutoReact is unavailable.")
        return cog.store

    def reaction_forms(self, guild, selected):
        store = self.reaction_store()
        rules = {rule["channel"]: rule for rule in store.list(guild.id)}
        channels = {channel.id: channel for channel in guild.text_channels}
        try:
            channel_ids = list(dict.fromkeys(map(snowflake, selected)))
        except ValueError:
            channel_ids = []
        channel_ids = [cid for cid in channel_ids if cid in channels][:25]
        picker = (
            '<form class="channel-picker" method="get">'
            '<label>Destination channels<select name="channel" multiple size="5" required>'
            + "".join(
                option(cid, "#" + channel.name, cid in channel_ids)
                for cid, channel in channels.items()
            )
            + "</select></label>"
            + '<button class="button" type="submit">Open channels</button></form>'
        )
        rules_list = "".join(
            f'<li><a href="?channel={cid}">#{escape(channels[cid].name)}</a> '
            f"{'Enabled' if rule['enabled'] else 'Paused'}</li>"
            for cid, rule in rules.items()
            if cid in channels
        )
        listing = (
            '<article class="setting reaction-list"><h2>Saved Rules</h2>'
            + (f"<ul>{rules_list}</ul>" if rules_list else "<p>No reaction rules are saved.</p>")
            + "</article>"
        )
        if not channel_ids:
            return picker + listing
        saved_rules = [rules[cid] for cid in channel_ids if cid in rules]
        settings = saved_rules[0]["settings"] if saved_rules else defaults()
        identity = ""
        for cid in channel_ids:
            revision = escape(rules[cid]["revision"]) if cid in rules else ""
            identity += (
                f'<input type="hidden" name="channel" value="{cid}">'
                f'<input type="hidden" name="revision" value="{revision}">'
            )
        fields = identity + field(
            "emojis",
            "Emojis",
            " ".join(settings["emojis"]),
            'required maxlength="2000" placeholder="Paste emojis or :server_emoji:"',
        )
        fields += (
            "<fieldset><legend>Trigger content</legend>"
            "<p>Clear All posts to use specific triggers.</p>"
            + "".join(
                f'<label class="check"><input type="checkbox" name="content" value="{value}"'
                f"{' checked' if value in settings['content'] else ''}>{label}</label>"
                for value, label in CONTENT.items()
            )
            + "</fieldset><fieldset><legend>Filters</legend>"
            + "".join(
                f'<label class="check"><input type="checkbox" name="{key}" value="1"'
                f"{' checked' if settings[key] else ''}>{label}</label>"
                for key, label in FILTERS.items()
            )
            + "</fieldset>"
        )
        if any(rule["settings"] != settings for rule in saved_rules):
            controls = (
                '<article class="setting"><h2>Configure Reactions</h2>'
                "<p>These channels have different settings. Open one channel to edit its rule.</p>"
                "</article>"
            )
        else:
            controls = form("save", "Configure Reactions", fields, "Save rules")
        if saved_rules:
            if any(rule["enabled"] for rule in saved_rules):
                controls += form("off", "Pause Reactions", identity, "Pause rules")
            if any(not rule["enabled"] for rule in saved_rules):
                controls += form("on", "Resume Reactions", identity, "Resume rules")
            controls += form(
                "remove",
                "Remove Rule",
                identity + '<label class="check"><input type="checkbox" name="confirm" value="1" '
                "required>Remove the selected rules. Existing reactions stay on messages.</label>",
                "Remove rules",
            )
        return picker + listing + '<div class="settings-grid">' + controls + "</div>"

    def save_reaction_rule(self, guild, fields, action):
        channel_ids = list(map(snowflake, fields.getall("channel", [])))
        if not 1 <= len(channel_ids) <= 25 or len(set(channel_ids)) != len(channel_ids):
            raise ValueError("Choose up to 25 distinct text channels in this server.")
        channels = [guild.get_channel(cid) for cid in channel_ids]
        if any(not isinstance(channel, discord.TextChannel) for channel in channels):
            raise ValueError("Choose text channels in this server.")
        revisions = fields.getall("revision", [])
        if len(revisions) != len(channels) or any(
            not isinstance(revision, str) or len(revision) > 64 for revision in revisions
        ):
            raise ValueError("Reload the rule and try again.")
        expected = {
            cid: revision or None for cid, revision in zip(channel_ids, revisions, strict=True)
        }
        store = self.reaction_store()
        if action == "save":
            existing = [
                rule["settings"] for rule in store.list(guild.id) if rule["channel"] in expected
            ]
            if existing and any(settings != existing[0] for settings in existing):
                raise ValueError(
                    "These channels have different settings. Open one rule to edit it."
                )
            for channel in channels:
                reactions.permissions(channel)
            text = fields.get("emojis")
            if not isinstance(text, str) or len(text) > 2000:
                raise ValueError("Enter up to 2,000 characters of emojis.")
            content = fields.getall("content", [])
            if any(not isinstance(value, str) for value in content):
                raise ValueError("Choose content types from the form.")
            settings = {
                "emojis": reactions.parse_emojis(text, guild),
                "content": content,
                **{key: fields.get(key) == "1" for key in FILTERS},
            }
            store.save(guild.id, channel_ids, settings, expected)
        elif action in ("on", "off", "remove") and any(revisions):
            selected = {cid: revision for cid, revision in expected.items() if revision}
            if action == "on":
                for channel in channels:
                    if channel.id in selected:
                        reactions.permissions(channel)
            if action == "remove" and fields.get("confirm") != "1":
                raise ValueError("Confirm that you want to remove this rule.")
            store.action(guild.id, selected, action)
        else:
            raise ValueError("Choose an AutoReact rule action.")
        return channel_ids

    async def save(self, request):
        if request.headers.get("Origin") != self.dashboard.settings.origin:
            raise web.HTTPForbidden()
        section = request.match_info["section"]
        if section not in SECTIONS:
            raise web.HTTPNotFound()
        guild, member = await self.administrator(request)
        fields = await request.post()
        try:
            channels = await self.save_setting(section, guild, fields)
        except ValueError as error:
            return await self.settings_page(request, guild, member, notice=str(error), error=True)
        except discord.HTTPException:
            return await self.settings_page(
                request, guild, member, notice="Discord could not complete the change.", error=True
            )
        destination = f"{MANAGE}{guild.id}/{section}?saved=1"
        if section == "logs":
            kind = (
                fields.get("kind")
                if fields.get("action") == "exclusions"
                else ("members" if fields.get("action") == "members" else "server")
            )
            destination += "&" + urlencode({"log": kind})
        if section == "autoreact":
            destination += "&" + urlencode([("channel", cid) for cid in channels])
        raise web.HTTPSeeOther(destination)

    async def save_setting(self, section, guild, fields):
        service = self.bot.server_settings
        repo = service.repository
        action = fields.get("action")
        if not isinstance(action, str):
            raise ValueError("Choose a settings action.")
        if section == "autoreact":
            return self.save_reaction_rule(guild, fields, action)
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
            kind = fields.get("kind")
            if not isinstance(kind, str) or kind not in LOG_TYPES:
                raise ValueError("Choose a log type.")
            chosen = set(map(snowflake, fields.getall("excluded", [])))
            available = {channel.id for channel in guild.channels if channel.type in CHANNEL_TYPES}
            if len(chosen) > 25 or not chosen <= available:
                raise ValueError("Choose up to 25 channels or categories from this server.")
            await repo.set_log_exclusions(guild.id, sorted(chosen), kind)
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
