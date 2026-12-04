"""Guided, guild-scoped dashboard workflows over the existing role services."""

import asyncio
import copy
import json
import re
import secrets
import time
from datetime import UTC, datetime
from html import escape
from types import SimpleNamespace
from urllib.parse import urlencode

from aiohttp import web

from ky_bot.roles.views import Session, bulk_defaults, panel_defaults, rule_defaults

from . import ROOT, STATIC
from .channel_picker import channel_picker

MENUS = {
    "assign": ("Assign Roles", "assign_roles"),
    "remove": ("Remove Roles", "remove_roles"),
    "autoroles": ("Autoroles", "autoroles"),
    "self-assign": ("Self-Assign Roles", "self_assign_roles"),
    "history": ("Role History", "role_history"),
}
TOKEN = re.compile(r"[a-f0-9]{32}\Z")
TTL = 600


def hidden(name, value):
    return f'<input type="hidden" name="{name}" value="{escape(str(value or ""), quote=True)}">'


def number(value):
    if not isinstance(value, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", value):
        raise ValueError("Choose valid server roles and members.")
    result = int(value)
    if result >= 2**64:
        raise ValueError("Choose valid server roles and members.")
    return result


def ids(form, name):
    result = list(dict.fromkeys(number(value) for value in form.getall(name, []) if value))
    if len(result) > 25:
        raise ValueError("Choose up to 25 roles or people in each field.")
    return result


def member_ids(form, name):
    result = ids(form, name)
    extra = form.get(name + "_ids", "").strip()
    if len(extra) > 2000:
        raise ValueError("Keep member IDs to 2,000 characters or fewer.")
    for value in re.split(r"[\s,]+", extra) if extra else ():
        match = re.fullmatch(r"<@!?([1-9][0-9]{0,19})>", value)
        result.append(number(match[1] if match else value))
    result = list(dict.fromkeys(result))
    if len(result) > 25:
        raise ValueError("Choose up to 25 people in each field.")
    return result


def select(name, label, choices, selected="", attributes=""):
    options = "".join(
        f'<option value="{escape(str(value))}"'
        f"{' selected' if str(value) == str(selected) else ''}>{escape(text)}</option>"
        for value, text in choices
    )
    return f'<label>{label}<select name="{name}" {attributes}>{options}</select></label>'


def choice(value, name, label):
    return (
        f'<label class="role-check"><input type="checkbox" name="{name}" value="1"'
        f"{' checked' if value else ''}>{label}</label>"
    )


def role_picker(guild, name, label, selected=()):
    selected = set(selected)
    choices = "".join(
        f'<option value="{role.id}"{" selected" if role.id in selected else ""}>'
        f"{escape(role.name)}</option>"
        for role in sorted(guild.roles, key=lambda role: role.position, reverse=True)
        if not role.is_default() and not role.managed
    )
    return (
        f'<label>{label}<select name="{name}" multiple size="5" data-role-options>'
        f"{choices}</select>"
        "<small>Choose one or more roles.</small></label>"
    )


def people_picker(guild, name, label, selected=()):
    selected = set(selected)
    members = sorted(getattr(guild, "members", ()), key=lambda item: item.display_name.casefold())
    visible = {item.id: item for item in members[:500]}
    visible.update({item.id: item for item in members if item.id in selected})
    choices = "".join(
        f'<option value="{item.id}"{" selected" if item.id in selected else ""}>'
        f"{escape(item.display_name)} · {item.id}</option>"
        for item in visible.values()
    )
    extra = ", ".join(str(value) for value in selected if value not in visible)
    return (
        f'<label>{label}<select name="{name}" multiple size="5">{choices}</select></label>'
        f"<details><summary>Choose people by mention or ID</summary><label>Member mentions or IDs"
        f'<input name="{name}_ids" value="{escape(extra)}" maxlength="2000" '
        'placeholder="Paste mentions or member IDs, separated by commas"></label>'
        "<p>Use this when someone is not in the list. Up to 25 people total.</p></details>"
    )


def role_names(guild, values):
    return (
        ", ".join(
            escape(role.name) if (role := guild.get_role(value)) else f"Unavailable role {value}"
            for value in values
        )
        or "None"
    )


def member_names(guild, values):
    return (
        ", ".join(
            escape(member.display_name) if (member := guild.get_member(value)) else str(value)
            for value in values
        )
        or "None"
    )


def when(created):
    stamp = datetime.fromtimestamp(created, UTC)
    return f'<time datetime="{stamp.isoformat()}">{stamp:%Y-%m-%d %H:%M} UTC</time>'


class DashboardRoles:
    def __init__(self, center):
        self.center = center
        self.drafts = {}
        self.lock = asyncio.Lock()

    def register(self, router):
        async def script(request):
            return web.FileResponse(STATIC / "role-management.js")

        router.add_get(ROOT + "role-management.js", script)
        base = ROOT + r"manage/{guild:[0-9]{1,20}}/roles"
        router.add_post(base + "/self-assign/preview", self.menu_preview)
        router.add_post(base + "/self-assign/image", self.menu_image)
        router.add_get(base, self.index)
        router.add_get(base + "/{menu:assign|remove|autoroles|self-assign|history}", self.page)
        router.add_post(base + "/{menu:assign|remove|autoroles|self-assign|history}", self.save)

    def cog(self):
        cog = self.center.bot.get_cog("RoleManagement")
        if cog is None:
            raise web.HTTPServiceUnavailable(text="Role Management is temporarily unavailable.")
        return cog

    @staticmethod
    def base(guild):
        return f"{ROOT}manage/{guild.id}/roles/"

    async def index(self, request):
        guild, _ = await self.center.administrator(request)
        raise web.HTTPSeeOther(self.base(guild) + "assign")

    def draft(self, token, guild, member, menu):
        value = self.drafts.get(token)
        if not value or value["expires"] < time.time():
            raise ValueError("This draft expired or was already confirmed. Start a new operation.")
        if (value["guild"], value["actor"], value["menu"]) != (guild.id, member.id, menu):
            raise web.HTTPForbidden()
        return value

    def new_draft(self, guild, member, menu, data):
        now = time.time()
        self.drafts = {key: value for key, value in self.drafts.items() if value["expires"] > now}
        if len(self.drafts) >= 100:
            raise ValueError("Too many open role drafts. Try again in a few minutes.")
        token = secrets.token_hex(16)
        self.drafts[token] = dict(
            guild=guild.id, actor=member.id, menu=menu, expires=now + TTL, data=data, review=None
        )
        return token

    def layout(self, guild, member, menu, content, *, notice="", error=False):
        navigation = "".join(
            f'<a class="button" href="{self.base(guild)}{key}"'
            f"{' aria-current=page' if key == menu else ''}>{title}</a>"
            for key, (title, _) in MENUS.items()
        )
        return self.center.layout(
            guild,
            member.id,
            "roles-" + menu,
            '<div class="role-layout"><nav class="role-rail" aria-label="Role Management">'
            f'{navigation}</nav><section class="role-workflow" aria-label="{MENUS[menu][0]}">'
            f"{content}</section></div>",
            notice=notice,
            error=error,
        )

    async def page(self, request):
        guild, member = await self.center.administrator(request)
        self.cog()
        menu = request.match_info["menu"]
        try:
            if menu in {"assign", "remove"}:
                token = request.query.get("draft", "")
                draft = self.draft(token, guild, member, menu) if token else None
                step = request.query.get("step", "1") if draft else "1"
                content = self.bulk_form(guild, menu, token, draft, step)
            elif menu == "history":
                content = await self.history(guild, request.query)
            else:
                revision, config = await self.cog().store.config(guild.id)
                content = self.config_form(
                    guild,
                    member,
                    menu,
                    revision,
                    config,
                    request.query,
                    palettes=await self.palettes(guild.id),
                )
            return self.layout(guild, member, menu, content, notice=request.query.get("notice", ""))
        except ValueError as error:
            return self.layout(
                guild,
                member,
                menu,
                f'<a class="button" href="{self.base(guild)}{menu}">Start again</a>',
                notice=str(error),
                error=True,
            )

    def bulk_form(self, guild, menu, token, draft, step):
        if step not in {"1", "2", "3"} or step != "1" and not draft:
            raise ValueError("Start by choosing roles.")
        data = draft["data"] if draft else bulk_defaults(menu)
        steps = "".join(
            (
                f'<a class="button" href="?{urlencode(dict(draft=token, step=index))}"'
                f"{' aria-current=step' if step == str(index) else ''}>{index}. {title}</a>"
            )
            if draft and (index < 3 or draft["review"])
            else (
                f"<span{' aria-current=step' if step == str(index) else ''}>{index}. {title}</span>"
            )
            for index, title in enumerate(("Choose roles", "Choose members", "Review"), 1)
        )
        prefix = f'<nav class="role-steps" aria-label="Operation steps">{steps}</nav>'
        action = "roles" if step == "1" else "members" if step == "2" else "confirm"
        fields = hidden("action", action) + hidden("draft", token)
        if step == "1":
            fields += role_picker(guild, "roles", "Roles to " + menu, data["roles"])
            fields += (
                '<label>Audit-log reason <small>Optional</small><textarea name="reason" '
                f'maxlength="300">{escape(data["reason"])}</textarea></label>'
            )
        elif step == "2":
            fields += select(
                "scope",
                "Apply to",
                [
                    ("selected", "Specific people"),
                    ("everyone", "Everyone"),
                    ("roles", "Members with any selected role"),
                ],
                data["scope"],
                attributes="data-role-scope-picker",
            )
            fields += select(
                "kind",
                "Member type",
                [("humans", "Humans only"), ("bots", "Bots only"), ("both", "Humans and bots")],
                data["kind"],
            )
            fields += (
                '<details open data-role-scope-target="selected"><summary>Specific people</summary>'
                + people_picker(guild, "members", "Selected people", data["members"])
                + "</details>"
            )
            fields += (
                '<details open data-role-scope-target="roles"><summary>Filter by roles</summary>'
                + role_picker(
                    guild, "filter_roles", "Members with any of these roles", data["filter_roles"]
                )
            )
            fields += "</details><details><summary>Exclusions</summary>" + role_picker(
                guild, "exclude_roles", "Excluded roles", data["exclude_roles"]
            )
            fields += people_picker(
                guild, "exclude_members", "Excluded people", data["exclude_members"]
            )
            fields += "</details>"
        else:
            review = draft["review"]
            if not review:
                raise ValueError("Choose members and review the operation first.")
            scope = (
                member_names(guild, review["members"])
                if review["scope"] == "selected"
                else "Everyone"
                if review["scope"] == "everyone"
                else "Members with: " + role_names(guild, review["filter_roles"])
            )
            fields += (
                '<dl class="role-review">'
                f"<dt>Operation</dt><dd>{MENUS[menu][0]}</dd>"
                f"<dt>Roles</dt><dd>{role_names(guild, review['roles'])}</dd>"
                f"<dt>Members</dt><dd>{scope}</dd>"
                f"<dt>Matching members</dt><dd>{len(review['targets']):,}</dd>"
                f"<dt>Member type</dt><dd>{escape(review['kind'])}</dd>"
                f"<dt>Excluded roles</dt><dd>{role_names(guild, review['exclude_roles'])}</dd>"
                f"<dt>Excluded people</dt><dd>{member_names(guild, review['exclude_members'])}</dd>"
                f"<dt>Reason</dt><dd>{escape(review['reason']) or 'Not provided'}</dd></dl>"
                "<p>Only the reviewed members are included. Existing roles, departed or excluded "
                "members are skipped. Assignments also skip members awaiting screening. "
                "Other roles are preserved.</p>"
            )
        label = (
            "Continue" if step == "1" else "Review changes" if step == "2" else "Confirm changes"
        )
        return (
            prefix
            + '<article class="setting"><form method="post">'
            + fields
            + (
                f'<div class="setting-actions"><button class="button primary" type="submit">'
                f"{label}</button></div></form></article>"
            )
        )

    def context(self, guild, member, revision, config):
        context = Session(self.cog(), None, SimpleNamespace(guild=guild, user=member))
        context.revision, context.config = revision, config
        return context

    @staticmethod
    def validate_roles(guild, values):
        if any(guild.get_role(value) is None for value in values):
            raise ValueError("Choose roles that belong to this server.")

    async def save(self, request):
        if request.headers.get("Origin") != self.center.dashboard.settings.origin:
            raise web.HTTPForbidden()
        guild, member = await self.center.administrator(request)
        cog, menu = self.cog(), request.match_info["menu"]
        form = await request.post()
        if any(not isinstance(value, str) for value in form.values()):
            raise web.HTTPBadRequest(text="Use text fields for role settings.")
        action = form.get("action", "")
        try:
            if menu in {"assign", "remove"}:
                destination = await self.bulk_save(guild, member, menu, form)
            elif menu == "history":
                destination = await self.history_save(guild, member, form)
            else:
                revision, config = await cog.store.config(guild.id)
                expected = form.get("revision", "") or None
                if revision != expected:
                    raise ValueError("Role settings changed. Refresh before saving.")
                collection = "autoroles" if menu == "autoroles" else "panels"
                token = form.get("entry", "")
                if not TOKEN.fullmatch(token):
                    raise ValueError("Choose a valid saved entry.")
                existing = next((item for item in config[collection] if item["id"] == token), None)
                if action in {"delete", "pause", "enable"}:
                    if existing is None:
                        raise ValueError("That entry is no longer available.")
                    value = copy.deepcopy(existing)
                    if action == "delete" and form.get("confirm") != "1":
                        raise ValueError("Confirm removal before deleting this entry.")
                    if action != "delete":
                        value["enabled"] = action == "enable"
                        if value["enabled"]:
                            await cog.service.checked_roles(
                                guild, member.id, value["roles"], public=collection == "panels"
                            )
                            value["actor"] = member.id
                    await self.context(guild, member, expected, config).save_entry(
                        collection, value, remove=action == "delete"
                    )
                elif action in {"save", "publish"}:
                    if action == "publish" and collection != "panels":
                        raise ValueError("Choose a self-assign menu to publish.")
                    value = (
                        copy.deepcopy(existing)
                        if existing
                        else (
                            rule_defaults(member.id)
                            if collection == "autoroles"
                            else panel_defaults(member.id)
                        )
                    )
                    if collection == "panels" and form.get("role_menu"):
                        from .role_editor import parse

                        value = parse(
                            form, value | dict(id=token), member.id, await self.palettes(guild.id)
                        )
                        if value["channel"] and guild.get_channel(value["channel"]) is None:
                            raise ValueError("Choose a channel in this server.")
                        if value["roles"]:
                            await cog.service.checked_roles(
                                guild, member.id, value["roles"], public=True
                            )
                        for key in ("required_roles", "blocked_roles"):
                            self.validate_roles(guild, value[key])
                        from ky_bot.admin_functions.autoreact.service import parse_emojis

                        for group in value["categories"]:
                            for item in group["choices"]:
                                if len(parse_emojis(item["emoji"], guild)) != 1:
                                    raise ValueError("Choose one emoji for each choice.")
                        context = self.context(guild, member, expected, config)
                        if action == "publish":
                            await cog.publish(context, value)
                        else:
                            await context.save_entry(collection, value)
                        repository = getattr(
                            getattr(self.center.bot, "server_settings", None), "repository", None
                        )
                        from .styling import save_palettes

                        await save_palettes(
                            self.center.bot, guild.id, value["appearance"]["styling"]
                        )
                        for kind in ("header", "footer"):
                            name = form.get("menu.palette_name." + kind, "").strip()
                            palette = value["appearance"].get(kind + "_palette")
                            if name and palette and repository:
                                await repository.add_palette(guild.id, name, palette)
                        raise web.HTTPSeeOther(
                            self.base(guild)
                            + "self-assign?"
                            + urlencode(
                                dict(
                                    entry=token,
                                    notice="Menu published."
                                    if action == "publish"
                                    else "Draft saved.",
                                )
                            )
                        )
                    value.update(
                        id=token,
                        actor=member.id,
                        roles=ids(form, "roles"),
                        enabled=form.get("enabled") == "1",
                    )
                    await cog.service.checked_roles(
                        guild, member.id, value["roles"], public=collection == "panels"
                    )
                    if collection == "autoroles":
                        kind = form.get("kind", "humans")
                        if kind not in {"humans", "bots", "both"}:
                            raise ValueError("Choose humans, bots, or both.")
                        minutes = form.get("delay", "0") or "0"
                        if not minutes.isdigit() or not 0 <= int(minutes) <= 40320:
                            raise ValueError("Choose a delay from 0 to 40,320 minutes.")
                        excluded = ids(form, "exclude_roles")
                        self.validate_roles(guild, excluded)
                        value.update(
                            kind=kind,
                            delay=int(minutes) * 60,
                            exclude_roles=excluded,
                            screening=form.get("screening") == "1",
                        )
                    else:
                        title = form.get("title", "").strip()
                        if not 1 <= len(title) <= 80 or any(ord(c) < 32 for c in title):
                            raise ValueError("Use a menu title of 1–80 characters on one line.")
                        channel = number(form["channel"]) if form.get("channel") else 0
                        if channel and guild.get_channel(channel) is None:
                            raise ValueError("Choose a channel in this server.")
                        value.update(title=title, channel=channel, single=form.get("single") == "1")
                    context = self.context(guild, member, expected, config)
                    if action == "publish":
                        await cog.publish(context, value)
                    else:
                        await context.save_entry(collection, value)
                else:
                    raise ValueError("Choose a valid role action.")
                destination = (
                    menu
                    + "?"
                    + urlencode(
                        dict(
                            notice="Changes saved."
                            if action != "publish"
                            else "Role menu published."
                        )
                    )
                )
        except (ValueError, KeyError, TypeError, IndexError) as error:
            return self.layout(
                guild,
                member,
                menu,
                f'<a class="button" href="{self.base(guild)}{menu}">Return to {MENUS[menu][0]}</a>',
                notice=str(error),
                error=True,
            )
        except Exception as error:
            import discord

            if not isinstance(error, discord.HTTPException):
                raise
            return self.layout(
                guild,
                member,
                menu,
                "",
                notice="Discord could not complete this action. Refresh and try again.",
                error=True,
            )
        raise web.HTTPSeeOther(self.base(guild) + destination)

    async def bulk_save(self, guild, member, menu, form):
        async with self.lock:
            token = form.get("draft", "")
            draft = self.draft(token, guild, member, menu) if token else None
            action = form.get("action")
            if action == "roles":
                values, reason = ids(form, "roles"), form.get("reason", "").strip()
                if len(reason) > 300:
                    raise ValueError("Keep the reason to 300 characters or fewer.")
                await self.cog().service.checked_roles(guild, member.id, values)
                if draft is None:
                    token = self.new_draft(guild, member, menu, bulk_defaults(menu))
                    draft = self.drafts[token]
                draft["data"].update(roles=values, reason=reason)
                draft["review"] = None
                step = "2"
            elif action == "members" and draft:
                scope, kind = form.get("scope"), form.get("kind")
                if scope not in {"everyone", "selected", "roles"} or kind not in {
                    "humans",
                    "bots",
                    "both",
                }:
                    raise ValueError("Choose a member group and member type.")
                data = draft["data"] | dict(
                    scope=scope,
                    kind=kind,
                    members=member_ids(form, "members") if scope == "selected" else [],
                    filter_roles=ids(form, "filter_roles") if scope == "roles" else [],
                    exclude_roles=ids(form, "exclude_roles"),
                    exclude_members=member_ids(form, "exclude_members"),
                )
                self.validate_roles(guild, data["filter_roles"] + data["exclude_roles"])
                preview = await self.cog().service.preview(guild, member.id, copy.deepcopy(data))
                draft.update(data=data, review=preview)
                step = "3"
            elif action == "confirm" and draft and draft["review"]:
                await self.cog().service.checked_roles(guild, member.id, draft["review"]["roles"])
                job = await self.cog().store.create_job(guild.id, member.id, draft["review"])
                del self.drafts[token]
                return "history?" + urlencode(dict(job=job))
            else:
                raise ValueError("Review the roles and members before confirming.")
            return menu + "?" + urlencode(dict(draft=token, step=step))

    def config_form(self, guild, member, menu, revision, config, query, *, palettes=None):
        collection = "autoroles" if menu == "autoroles" else "panels"
        token = query.get("entry", "")
        existing = next((item for item in config[collection] if item["id"] == token), None)
        if token and existing is None:
            raise ValueError("That saved entry is no longer available.")
        if existing or query.get("new") == "1":
            value = existing or (
                rule_defaults(member.id) if collection == "autoroles" else panel_defaults(member.id)
            )
            if collection == "panels":
                from ky_bot.roles.panels import category, upgrade
                from ky_bot.roles.panels import choice as role_choice

                from .role_editor import editor

                value = upgrade(value)
                if not existing:
                    value["categories"] = [
                        category() | dict(choices=[role_choice(), role_choice() | dict(emoji="🌿")])
                    ]
                    value["style"] = (
                        query.get("style", "buttons")
                        if query.get("style") in {"buttons", "reactions", "explained"}
                        else "buttons"
                    )
                return editor(
                    guild, value, revision, self.base(guild) + "self-assign", palettes=palettes
                )
            fields = hidden("entry", value["id"]) + hidden("revision", revision)
            fields += role_picker(
                guild,
                "roles",
                "Assign roles" if collection == "autoroles" else "Available roles",
                value["roles"],
            )
            if collection == "autoroles":
                fields += select(
                    "kind",
                    "New members",
                    [("humans", "Humans only"), ("bots", "Bots only"), ("both", "Humans and bots")],
                    value["kind"],
                )
                fields += '<label>Delay in minutes<input name="delay" type="number" min="0" '
                fields += f'max="40320" value="{value["delay"] // 60}"></label>'
                fields += choice(value["screening"], "screening", "Wait for membership screening")
                fields += (
                    "<p>The delay starts after joining or completing screening, as selected.</p>"
                )
                fields += role_picker(
                    guild, "exclude_roles", "Excluded roles", value["exclude_roles"]
                )
            else:
                fields += '<label>Menu title<input name="title" maxlength="80" required '
                fields += f'value="{escape(value["title"], quote=True)}"></label>'
                fields += choice(value["single"], "single", "Limit members to one role")
                fields += channel_picker(
                    guild, "Publish channel", [value["channel"]], placeholder="Choose a channel"
                )
                fields += "<p>Save keeps a draft. Publish updates the member-facing menu. "
                fields += "Staff and management roles cannot be offered.</p>"
            fields += choice(value["enabled"], "enabled", "Enabled")
            controls = '<button class="button primary" name="action" value="save">Save '
            controls += "rule</button>" if collection == "autoroles" else "draft</button>"
            if collection == "panels":
                controls += (
                    '<button class="button primary" name="action" value="publish">'
                    "Publish menu</button>"
                )
            return (
                '<article class="setting"><h2>'
                + ("Edit" if existing else "New")
                + (" autorole rule</h2>" if collection == "autoroles" else " self-assign menu</h2>")
                + (
                    f'<form method="post">{fields}<div class="setting-actions">{controls}'
                    f'<a class="button" href="{self.base(guild)}{menu}">Cancel</a>'
                    "</div></form></article>"
                )
            )
        label = "Create rule" if collection == "autoroles" else "Create menu"
        content = f'<a class="button primary" href="?new=1">{label}</a>'
        if not config[collection]:
            if collection == "panels":
                return self.role_style_examples()
            return (
                content
                + '<p class="role-empty">No saved '
                + ("autorole rules" if collection == "autoroles" else "self-assign menus")
                + " yet.</p>"
            )
        for index, value in enumerate(config[collection], 1):
            name = escape(value.get("title", "Rule " + str(index)))
            common = hidden("entry", value["id"]) + hidden("revision", revision)
            toggle = "pause" if value["enabled"] else "enable"
            content += (
                f'<article class="setting"><h2>{name}</h2>'
                f"<p>{role_names(guild, value['roles'])}</p>"
                f"<p>{'Enabled' if value['enabled'] else 'Paused'}</p>"
                '<div class="setting-actions">'
                f'<a class="button" href="?entry={value["id"]}">Edit</a>'
                f'<form method="post">{common}'
                f'<button class="button" name="action" value="{toggle}">'
                f"{toggle.title()}</button></form></div><details><summary>Delete</summary>"
                f'<form method="post">{common}{choice(False, "confirm", "Remove this saved entry")}'
                '<button class="button" name="action" value="delete">Delete entry</button></form>'
                "</details></article>"
            )
        return content

    def role_style_examples(self):
        return (
            '<div class="role-style-examples">'
            + "".join(
                f'<article class="setting"><h2>{label}</h2>'
                f'<div class="role-style-sample">{example}</div>'
                f'<a class="button" href="?new=1&amp;style={key}">Use {label.lower()}</a></article>'
                for key, label, example in (
                    (
                        "buttons",
                        "Emoji buttons",
                        '<button class="button" disabled>✨ Choice label</button> '
                        '<button class="button" disabled>🌿 Choice label</button>',
                    ),
                    (
                        "reactions",
                        "Reaction emojis",
                        "<p>✨ | Choice label<br>🌿 | Choice label</p><p>✨ 1　🌿 1</p>",
                    ),
                    (
                        "explained",
                        "Explained choices",
                        "<p>✨ Choice label<br><small>Optional explanation</small></p>"
                        '<button class="button" disabled>Select</button>',
                    ),
                )
            )
            + "</div>"
        )

    async def palettes(self, guild):
        repository = getattr(getattr(self.center.bot, "server_settings", None), "repository", None)
        return await repository.get_palettes(guild) if repository else {}

    async def menu_preview(self, request):
        if request.headers.get("Origin") != self.center.dashboard.settings.origin:
            raise web.HTTPForbidden()
        guild, member = await self.center.administrator(request)
        from ky_bot.roles.panels import render

        from .role_editor import parse, preview_html

        try:
            form = await request.post()
            value = parse(form, panel_defaults(member.id), member.id, await self.palettes(guild.id))
            for key in ("roles", "required_roles", "blocked_roles"):
                self.validate_roles(guild, value[key])
            view, files = await asyncio.to_thread(
                render, value, int(form.get("page", "0")), preview=True
            )
            try:
                return web.json_response(
                    dict(html=preview_html(view, files), color=str(view.children[0].accent_colour))
                )
            finally:
                view.stop()
                for file in files:
                    file.close()
        except (ValueError, KeyError, TypeError, IndexError) as error:
            return web.json_response(dict(error=str(error)), status=400)

    async def menu_image(self, request):
        if request.headers.get("Origin") != self.center.dashboard.settings.origin:
            raise web.HTTPForbidden()
        await self.center.administrator(request)
        from ky_bot.custom_embeds.model import image_upload

        try:
            form = await request.post()
            upload = form.get("image")
            if not isinstance(upload, web.FileField):
                raise ValueError("Choose an image to upload.")
            raw = upload.file.read(8 * 1024 * 1024 + 1)
            if len(raw) > 8 * 1024 * 1024:
                raise ValueError("Choose an image under 8 MB.")
            image = await asyncio.to_thread(image_upload, raw)
            if len(image) > 2_000_000:
                raise ValueError("Choose a smaller or less complex image for this menu.")
            return web.json_response(dict(image=image))
        except ValueError as error:
            return web.json_response(dict(error=str(error)), status=400)

    async def history(self, guild, query):
        token = query.get("job")
        if token:
            job = await self.cog().store.job(guild.id, token)
            if job is None:
                raise ValueError("That role operation is not available in this server.")
            actor, state, data = job
            content = (
                '<article class="setting">'
                f"<h2>{escape(data['action'].title())} roles · {escape(state)}</h2>"
                f"<p>Started by {actor}</p><p>{role_names(guild, data['roles'])}</p>"
                f"<p>Processed {data['cursor']:,} of {len(data['targets']):,} members.</p>"
                f"<p>{data['changed']:,} changed · {data['skipped']:,} skipped · "
                f"{data['failed']:,} failed.</p><p>{escape(data.get('error', ''))}</p>"
                '<div class="setting-actions"><a class="button" href="">Refresh</a>'
            )
            action = "stop" if state == "running" else "retry" if data["failures"] else ""
            if action:
                content += f'<form method="post">{hidden("job", token)}'
                content += f'<button class="button" name="action" value="{action}">'
                content += (
                    "Stop remaining work</button></form>"
                    if action == "stop"
                    else "Review retry</button></form>"
                )
            return (
                content + "</div><p>Stopping retains completed changes; an in-flight change "
                "may finish.</p></article>"
            )
        offset = query.get("offset", "0")
        if not offset.isdigit() or int(offset) > 100000:
            raise ValueError("Choose a valid history page.")
        offset = int(offset)
        rows, jobs = await self.cog().store.recent(guild.id, offset)
        content = "<h2>Role operations</h2>"
        for token, actor, state, created, raw in jobs:
            data = json.loads(raw)
            content += (
                '<article class="setting">'
                f"<h3>{escape(data['action'].title())} roles · {escape(state)}</h3>"
                f"<p>{role_names(guild, data['roles'])} · {data['changed']:,} changed · "
                f"{data['skipped']:,} skipped · {data['failed']:,} failed</p>"
                f'<a class="button" href="?job={token}">View progress and results</a></article>'
            )
        content += "<h2>Role activity</h2>"
        for actor, created, kind, raw in rows:
            data = json.loads(raw)
            content += (
                f'<article class="setting"><h3>{escape(kind)}</h3>'
                f"<p>{when(created)} · By {member_names(guild, [actor])}</p>"
            )
            detail = data.get("result") or data.get("error") or data.get("section") or "Updated"
            content += f"<p>{escape(detail)}</p>"
            if data.get("member"):
                content += "<p>Member: " + member_names(guild, [data["member"]]) + "</p>"
            if "roles" in data:
                content += "<p>Roles: " + role_names(guild, data["roles"]) + "</p>"
            content += "</article>"
        if not rows and not jobs:
            content += '<p class="role-empty">No role activity on this page.</p>'
        content += '<div class="setting-actions">'
        if offset:
            content += f'<a class="button" href="?offset={max(0, offset - 4)}">Previous page</a>'
        content += '<a class="button" href="">Refresh</a>'
        if len(rows) == 4 or len(jobs) == 4:
            content += f'<a class="button" href="?offset={offset + 4}">Next page</a>'
        return content + "</div>"

    async def history_save(self, guild, member, form):
        token = form.get("job", "")
        job = await self.cog().store.job(guild.id, token)
        if job is None:
            raise ValueError("Choose an operation in this server.")
        _, state, data = job
        if form.get("action") == "stop" and state == "running":
            await self.cog().store.cancel(guild.id, token)
            return "history?" + urlencode(dict(job=token))
        if form.get("action") == "retry" and state != "running" and data["failures"]:
            await self.cog().service.checked_roles(guild, member.id, data["roles"])
            review = data | dict(
                targets=list(data["failures"]),
                cursor=0,
                changed=0,
                skipped=0,
                failed=0,
                failures=[],
                error="",
            )
            menu = data["action"]
            token = self.new_draft(guild, member, menu, copy.deepcopy(review))
            self.drafts[token]["review"] = review
            return menu + "?" + urlencode(dict(draft=token, step="3"))
        raise ValueError("That operation cannot be stopped or retried.")
