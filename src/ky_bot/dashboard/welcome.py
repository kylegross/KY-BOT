"""Administrator-only guided welcome setup over the existing verification service."""

import asyncio
import copy
import json
from html import escape

import discord
from aiohttp import web

from ky_bot.custom_embeds.model import defaults as embed_defaults
from ky_bot.verification.model import PANELS, design, validate
from ky_bot.verification.panels import button, render_panel

from . import ROOT, STATIC
from .role_editor import preview_html

EDITABLE = {
    "initial_channel",
    "channel",
    "role_channel",
    "entry_role",
    "verified_role",
    "staff_roles",
    "require_rules",
    "require_staff",
    "public_rules",
    "rules_channel",
    "log_enabled",
    "log_channel",
    "reminder_hours",
    "use_server_name",
    "landing_channel",
    "questions",
    "saved_replies",
    "rules_list",
    "rules_list_style",
    "rules_marker",
}
CHANNELS = {
    "initial_channel",
    "channel",
    "role_channel",
    "rules_channel",
    "log_channel",
    "landing_channel",
}
PANEL_KEYS = tuple(key for key in PANELS if key not in {"log", "archived"})


def exact_ids(value):
    if isinstance(value, int) and not isinstance(value, bool) and value > 2**53 - 1:
        return str(value)
    if isinstance(value, list):
        return [exact_ids(item) for item in value]
    if isinstance(value, dict):
        return {key: exact_ids(item) for key, item in value.items()}
    return value


def editable(config):
    data = {key: copy.deepcopy(config[key]) for key in EDITABLE}
    data["panels"] = {key: design(config, key, published=False) for key in PANEL_KEYS}
    if data["rules_list"] is None:
        data["rules_list"] = data["panels"]["rules"]["appearance"]["body"].splitlines()
    return exact_ids(data)


def parse(raw, existing, guild):
    from .command_center import snowflake

    if not isinstance(raw, dict):
        raise ValueError("Reload the welcome editor.")
    value = copy.deepcopy(existing)
    for key in EDITABLE & raw.keys():
        item = raw[key]
        if key in CHANNELS | {"entry_role", "verified_role"}:
            item = snowflake(str(item)) if item not in {None, "", 0, "0"} else 0
            target = guild.get_channel(item) if key in CHANNELS else guild.get_role(item)
            if item and (
                target is None or key in CHANNELS and not isinstance(target, discord.TextChannel)
            ):
                raise ValueError("Select channels and roles from this server.")
        elif key == "staff_roles":
            if not isinstance(item, list) or len(item) > 25:
                raise ValueError("Select up to 25 staff roles.")
            item = list(dict.fromkeys(snowflake(str(role)) for role in item if role))
            if any(guild.get_role(role) is None for role in item):
                raise ValueError("Select staff roles from this server.")
        elif key == "reminder_hours":
            item = int(item)
        elif isinstance(existing[key], bool) and type(item) is not bool:
            raise ValueError("Use the welcome settings switches to change this option.")
        value[key] = copy.deepcopy(item)
    if (
        not isinstance(value["saved_replies"], dict)
        or len(value["saved_replies"]) > 25
        or any(
            not isinstance(k, str)
            or not 1 <= len(k) <= 100
            or not isinstance(v, str)
            or not 1 <= len(v) <= 2000
            for k, v in value["saved_replies"].items()
        )
    ):
        raise ValueError("Save up to 25 replies, with a name and message for each.")
    panels = raw.get("panels", {})
    if not isinstance(panels, dict) or any(key not in PANEL_KEYS for key in panels):
        raise ValueError("Choose an editable member panel. Staff log designs are fixed.")
    for key, incoming in panels.items():
        spec = design(value, key, published=False)
        if not isinstance(incoming, dict) or not isinstance(incoming.get("appearance", {}), dict):
            raise ValueError("Reload the panel editor.")
        spec.update(
            {k: copy.deepcopy(v) for k, v in incoming.items() if k in spec and k != "appearance"}
        )
        allowed = embed_defaults().keys() - {"channel", "sticky_every"}
        spec["appearance"].update(
            {k: copy.deepcopy(v) for k, v in incoming.get("appearance", {}).items() if k in allowed}
        )
        for kind in ("header", "footer"):
            spec["use_" + kind] = spec[kind + "_mode"] != "none"
            palette = spec["appearance"].get(kind + "_palette")
            if isinstance(palette, dict) and not any(palette.values()):
                spec["appearance"][kind + "_palette"] = None
        # The approval link intentionally has no icon, including older saved designs.
        spec["roles_button_emoji"] = None
        value["panels"][key] = spec
    return validate(value)


