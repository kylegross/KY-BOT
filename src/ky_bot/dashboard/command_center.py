"""Guild-scoped dashboard controls backed by the Command Center's services."""

import re
from html import escape
from urllib.parse import urlencode

import discord
from aiohttp import web

from ky_bot.admin_functions.autoreact import service as reactions
from ky_bot.admin_functions.autoreact.command import CATALOG
from ky_bot.admin_functions.autoreact.store import CONTENT, FILTERS, defaults
from ky_bot.design.footers import MAX_UPLOAD
from ky_bot.services.log_exclusions import CHANNEL_TYPES, LOG_TYPES

from . import ROOT, command_guide, menu_headings, sidebar, submenu_introduction
from .channel_picker import channel_picker
from .roles import MENUS as ROLE_MENUS
from .roles import DashboardRoles
from .welcome import DashboardWelcome

MANAGE = ROOT + "manage/"
SECTIONS = {
    "overview": "Command Center Setup",
    "welcome": "Welcome Experience",
    "welcome-setup": "Welcome Setup",
    "welcome-active": "Active Verifications",
    "autoreact": "AutoReact",
    "autodelete": "AutoDelete",
    "autothread": "AutoThread",
    "logs": "Logs",
    "custom-embeds": "Custom Embeds",
    "menu-appearance": "Menu Appearance",
    "leveling": "Leveling",
    "tickets": "Ticketing Panels",
    "checklists": "Checklist Setup",
    "community-confessions": "Confessions",
    "community-advice": "Ask for Advice",
    "community-askdm": "Ask to DM/FR",
    "community-media-removal": "Media Removal",
}
CONTEST_SECTION = "invite-contest"
LOG_SECTIONS = {f"log-{kind}": title for kind, title in LOG_TYPES.items()}
LOG_SECTIONS["log-automation"] = "AutoDelete Channel Logs"
SECTIONS.update(LOG_SECTIONS)
SECTIONS[CONTEST_SECTION] = "Server Invite Contest"
FEATURE_LOG_GROUPS = {
    "Community Features": ("confessions", "advice", "askdm"),
    "General Settings": ("automation", "flash"),
    "Checklists": ("checklists",),
    "Tickets": ("tickets", "transcripts"),
}


def option(value, label, selected=False):
    return (
        f'<option value="{escape(str(value))}"{" selected" if selected else ""}>'
        f"{escape(label)}</option>"
    )


def server_icon(guild):
    if guild.icon:
        url = guild.icon.with_size(64).with_format("webp").url
        return f'<img class="server-icon" src="{escape(url)}" alt="" width="28" height="28">'
    initials = "".join(word[0] for word in re.findall(r"[^\W_]+", guild.name)[:2]).upper() or "?"
    return f'<span class="server-icon server-initials" aria-hidden="true">{escape(initials)}</span>'


def form(action, title, fields, button, *, upload=False, secondary=""):
    enctype = ' enctype="multipart/form-data"' if upload else ""
    submit = f'<button class="button primary" type="submit">{button}</button>' if button else ""
    controls = f'<div class="setting-actions">{submit}{secondary}</div>' if secondary else submit
    return (
        f'<article class="setting"><h2>{title}</h2><form method="post"{enctype}>'
        f'<input type="hidden" name="action" value="{action}">{fields}'
        f"{controls}</form></article>"
    )


def channel_select(guild, label, selected, *, disable=True):
    return channel_picker(
        guild,
        label,
        [selected] if selected else (),
        required=not disable,
        placeholder="Disabled" if disable else "Choose a text channel",
    )


def field(name, label, value, attributes=""):
    return f'<label>{label}<input name="{name}" value="{escape(str(value))}" {attributes}></label>'


def color_field(name, label, value, *, palette=False, optional=False):
    palette_attribute = " data-use-palette" if palette else ""
    return (
        f'<fieldset class="color-field" data-color-field{palette_attribute}>'
        f"<legend>{escape(label)}</legend>"
        '<div class="color-picker">'
        '<div class="color-wheel" data-color-wheel data-color-visual aria-hidden="true" hidden>'
        '<span class="color-thumb"></span>'
        '<span class="color-popover" data-color-popover hidden></span></div>'
        '<div class="color-controls">'
        '<div class="color-visual" data-color-visual hidden>'
        '<div class="color-preview" aria-hidden="true"></div>'
        '<label>Hue<input data-hue type="range" min="0" max="359"></label>'
        '<label>Saturation<input data-saturation type="range" min="0" max="100"></label>'
        '<label>Brightness<input data-brightness type="range" min="0" max="100"></label>'
        "</div>"
        f'<label>HEX<input name="{name}" value="{escape(value)}" type="text"'
        f"{' placeholder=Automatic' if optional else ' required'} "
        'pattern="#?[0-9A-Fa-f]{6}" maxlength="7" spellcheck="false" data-hex></label>'
        "</div></div></fieldset>"
    )


def reaction_emoji_controls(guild):
    records = [
        *(
            {
                "emoji": str(emoji),
                "name": emoji.name,
                "group": "Server",
                "disabled": not emoji.is_usable(),
            }
            for emoji in getattr(guild, "emojis", ())
        ),
        *CATALOG,
    ]
    groups = "".join(option(group, group) for group in sorted({r["group"] for r in records}))
    choices = "".join(
        f'<option value="{escape(r["emoji"])}" data-group="{escape(r["group"])}"'
        f"{' disabled' if r.get('disabled') else ''}>"
        f"{escape(r['name'])}</option>"
        for r in records
    )
    return (
        '<details class="reaction-emojis" data-reaction-emojis hidden>'
        '<summary class="button">Browse and reorder emojis</summary>'
        '<div class="emoji-browser-layout"><div class="emoji-sources">'
        '<button class="button" type="button" data-emoji-source="" aria-pressed="true">All</button>'
        f'<button class="button" type="button" data-emoji-source="Server" '
        f'aria-label="{escape(getattr(guild, "name", "Server"))} emojis" aria-pressed="false">'
        f"{server_icon(guild) if hasattr(guild, 'icon') else 'Server'}</button>"
        '</div><div class="emoji-browser-contents">'
        '<label>Emoji category<select data-emoji-group><option value="">All</option>'
        f"{groups}</select></label>"
        '<label>Search emojis<input type="search" data-emoji-search></label>'
        '<div>Available emojis<div class="emoji-choice-layout">'
        '<details class="emoji-choice" data-emoji-choice>'
        '<summary class="button" aria-label="Available emojis"></summary>'
        '<div class="emoji-options"></div></details>'
        '<div class="emoji-hover-preview" data-emoji-hover-preview aria-hidden="true" hidden>'
        "</div></div></div>"
        f"<template>{choices}</template>"
        '<button class="button" type="button" data-emoji-add>Add emoji</button>'
        '<div>Reaction order<div class="emoji-order" data-emoji-order role="group" '
        'aria-label="Reaction order"></div></div>'
        '<div class="setting-actions">'
        '<button class="button" type="button" data-emoji-move="-1">Move up</button>'
        '<button class="button" type="button" data-emoji-move="1">Move down</button>'
        '<button class="button" type="button" data-emoji-move="0">Remove emoji</button></div>'
        '<p data-emoji-status role="status"></p></div></div></details>'
    )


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
        import asyncio

        from .styling import lettering

        async def styling_script(request):
            from . import STATIC

            return web.FileResponse(STATIC / "styling.js")

        async def heading_image(request):
            self.signed_in_user(request)
            text = request.query.get("text", "").strip()
            if not text or len(text) > 80 or any(ord(char) < 32 for char in text):
                raise web.HTTPBadRequest()
            try:
                raw = await asyncio.to_thread(lettering, text)
            except ValueError:
                raise web.HTTPBadRequest() from None
            return web.Response(body=raw, content_type="image/png")

        router.add_get(ROOT + "styling.js", styling_script)
        router.add_get(ROOT + "lettering", heading_image)
        from .custom_embeds import DashboardEmbeds

        self.embeds = DashboardEmbeds(self)
        self.embeds.register(router)
        from .tickets import DashboardTickets

        self.tickets = DashboardTickets(self)
        self.tickets.register(router)
        from .community import DashboardCommunity

        self.community = DashboardCommunity(self)
        self.community.register(router)
        from .checklists import DashboardChecklists

        self.checklists = DashboardChecklists(self)
        self.checklists.register(router)
        from .automation import DashboardAutomation

        self.automation = DashboardAutomation(self)
        self.automation.register(router)
        from .menu_appearance import DashboardAppearance

        self.appearance = DashboardAppearance(self)
        self.appearance.register(router)
        from .leveling import DashboardLeveling

        self.leveling = DashboardLeveling(self)
        self.leveling.register(router)
        self.roles = DashboardRoles(self)
        self.roles.register(router)
        self.welcome = DashboardWelcome(self)
        self.welcome.register(router)
        router.add_get(MANAGE, self.select)
        path = MANAGE + r"{guild:[0-9]{1,20}}/"
        router.add_get(path + "welcome/preview", self.preview)
        router.add_get(path + "invite-contest/preview/{region}", self.contest_preview)
        router.add_post(path + "invite-contest/preview/styles", self.contest_draft_preview)
        router.add_get(path + "guide", self.guide)
        router.add_get(path + "help", self.help)
        router.add_get(path + "{section}", self.page)
        router.add_post(path + "{section}", self.save)

    def has_admin_servers(self, user_id):
        return any(
            not guild.unavailable
            and (
                guild.owner_id == user_id
                or (
                    (member := guild.get_member(user_id)) is not None
                    and not member.bot
                    and member.guild_permissions.administrator
                )
            )
            for guild in self.bot.guilds
        )

    def selector(self, user_id, selected=None, *, guide=False, help_guide=""):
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
        label = '<p class="server-picker-label" id="dashboard-server">Select a server:</p>'
        if not eligible:
            return (
                f'<div class="server-picker">{label}'
                "<p>No servers with KY BOT and Administrator access were found.</p></div>"
            )
        guide_icon = (
            f'<img class="server-icon guide-emblem" src="{ROOT}art/ky-footer-emblem.png" '
            'alt="" width="28" height="28">'
        )
        guild = next((guild for guild in eligible if guild.id == selected), None)
        current = (
            server_icon(guild) + f"<span>{escape(guild.name)}</span>"
            if guild is not None
            else f"{guide_icon}<span>Command guide only</span>"
        )
        guide_current = ' aria-current="true"' if guild is None else ""
        destination = "&amp;page=guide" if guide else ""
        general_url = ROOT
        if help_guide:
            destination = f"&amp;page=help&amp;guide={help_guide}"
            general_url += f"help?guide={help_guide}"
        options = "".join(
            f'<li><a href="{MANAGE}?server={item.id}{destination}"'
            f"{' aria-current=true' if item.id == selected else ''}>"
            f"{server_icon(item)}<span>{escape(item.name)}</span></a></li>"
            for item in eligible
        )
        picker_class = "server-picker server-picker-selected" if guild else "server-picker"
        return (
            f'<div class="{picker_class}">{label}<details class="server-select">'
            f'<summary>{current}</summary><ul aria-labelledby="dashboard-server">'
            f'<li><a href="{general_url}"{guide_current}>{guide_icon}'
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
        section = request.query.get("page")
        if section == "help":
            from .help_center import guide_key

            raise web.HTTPSeeOther(f"{MANAGE}{guild.id}/help?guide={guide_key(request)}")
        section = "guide" if section == "guide" else "overview"
        raise web.HTTPSeeOther(f"{MANAGE}{guild.id}/{section}")

    def server_sidebar(self, guild_id, section=None, *, help_current=""):
        if section and section.startswith("roles-"):
            section = "roles"
        if section in {"log-confessions", "log-advice", "log-askdm"}:
            section = "community-" + section.removeprefix("log-")
        base = f"{MANAGE}{guild_id}/"

        def page_link(key, label):
            return (
                f'<a href="{base}{key}"'
                f"{' aria-current=page' if key == section else ''}>{escape(label)}</a>"
            )

        def group(title, entries):
            links = "".join(page_link(key, label) for key, label in entries)
            opened = " open" if any(key == section for key, _ in entries) else ""
            return f"<details{opened}><summary>{escape(title)}</summary>{links}</details>"

        groups = [
            group(
                "Manage Embeds",
                [("custom-embeds", "Custom Embeds"), ("menu-appearance", "Menu Appearance")],
            ),
            group(
                "Members & Invites",
                [
                    ("log-members", "Member & Invite Log"),
                    (CONTEST_SECTION, SECTIONS[CONTEST_SECTION]),
                    ("leveling", "Leveling"),
                ],
            ),
            group("Logs", [("log-server", LOG_TYPES["server"])]),
        ]
        for title, kinds in FEATURE_LOG_GROUPS.items():
            entries = [(f"log-{kind}", LOG_SECTIONS[f"log-{kind}"]) for kind in kinds]
            if title == "Community Features":
                entries = [
                    ("community-" + key, SECTIONS["community-" + key])
                    for key in ("confessions", "advice", "askdm", "media-removal")
                ]
            if title == "General Settings":
                entries.insert(0, ("autoreact", SECTIONS["autoreact"]))
                entries.insert(1, ("roles", "Role Management"))
                entries[0:0] = [("autodelete", "AutoDelete"), ("autothread", "AutoThread")]
            if title == "Tickets":
                entries.insert(0, ("tickets", "Ticketing Panels"))
            if title == "Checklists":
                entries.insert(0, ("checklists", "Checklist Setup"))
            groups.append(group(title, entries))
        navigation = (
            '<div class="nav-group"><p class="nav-heading">'
            f'<img src="{ROOT}art/command-center.png" alt="Command Center"></p>'
            + page_link("overview", SECTIONS["overview"])
            + group(
                "Welcome",
                [(key, SECTIONS[key]) for key in ("welcome", "welcome-setup", "welcome-active")],
            )
            + "".join(groups)
            + "</div>"
        )
        return sidebar(
            base + "guide",
            navigation,
            invite_button=self.dashboard.install_button(another=True),
            home_current=section is None,
            help_url=base + "help",
            help_current=help_current,
        )

    async def guide(self, request):
        guild, member = await self.administrator(request)
        return command_guide(
            self.server_sidebar(guild.id), self.selector(member.id, guild.id, guide=True)
        )

    async def help(self, request):
        from .help_center import guide_key, help_center

        guild, member = await self.administrator(request)
        key = guide_key(request)
        return help_center(
            key,
            self.server_sidebar(guild.id, "help", help_current=key),
            self.selector(member.id, guild.id, help_guide=key),
        )

    def layout(self, guild, user_id, section, content, *, notice="", error=False):
        title = (
            ROLE_MENUS[section.removeprefix("roles-")][0]
            if section.startswith("roles-")
            else SECTIONS[section]
        )
        intro_key = (
            section.removeprefix("community-").replace("-", "_")
            if section.startswith("community-")
            else "verification"
            if section in {"welcome-setup", "welcome-active"}
            else ROLE_MENUS[section.removeprefix("roles-")][1]
            if section.startswith("roles-")
            else "logs"
            if section == "logs" or section.startswith("log-")
            else "invite_contest"
            if section == CONTEST_SECTION
            else "custom_embeds"
            if section == "custom-embeds"
            else "menu_appearance"
            if section == "menu-appearance"
            else "checklist_setup"
            if section == "checklists"
            else "settings:welcome"
            if section == "welcome"
            else section
        )
        heading = f'<img src="{ROOT}art/settings-{section}.png" alt="{escape(title)}">'
        status_code = 400 if error else 200
        status_role = "alert" if error else "status"
        status = (
            f'<p class="settings-notice" role="{status_role}">{escape(notice)}</p>'
            if notice
            else ""
        )
        automation_script = (
            f'<script src="{ROOT}automation.js" defer></script>'
            if section in {"autodelete", "autothread"}
            else ""
        )
        return web.Response(
            content_type="text/html",
            status=status_code,
            text=f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · KY BOT</title><link rel="stylesheet" href="{ROOT}dashboard.css">
<link rel="icon" href="{ROOT}art/ky-bot-icon.png" type="image/png"></head>
<body class="dashboard{" role-dashboard" if section.startswith("roles-") else ""}">
<a class="skip-link" href="#configuration">Skip to configuration</a>
{self.server_sidebar(guild.id, section)}
<main id="configuration" tabindex="-1">
<header class="settings-heading">{self.selector(user_id, guild.id)}
<h1>{heading}</h1></header>
{submenu_introduction(intro_key)}
{status}{menu_headings(content)}</main>
<script src="{ROOT}command-guide.js" defer></script>
{f'<script src="{ROOT}role-management.js" defer></script>' if section.startswith("roles-") else ""}
{f'<script src="{ROOT}welcome-setup.js" defer></script>' if section == "welcome-setup" else ""}
{f'<script src="{ROOT}custom-embeds.js" defer></script>' if section == "custom-embeds" else ""}
{f'<script src="{ROOT}tickets.js" defer></script>' if section == "tickets" else ""}
{f'<script src="{ROOT}checklists.js" defer></script>' if section == "checklists" else ""}
{automation_script}
{f'<script src="{ROOT}menu-appearance.js" defer></script>' if section == "menu-appearance" else ""}
{f'<script src="{ROOT}leveling.js" defer></script>' if section == "leveling" else ""}
{f'<script src="{ROOT}community.js" defer></script>' if section.startswith("community-") else ""}
<script src="{ROOT}styling.js" defer></script>
</body></html>""",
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
            repository = self.bot.server_settings.repository
            colors = (
                (await repository.get_colors(guild.id))[1]
                if hasattr(repository, "get_colors")
                else {}
            )
            content = self.welcome_forms(guild, saved, colors=colors)
        elif section == CONTEST_SECTION:
            from .invite_contest import contest_forms

            content = await contest_forms(self, guild)
        else:
            content = await self.log_forms(
                guild, saved, section.removeprefix("log-"), request.query.get("source", "")
            )
        return self.layout(guild, member.id, section, content, notice=notice, error=error)

    async def page(self, request):
        if request.match_info["section"] not in SECTIONS:
            raise web.HTTPNotFound()
        guild, member = await self.administrator(request)
        if request.match_info["section"] == "logs":
            kind = request.query.get("log", "server")
            if kind not in LOG_TYPES:
                kind = "server"
            raise web.HTTPSeeOther(f"{MANAGE}{guild.id}/log-{kind}")
        return await self.settings_page(
            request, guild, member, notice="Settings saved." if request.query.get("saved") else ""
        )

    def welcome_forms(self, guild, saved, *, colors=None):
        from .styling import editor as styling_editor

        def card(action, title, fields, label, *, upload=False):
            markup = form(action, title, fields, label, upload=upload)
            opened = " open" if action in {"channel", "message"} else ""
            return (
                markup.replace(
                    f'<article class="setting"><h2>{title}</h2>',
                    f'<details class="setting settings-disclosure"{opened}>'
                    f'<summary><h2>{title}</h2></summary><div class="settings-disclosure-body">',
                    1,
                ).removesuffix("</article>")
                + "</div></details>"
            )

        appearance = (
            field("title", "Title", saved.welcome_title, 'required maxlength="48"')
            + styling_editor(
                {
                    "styling": dict(
                        version=2,
                        overall=dict(mode="solid", palette={"base": "#" + saved.welcome_accent}),
                        overrides={},
                        saved={},
                        colors=colors or {},
                    )
                },
                solid_only=True,
                targets={"overall": "Welcome image accent"},
            )
            + field(
                "dim",
                "Background darkening",
                saved.welcome_dim,
                'type="number" required min="0" max="80"',
            )
        )
        return (
            '<div class="settings-grid welcome-experience-grid">'
            + card(
                "channel",
                "Welcome Channel",
                channel_select(guild, "Send welcomes to", saved.welcome_channel_id),
                "Save channel",
            )
            + card(
                "message",
                "Welcome Message",
                "<label>Message ({member} and {server} supported)"
                f'<textarea name="message" required maxlength="1500" rows="4">'
                f"{escape(saved.welcome_message)}</textarea></label>",
                "Save message",
            )
            + card("appearance", "Welcome Image Appearance", appearance, "Save appearance")
            + card(
                "background",
                "Welcome Background",
                "<label>Background image (up to 8 MB)"
                '<input type="file" name="background" accept="image/png,image/jpeg,image/webp"'
                " required></label>",
                "Upload background",
                upload=True,
            )
            + card("reset", "Standard Artwork", "", "Restore silver floral background")
            + '</div><div class="setting-actions"><a class="button" '
            f'href="{MANAGE}{guild.id}/welcome/preview">Preview welcome card</a></div>'
        )

    async def log_forms(self, guild, saved, kind, selected_source=""):
        from .log_destinations import destination_forms

        repo = self.bot.server_settings.repository
        selected = await repo.get_log_exclusions(guild.id, kind)
        exclusions = form(
            "exclusions",
            "Channel Exclusions",
            channel_picker(
                guild,
                "Exclude channels or entire categories",
                selected,
                name="excluded",
                multiple=True,
                include_categories=True,
                channels=(channel for channel in guild.channels if channel.type in CHANNEL_TYPES),
            ),
            "Save exclusions",
        )
        if kind == "server":
            destinations = form(
                "activity",
                "Log Destination",
                channel_select(guild, "Send logs to", saved.log_channel_id),
                "Save channel",
            )
        elif kind == "members":
            fields = channel_select(guild, "Send logs to", saved.member_log_channel_id)
            fields += (
                '<p class="log-destination-context">Channel exclusions apply to joins '
                "with an identifiable invite.</p>"
            )
            destinations = form(
                "members",
                "Log Destination",
                fields,
                "Save channel",
            )
        else:
            destinations = await destination_forms(
                self.bot, guild, kind, selected_source, saved=saved
            )
        return f'<div class="settings-grid">{destinations}{exclusions}</div>'

    async def contest_preview(self, request):
        from .invite_contest import contest_preview

        guild, _ = await self.administrator(request)
        return await contest_preview(
            self,
            guild,
            request.match_info["region"],
            accent=request.query.get("accent"),
            framed=request.query.get("framed"),
            fresh=request.query.get("fresh") == "1",
        )

    async def contest_draft_preview(self, request):
        from .invite_contest import draft_preview

        if request.headers.get("Origin") != self.dashboard.settings.origin:
            raise web.HTTPForbidden()
        guild, _ = await self.administrator(request)
        return await draft_preview(self, guild, await request.post())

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
            '<form class="channel-picker" method="get" data-reaction-channels>'
            + channel_picker(
                guild,
                "Destination channels",
                channel_ids,
                channels=channels.values(),
                multiple=True,
                required=True,
            )
            + '<div class="setting-actions"><a class="button" href="?" data-clear-reactions>'
            'Clear destinations</a><noscript><button class="button" type="submit">'
            "Open channels</button></noscript></div></form>"
        )
        saved_groups = {}
        for cid, rule in rules.items():
            channel = channels.get(cid)
            category = getattr(channel, "category", None)
            category_name = (
                "Unavailable channels"
                if channel is None
                else (getattr(category, "name", None) or "Uncategorized")
            )
            key = (getattr(category, "id", None), category_name)
            label = (
                f'<a href="?channel={cid}">#{escape(channel.name)}</a>'
                if channel is not None
                else f"Channel {cid}"
            )
            settings = rule["settings"]
            triggers = ", ".join(
                CONTENT[value] for value in settings["content"] if value in CONTENT
            )
            filters = ", ".join(label for key, label in FILTERS.items() if settings[key])
            emojis = escape(" ".join(settings["emojis"]))
            selected_rule = " data-selected-rule" if cid in channel_ids else ""
            saved_groups.setdefault(key, []).append(
                f"<li{selected_rule}>{label} · {'Enabled' if rule['enabled'] else 'Paused'}"
                f"<p>{emojis} · {escape(triggers)}"
                + (f" · {escape(filters)}" if filters else "")
                + "</p>"
                + (f"<p>{escape(rule['error'])}</p>" if rule.get("error") else "")
                + "</li>"
            )
        rules_list = "".join(
            f"<details open><summary>{escape(name)}</summary><ul>{''.join(links)}</ul></details>"
            for (_, name), links in saved_groups.items()
        )
        listing = (
            '<article class="setting reaction-list" data-reaction-list><h2>Saved Rules</h2>'
            + (
                '<label class="check" data-rule-filter hidden>'
                '<input type="checkbox">Show only rules for open channels</label>'
                "<p data-selected-empty hidden>No rules are saved for the open channels.</p>"
                if channel_ids and rules_list
                else ""
            )
            + (rules_list or "<p>No reaction rules are saved.</p>")
            + "</article>"
        )
        saved_rules = [rules[cid] for cid in channel_ids if cid in rules]
        settings = saved_rules[0]["settings"] if saved_rules else defaults()
        identity = ""
        for cid in channel_ids:
            revision = escape(rules[cid]["revision"]) if cid in rules else ""
            channel_name = escape(channels[cid].name)
            identity += (
                f'<input type="hidden" name="channel" value="{cid}" '
                f'data-channel-name="#{channel_name}">'
                f'<input type="hidden" name="revision" value="{revision}">'
            )
        fields = identity + field(
            "emojis",
            "Emojis",
            " ".join(settings["emojis"]),
            'required maxlength="2000" placeholder="Paste emojis or :server_emoji:"',
        )
        fields += (
            reaction_emoji_controls(guild) + "<fieldset><legend>Trigger content</legend>"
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
            review = (
                "<div data-reaction-review hidden>"
                '<button class="button" type="button">Review changes</button>'
                '<p aria-live="polite"></p></div>'
            )
            controls = form("save", "Configure Reactions", fields + review, "Save rules")
            if not channel_ids:
                controls = (
                    '<article class="setting"><h2>Configure Reactions</h2>'
                    "<p>Select a destination channel to configure reactions.</p>"
                    f'<fieldset class="reaction-disabled" disabled>{fields}'
                    '<button class="button" type="button">Review changes</button>'
                    "</fieldset></article>"
                )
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
        return (
            listing
            + picker
            + '<div class="settings-grid" data-reaction-editor>'
            + controls
            + "</div>"
        )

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
        if section not in SECTIONS or section == "logs":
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
        target = fields.get("target")
        if section in LOG_SECTIONS and isinstance(target, str) and target.isdecimal():
            destination += "&" + urlencode({"source": target})
        if section == "autoreact":
            destination += "&" + urlencode([("channel", cid) for cid in channels])
        raise web.HTTPSeeOther(destination)

    async def save_setting(self, section, guild, fields):
        service = self.bot.server_settings
        repo = service.repository
        action = fields.get("action")
        if not isinstance(action, str):
            raise ValueError("Choose a settings action.")
        if section == CONTEST_SECTION:
            from .invite_contest import save_contest

            return await save_contest(self, guild, fields, action)
        if section in LOG_SECTIONS and action == "destination":
            from .log_destinations import save_destination

            kind = section.removeprefix("log-")
            saved = await repo.get(guild.id) if kind in ("flash", "automation") else None
            return await save_destination(self.bot, guild, kind, fields, saved=saved)
        if section == "autoreact":
            return self.save_reaction_rule(guild, fields, action)
        if (section, action) == ("overview", "publish"):
            await service.command_center_panels.publish(guild, snowflake(fields.get("channel")))
        elif (section, action) == ("welcome", "message"):
            await service.set_welcome_message(guild.id, str(fields.get("message", "")))
        elif (section, action) == ("welcome", "appearance"):
            accent = str(fields.get("accent", ""))
            if fields.get("styling"):
                from ky_bot.design.embed_styling import resolve
                from ky_bot.design.embed_styling import validate as validate_styling

                accent = resolve(validate_styling(fields["styling"]))[2]
            await service.set_welcome_appearance(
                guild.id,
                str(fields.get("title", "")),
                accent,
                str(fields.get("dim", "")),
            )
            if fields.get("styling"):
                from .styling import save_palettes

                await save_palettes(self.bot, guild.id, fields["styling"])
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
        elif section in LOG_SECTIONS and action == "exclusions":
            kind = section.removeprefix("log-")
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
                ("log-server", "activity"): (service.set_log_channel, repo.clear_log_channel),
                ("log-members", "members"): (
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