class DashboardWelcome:
    def __init__(self, center):
        self.center = center

    def register(self, router):
        async def script(request):
            return web.FileResponse(STATIC / "welcome-setup.js")

        router.add_get(ROOT + "welcome-setup.js", script)
        base = ROOT + r"manage/{guild:[0-9]{1,20}}/welcome-setup"
        router.add_get(base, self.page)
        router.add_post(base + "/preview", self.preview)
        router.add_post(base + "/image", self.image)
        router.add_post(base, self.save)
        router.add_get(ROOT + r"manage/{guild:[0-9]{1,20}}/welcome-active", self.active)

    def cog(self):
        value = self.center.bot.get_cog("Verification")
        if value is None:
            raise web.HTTPServiceUnavailable(
                text="Welcome verification is temporarily unavailable."
            )
        return value

    def origin(self, request):
        if request.headers.get("Origin") != self.center.dashboard.settings.origin:
            raise web.HTTPForbidden()

    async def page(self, request):
        from .welcome_editor import editor

        guild, member = await self.center.administrator(request)
        revision, source, config = await self.cog().store.dashboard_draft(guild.id)
        from .roles import DashboardRoles

        content = editor(
            guild,
            config,
            revision,
            source,
            palettes=await DashboardRoles(self.center).palettes(guild.id),
        )
        return self.center.layout(guild, member.id, "welcome-setup", content)

    async def payload(self, request, existing, guild):
        # Nine independently customizable panels can contain multiple normalized uploads.
        form = await request.clone(client_max_size=64 * 1024 * 1024).post()
        return form, parse(json.loads(form.get("welcome_config", "{}")), existing, guild)

    async def preview(self, request):
        self.origin(request)
        guild, _ = await self.center.administrator(request)
        try:
            _, _, existing = await self.cog().store.dashboard_draft(guild.id)
            form, config = await self.payload(request, existing, guild)
            key = form.get("panel", "journey")
            if key not in PANEL_KEYS:
                raise ValueError("Choose a member-facing panel to preview.")
            config["published_panels"] = copy.deepcopy(config["panels"])
            controls = []
            if key in {"welcome", "onboarding", "ticket", "entry_rules"}:
                action = {
                    "welcome": "start",
                    "onboarding": "review",
                    "entry_rules": "accept",
                    "ticket": "approve",
                }[key]
                spec = design(config, key)
                controls = [
                    button(
                        "0" * 32,
                        action,
                        spec,
                        label=spec["ack_label"] if key == "entry_rules" else None,
                    )
                ]
            view, files = await asyncio.to_thread(
                render_panel, key, config, guild, controls=controls, preview=True
            )
            try:
                html = preview_html(view, files).replace(
                    "KY BOT role menu artwork", "KY BOT welcome panel artwork"
                )
                return web.json_response(dict(html=html, color=str(view.children[0].accent_colour)))
            finally:
                view.stop()
                for file in files:
                    file.close()
        except (ValueError, KeyError, TypeError, IndexError) as error:
            return web.json_response(dict(error=str(error)), status=400)

    async def image(self, request):
        # Reuse the existing upload limits, image normalization and authority checks.
        from .roles import DashboardRoles

        return await DashboardRoles(self.center).menu_image(request)

    async def save(self, request):
        self.origin(request)
        guild, member = await self.center.administrator(request)
        cog = self.cog()
        saved_revision = None
        try:
            async with cog.tickets.config_lock:
                revision, source, existing = await cog.store.dashboard_draft(guild.id)
                form, config = await self.payload(request, existing, guild)
                if form.get("action") == "reset":
                    if (form.get("revision") or None) != revision:
                        raise ValueError("The draft changed. Reload before resetting it.")
                    if revision:
                        await cog.store.clear_dashboard_draft(guild.id, revision)
                    return web.json_response(dict(reload=True))
                if (form.get("revision") or None) != revision or (
                    form.get("source_revision") or None
                ) != source:
                    raise ValueError("Welcome settings changed. Reload before saving.")
                current, _ = await cog.store.config(guild.id)
                if current != source:
                    raise ValueError(
                        "Command Center settings changed. Reload or reset this draft first."
                    )
                action = form.get("action", "save")
                if "onboarding_enabled" in form:
                    if form["onboarding_enabled"] not in {"on", "off"}:
                        raise ValueError("Choose On or Off for welcome onboarding.")
                    config["enabled"] = form["onboarding_enabled"] == "on"
                if action not in {
                    "save",
                    "publish",
                    "publish-rules",
                    "disable",
                    "apply-access",
                    "check-access",
                    "check-log",
                }:
                    raise ValueError("Choose a supported welcome setup action.")
                revision = await cog.store.save_dashboard_draft(guild.id, revision, source, config)
                saved_revision = revision
                if action in {"save", "publish"}:
                    from .styling import save_palettes

                    for key in PANEL_KEYS:
                        await save_palettes(
                            self.center.bot,
                            guild.id,
                            design(config, key, published=False)["appearance"]["styling"],
                        )
                message = "Welcome draft saved. Your server has not been changed."
                if action == "apply-access":
                    from ky_bot.verification.permissions import apply_gate

                    await apply_gate(cog, guild, member, config)
                    message = "Entry-role access applied. Your welcome draft is saved."
                elif action == "check-access":
                    from ky_bot.verification.permissions import validate_setup

                    await validate_setup(cog, guild, member, config)
                    message = "Roles and newcomer access passed the check."
                elif action == "check-log":
                    from ky_bot.verification.permissions import validate_log

                    validate_log(guild.get_channel(config["log_channel"]), config["staff_roles"])
                    message = "The verification log destination is private and available."
                elif action == "publish":
                    if "onboarding_enabled" in form:
                        await cog.publish(guild, member, source, config, enable=config["enabled"])
                    else:
                        await cog.publish(guild, member, source, config)
                    await cog.store.clear_dashboard_draft(guild.id, revision)
                    revision, source, _ = await cog.store.dashboard_draft(guild.id)
                    _, published = await cog.store.config(guild.id)
                    message = "Welcome panels published. Onboarding is " + (
                        "On." if published["enabled"] else "Off."
                    )
                elif action == "publish-rules":
                    await cog.publish_rules(guild, member, source, config)
                    source, live = await cog.store.config(guild.id)
                    for key in ("rules_message", "rules_message_channel", "public_rules"):
                        config[key] = live[key]
                    revision = await cog.store.save_dashboard_draft(
                        guild.id, revision, source, config
                    )
                    message = "Permanent rules published. Verification was not enabled or changed."
                elif action == "disable":
                    current, live = await cog.store.config(guild.id)
                    if current != source:
                        raise ValueError("Welcome settings changed. Reload before disabling.")
                    source = await cog.store.save(guild.id, source, live | {"enabled": False})
                    config["enabled"] = False
                    revision = await cog.store.save_dashboard_draft(
                        guild.id, revision, source, config
                    )
                    message = (
                        "Onboarding turned off. Existing roles and channel "
                        "permissions are unchanged."
                    )
                return web.json_response(
                    dict(revision=revision, source_revision=source, message=message)
                )
        except (ValueError, KeyError, TypeError, IndexError, discord.HTTPException) as error:
            # Include the saved revision so a permission failure does not strand a draft.
            result = dict(error=str(error))
            if saved_revision:
                result.update(revision=saved_revision)
            return web.json_response(result, status=400)

    async def active(self, request):
        guild, member = await self.center.administrator(request)
        tickets = await self.cog().tickets.store.listed(guild.id)
        rows = [
            row
            for row in tickets
            if row.get("verification")
            and not row.get("thread_archived_at")
            and row["state"] not in {"failed", "deleted", "creating"}
        ]
        content = '<article class="setting"><h2>Active verifications</h2>'
        if not rows:
            content += '<p class="role-empty">No active verifications.</p>'
        for row in rows:
            content += (
                '<div class="welcome-active-ticket">'
                f"<strong>{escape(row['owner_username'])}</strong> · "
                f"{escape(row['verification']['stage'])} "
                '<a class="button" '
                f'href="https://discord.com/channels/{guild.id}/{row["channel"]}" '
                'target="_blank" rel="noopener">Open verification thread</a></div>'
            )
        content += (
            "<p>Use the staff controls inside the private thread to claim, "
            'approve, deny, or manage the ticket.</p><a class="button" '
            'href="">Refresh</a></article>'
        )
        return self.center.layout(guild, member.id, "welcome-active", content)
