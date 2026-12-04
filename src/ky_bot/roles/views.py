"""Role Management menus matching the Command Center's branded, inline controls."""

import asyncio
import copy
import io
import time
import uuid

import discord

from ky_bot.design.menu_design import default_profile, render_menu
from ky_bot.design.menu_introductions import with_introduction
from ky_bot.errors import report_error, send_private
from ky_bot.views.media import NoAltMediaGalleryItem
from ky_bot.views.menu_context import display_menu
from ky_bot.views.sections import section_dividers

TITLES = {
    "home": "ROLE MANAGEMENT",
    "member_roles": "MEMBER ROLES",
    "assign": "ASSIGN ROLES",
    "remove": "REMOVE ROLES",
    "autoroles": "AUTOROLES",
    "rule": "AUTOROLE RULE",
    "self_assign": "SELF-ASSIGN ROLES",
    "panel": "ROLE MENU",
    "history": "ROLE HISTORY",
    "review": "REVIEW ROLE CHANGES",
    "job": "ROLE OPERATION",
}
INTRO_KEYS = {
    "home": "role_management",
    "member_roles": "role_management",
    "assign": "assign_roles",
    "remove": "remove_roles",
    "autoroles": "autoroles",
    "self_assign": "self_assign_roles",
    "history": "role_history",
}


def mentions(ids, *, roles=False):
    return ", ".join(f"<@{'&' if roles else ''}{value}>" for value in ids) or "None selected"


def bulk_defaults(action):
    return dict(
        action=action,
        roles=[],
        scope="selected",
        kind="humans",
        members=[],
        filter_roles=[],
        exclude_roles=[],
        exclude_members=[],
        reason="",
    )


def rule_defaults(owner):
    return dict(
        id=uuid.uuid4().hex,
        actor=owner,
        roles=[],
        kind="humans",
        screening=True,
        delay=0,
        exclude_roles=[],
        enabled=True,
    )


def panel_defaults(owner):
    return dict(
        id=uuid.uuid4().hex,
        actor=owner,
        title="Choose your roles",
        roles=[],
        single=False,
        channel=0,
        message=0,
        enabled=True,
    )


async def artwork(page):
    profile = default_profile("settings:roles")
    profile.update(
        title=("GENERAL SETTINGS" if page == "home" else "ROLE MANAGEMENT") + " 𖥸 " + TITLES[page],
        _rotated_divider=True,
    )
    header, footer = await asyncio.to_thread(render_menu, profile, TITLES[page])
    header = await asyncio.to_thread(with_introduction, header, INTRO_KEYS.get(page, ""))
    return [
        discord.File(io.BytesIO(header), filename="roles_header.png"),
        discord.File(io.BytesIO(footer), filename="roles_footer.png"),
    ]


class Session:
    def __init__(self, cog, parent, interaction):
        self.cog, self.parent = cog, parent
        self.guild, self.owner = interaction.guild, interaction.user.id
        self.generation, self.view = 0, None
        self.revision, self.config = None, None
        self.bulk, self.review, self.rule, self.panel = None, None, None, None
        self.job_id, self.offset = None, 0
        self.lock = asyncio.Lock()

    async def allowed(self, i, generation):
        if self.owner != i.user.id or self.guild.id != i.guild_id or generation != self.generation:
            await send_private(i, "Use the current Role Management menu you opened.")
            return False
        if not i.permissions.administrator:
            await send_private(i, "Administrator access is required.")
            return False
        return await self.parent.interaction_check(i)

    async def show(self, i, page="home", notice=None):
        if self.config is None or page not in {"rule", "panel"}:
            self.revision, self.config = await self.cog.store.config(self.guild.id)
        self.generation += 1
        view = Menu(self, page, notice)
        if page == "history":
            await view.history()
        if page == "job":
            await view.job()
        view.finish()
        attachments = await artwork(page)
        try:
            await display_menu(i, view, attachments, self.parent)
        except BaseException:
            view.stop()
            raise
        finally:
            for attachment in attachments:
                attachment.close()
        if self.view:
            self.view.stop()
        self.view = view

    async def save_entry(self, collection, value, *, remove=False):
        config = copy.deepcopy(self.config)
        entries = config[collection]
        exists = any(entry["id"] == value["id"] for entry in entries)
        if not exists and len(entries) >= 25:
            raise ValueError("You can save up to 25 entries here. Remove an unused entry first.")
        config[collection] = [entry for entry in entries if entry["id"] != value["id"]]
        if not remove:
            config[collection].append(value)
        await self.cog.store.save(self.guild.id, self.revision, config)
        if collection == "autoroles" and (remove or not value["enabled"]):
            await self.cog.store.clear_rule(self.guild.id, value["id"])
        await self.cog.store.history(
            self.guild.id,
            self.owner,
            "Role settings",
            dict(section=collection, entry=value["id"], result="Removed" if remove else "Saved"),
        )


class TextForm(discord.ui.Modal):
    def __init__(self, menu, title, fields, save):
        super().__init__(title=title)
        self.menu, self.save = menu, save
        self.fields = {}
        for key, label, value, limit in fields:
            item = discord.ui.TextInput(
                label=label, default=str(value), max_length=limit, required=False
            )
            self.fields[key] = item
            self.add_item(item)

    async def on_submit(self, i):
        if not await self.menu.interaction_check(i):
            return
        await i.response.defer()
        try:
            async with self.menu.session.lock:
                if not await self.menu.interaction_check(i):
                    return
                await self.save(
                    i, {key: str(item.value).strip() for key, item in self.fields.items()}
                )
        except ValueError as error:
            await send_private(i, str(error))

    async def on_error(self, i, error):
        await report_error(i, error)


class Menu(discord.ui.LayoutView):
    def __init__(self, session, page, notice=None):
        super().__init__(timeout=600)
        self.session, self.page, self.generation = session, page, session.generation
        self.panel = discord.ui.Container(accent_colour=0xD6E2F3)
        self.panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://roles_header.png"))
        )
        self.add_item(self.panel)
        if notice:
            self.text(notice)
        if page in {"home", "member_roles"}:
            for target, description, label in (
                ("assign", "Give one or more roles to everyone or selected members.", "Assign"),
                ("remove", "Remove selected roles from everyone or selected members.", "Remove"),
                ("autoroles", "Set up role assignments for new members.", "Configure"),
                ("self_assign", "Let members choose from approved roles.", "Manage"),
                ("history", "Review role operations, progress and results.", "View"),
            ):
                if page == "member_roles" and target not in {"assign", "remove"}:
                    continue
                self.row(TITLES[target], description, label, self.go(target))
        elif page in {"assign", "remove"}:
            self.bulk()
        elif page == "review":
            self.review()
        elif page == "autoroles":
            self.entries("autoroles", "rule", "Add rule")
        elif page == "rule":
            self.autorule()
        elif page == "self_assign":
            self.entries("panels", "panel", "Create menu")
        elif page == "panel":
            self.role_panel()

    def text(self, content):
        self.panel.add_item(discord.ui.TextDisplay(content))

    def button(self, label, callback, *, danger=False):
        item = discord.ui.Button(
            label=label,
            style=discord.ButtonStyle.danger if danger else discord.ButtonStyle.secondary,
        )

        async def clicked(i):
            async with self.session.lock:
                if not await self.interaction_check(i):
                    return
                await callback(i)

        item.callback = clicked
        return item

    def row(self, title, description, label, callback, *, danger=False):
        self.panel.add_item(
            discord.ui.Section(
                f"**{title}**\n-# {description}",
                accessory=self.button(label, callback, danger=danger),
            )
        )

    def go(self, page):
        async def opened(i):
            await i.response.defer()
            s = self.session
            if page in {"assign", "remove"}:
                s.bulk, s.review = bulk_defaults(page), None
            await s.show(i, page)

        return opened

    def choices(self, title, options, current, save):
        self.text("**" + title + "**")
        picker = discord.ui.Select(
            options=[
                discord.SelectOption(label=label, value=value, default=value == current)
                for value, label in options
            ]
        )

        async def chosen(i):
            async with self.session.lock:
                if not await self.interaction_check(i):
                    return
                await i.response.defer()
                await save(i, picker.values[0])

        picker.callback = chosen
        self.panel.add_item(discord.ui.ActionRow(picker))

    def picker(self, title, target, key, *, users=False, channels=False):
        self.text(
            "**"
            + title
            + "**\n-# "
            + (
                f"<#{target[key]}>"
                if channels and target[key]
                else "None selected"
                if channels
                else mentions(target[key], roles=not users)
            )
        )
        options = dict(min_values=0, max_values=25)
        if channels:
            picker = discord.ui.ChannelSelect(
                channel_types=[discord.ChannelType.text], min_values=1, max_values=1
            )
        else:
            picker = discord.ui.UserSelect(**options) if users else discord.ui.RoleSelect(**options)
            picker.default_values = [
                discord.SelectDefaultValue(
                    id=value,
                    type=discord.SelectDefaultValueType.user
                    if users
                    else discord.SelectDefaultValueType.role,
                )
                for value in target[key]
            ]

        async def chosen(i):
            async with self.session.lock:
                if not await self.interaction_check(i):
                    return
                await i.response.defer()
                target[key] = (
                    picker.values[0].id if channels else [item.id for item in picker.values]
                )
                self.session.review = None
                await self.session.show(i, self.page)

        picker.callback = chosen
        self.panel.add_item(discord.ui.ActionRow(picker))

    async def interaction_check(self, i):
        return await self.session.allowed(i, self.generation)

    async def on_error(self, i, error, item):
        if isinstance(error, ValueError):
            await send_private(i, str(error))
        else:
            await report_error(i, error)

    def finish(self):
        async def back(i):
            await i.response.defer()
            if self.page == "panel" and getattr(self.session, "role_choice_editor", False):
                self.session.role_choice_editor = False
                return await self.session.show(i, "panel")
            if self.page == "home" or self.page == getattr(self.session, "entry_page", None):
                self.session.parent.section = "general"
                await self.session.parent.refresh(i)
                self.stop()
            else:
                target = {
                    "assign": "member_roles"
                    if getattr(self.session, "entry_page", None) == "member_roles"
                    else "home",
                    "remove": "member_roles"
                    if getattr(self.session, "entry_page", None) == "member_roles"
                    else "home",
                    "rule": "autoroles",
                    "panel": "self_assign",
                    "review": self.session.bulk["action"] if self.session.bulk else "home",
                    "job": "history",
                }.get(self.page, "home")
                await self.session.show(i, target)

        self.row("BACK", "Return to the previous menu.", "Back", back)
        section_dividers(self.panel)
        self.panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://roles_footer.png"))
        )

    def bulk(self):
        s, data = self.session, self.session.bulk
        self.picker("ROLES", data, "roles")

        async def scope(i, value):
            data["scope"] = value
            s.review = None
            await s.show(i, self.page)

        self.choices(
            "MEMBERS",
            [
                ("selected", "Selected people"),
                ("everyone", "Everyone"),
                ("roles", "Members with selected roles"),
            ],
            data["scope"],
            scope,
        )
        if data["scope"] == "selected":
            self.picker("SELECTED PEOPLE", data, "members", users=True)
        elif data["scope"] == "roles":
            self.picker("MEMBERS WITH ANY OF THESE ROLES", data, "filter_roles")

        async def kind(i, value):
            data["kind"] = value
            s.review = None
            await s.show(i, self.page)

        self.choices(
            "MEMBER TYPE",
            [("humans", "Humans only"), ("bots", "Bots only"), ("both", "Humans and bots")],
            data["kind"],
            kind,
        )
        self.picker("EXCLUDED ROLES", data, "exclude_roles")
        self.picker("EXCLUDED PEOPLE", data, "exclude_members", users=True)

        async def reason(i):
            async def save(event, values):
                data["reason"] = values["reason"]
                s.review = None
                await s.show(event, self.page)

            await i.response.send_modal(
                TextForm(
                    self,
                    "Audit-log reason",
                    [("reason", "Reason (optional)", data["reason"], 300)],
                    save,
                )
            )

        self.row("REASON", data["reason"] or "Optional audit-log explanation.", "Edit", reason)

        async def review(i):
            await i.response.defer()
            s.review = await s.cog.service.preview(s.guild, s.owner, copy.deepcopy(data))
            s.review["reviewed"] = time.time()
            await s.show(i, "review")

        self.row(
            "REVIEW",
            "Review the target count and selected roles before making changes.",
            "Review",
            review,
        )

    def review(self):
        s, data = self.session, self.session.review
        self.text(
            f"**{data['action'].upper()} ROLES**\n"
            f"{mentions(data['roles'], roles=True)}\n"
            f"**Matching members:** {len(data['targets']):,}\n"
            "Only these reviewed members are included. Existing roles and departed or "
            "excluded members are skipped. Assignments skip members awaiting screening."
        )

        async def confirm(i):
            await i.response.defer()
            if s.review is None or time.time() - data["reviewed"] > 300:
                raise ValueError("This review expired. Review the selections again.")
            await s.cog.service.checked_roles(s.guild, s.owner, data["roles"])
            s.job_id = await s.cog.store.create_job(s.guild.id, s.owner, data)
            s.review = None
            await s.show(i, "job", "Role operation queued. Use Refresh to check progress.")

        self.row(
            "CONFIRM",
            "Apply the reviewed changes. Other roles are preserved.",
            "Confirm changes",
            confirm,
            danger=data["action"] == "remove",
        )

    def entries(self, collection, page, label):
        s = self.session
        entries = s.config[collection]

        async def create(i):
            await i.response.defer()
            if len(entries) >= 25:
                raise ValueError("Remove an unused entry before adding another (maximum 25).")
            if page == "rule":
                s.rule = rule_defaults(s.owner)
            else:
                s.panel = panel_defaults(s.owner)
                from .panels import upgrade

                s.panel = upgrade(s.panel)
            await s.show(i, page)

        self.row(
            "NEW " + ("RULE" if page == "rule" else "MENU"),
            "Configure and review before saving.",
            label,
            create,
        )
        if not entries:
            return self.text("No saved entries yet.")

        async def edit(i, value):
            entry = copy.deepcopy(next(item for item in entries if item["id"] == value))
            if page == "rule":
                s.rule = entry
            else:
                s.panel = entry
            await s.show(i, page)

        self.choices(
            "SAVED " + ("RULES" if page == "rule" else "MENUS"),
            [
                (
                    entry["id"],
                    (
                        ("Enabled" if entry["enabled"] else "Paused")
                        + " · "
                        + entry.get("title", "Rule " + str(index + 1))
                    )[:100],
                )
                for index, entry in enumerate(entries)
            ],
            None,
            edit,
        )

    def autorule(self):
        s, rule = self.session, self.session.rule
        self.picker("ASSIGN ROLES", rule, "roles")

        async def kind(i, value):
            rule["kind"] = value
            await s.show(i, "rule")

        self.choices(
            "NEW MEMBERS",
            [("humans", "Humans only"), ("bots", "Bots only"), ("both", "Humans and bots")],
            rule["kind"],
            kind,
        )
        self.picker("EXCLUDED ROLES", rule, "exclude_roles")

        async def screening(i):
            await i.response.defer()
            rule["screening"] = not rule["screening"]
            await s.show(i, "rule")

        self.row(
            "MEMBERSHIP SCREENING",
            "Wait for members to accept the server’s rules."
            if rule["screening"]
            else "Immediate eligibility, including pending members.",
            "Wait for screening" if not rule["screening"] else "Assign on join",
            screening,
        )

        async def delay(i):
            async def save(event, values):
                try:
                    minutes = int(values["minutes"] or "0")
                except ValueError:
                    raise ValueError("Enter a whole number of minutes.") from None
                if not 0 <= minutes <= 40320:
                    raise ValueError("Choose 0 to 40,320 minutes (up to 28 days).")
                rule["delay"] = minutes * 60
                await s.show(event, "rule")

            await i.response.send_modal(
                TextForm(
                    self,
                    "Autorole delay",
                    [
                        (
                            "minutes",
                            "Minutes after joining / completing screening",
                            rule["delay"] // 60,
                            5,
                        )
                    ],
                    save,
                )
            )

        self.row("DELAY", f"{rule['delay'] // 60:,} minutes after eligibility.", "Edit", delay)
        self.entry_controls(rule, "autoroles", "autoroles")

    def entry_controls(self, entry, collection, page):
        s = self.session

        async def toggle(i):
            await i.response.defer()
            entry["enabled"] = not entry["enabled"]
            await s.show(i, self.page)

        self.row(
            "STATUS",
            "Enabled" if entry["enabled"] else "Paused",
            "Pause" if entry["enabled"] else "Enable",
            toggle,
        )

        async def save(i):
            await i.response.defer()
            await s.cog.service.checked_roles(
                s.guild, s.owner, entry["roles"], public=collection == "panels"
            )
            entry["actor"] = s.owner
            await s.save_entry(collection, entry)
            await s.show(
                i,
                page,
                "Settings saved. Autorole rules apply to future joins."
                if collection == "autoroles"
                else "Menu saved. Publish it to update its roles.",
            )

        self.row("SAVE", "Save these settings for this server.", "Save", save)

        async def delete(i):
            await i.response.defer()
            await s.save_entry(collection, entry, remove=True)
            await s.show(
                i,
                page,
                "Entry removed. Its existing public controls are inactive."
                if collection == "panels"
                else "Rule removed; pending assignments are cancelled.",
            )

        if any(item["id"] == entry["id"] for item in s.config[collection]):
            self.row("DELETE", "Remove this saved entry.", "Delete", delete, danger=True)

    def role_panel(self):
        s, panel = self.session, self.session.panel
        if "categories" in panel:
            from .category_editor import configure

            return configure(self)
        self.picker("AVAILABLE ROLES", panel, "roles")
        self.picker("PUBLISH CHANNEL", panel, "channel", channels=True)

        async def title(i):
            async def save(event, values):
                panel["title"] = values["title"] or "Choose your roles"
                await s.show(event, "panel")

            await i.response.send_modal(
                TextForm(
                    self,
                    "Role menu title",
                    [("title", "Public menu title", panel["title"], 80)],
                    save,
                )
            )

        self.row("TITLE", discord.utils.escape_markdown(panel["title"]), "Edit", title)

        async def single(i):
            await i.response.defer()
            panel["single"] = not panel["single"]
            await s.show(i, "panel")

        self.row(
            "CHOICES",
            "Choose one role." if panel["single"] else "Choose multiple roles.",
            "Allow multiple" if panel["single"] else "Limit to one",
            single,
        )
        self.entry_controls(panel, "panels", "self_assign")

        async def publish(i):
            await i.response.defer()
            await s.cog.publish(s, panel)
            await s.show(i, "self_assign", "Self-assign menu published.")

        self.row(
            "PUBLISH", "Publish or update this menu in the selected channel.", "Publish", publish
        )

    async def history(self):
        s = self.session
        rows, jobs = await s.cog.store.recent(s.guild.id, s.offset)
        for token, actor, state, created, raw in jobs:
            import json

            data = json.loads(raw)

            async def opened(i, token=token):
                await i.response.defer()
                s.job_id = token
                await s.show(i, "job")

            self.row(
                f"{data['action'].upper()} ROLES · {state.upper()}",
                f"<t:{int(created)}:R> · <@{actor}> · "
                f"{data['changed']} changed, {data['skipped']} skipped, {data['failed']} failed.",
                "View",
                opened,
            )
        for actor, created, kind, raw in rows:
            import json

            data = json.loads(raw)
            detail = data.get("result") or data.get("error") or data.get("section") or "Updated"
            content = (
                f"**{kind.upper()}**\n-# <t:{int(created)}:R> · <@{actor}> · "
                + discord.utils.escape_mentions(discord.utils.escape_markdown(detail))
            )
            if data.get("member"):
                content += f"\n-# Member: <@{data['member']}>"
            if "roles" in data:
                content += "\n-# Roles: " + mentions(data["roles"], roles=True)
            self.text(content)
        if not rows and not jobs:
            self.text("No role activity on this page.")

        async def previous(i):
            await i.response.defer()
            s.offset = max(0, s.offset - 4)
            await s.show(i, "history")

        async def next_page(i):
            await i.response.defer()
            s.offset += 4
            await s.show(i, "history")

        controls = discord.ui.ActionRow(
            self.button("Previous page", previous), self.button("Refresh", self.go("history"))
        )
        if len(rows) == 4 or len(jobs) == 4:
            controls.add_item(self.button("Next page", next_page))
        self.panel.add_item(controls)

    async def job(self):
        s = self.session
        entry = await s.cog.store.job(s.guild.id, s.job_id)
        if entry is None:
            return self.text("This role operation is no longer available.")
        actor, state, data = entry
        self.text(
            f"**{data['action'].upper()} ROLES · {state.upper()}**\n"
            f"Started by <@{actor}>\n{mentions(data['roles'], roles=True)}\n"
            f"Processed {data['cursor']:,} of {len(data['targets']):,} members.\n"
            f"Changed: {data['changed']:,} · Skipped: {data['skipped']:,} · "
            f"Failed: {data['failed']:,}"
        )
        if data.get("error"):
            self.text(discord.utils.escape_mentions(discord.utils.escape_markdown(data["error"])))
        self.row("PROGRESS", "Reload the latest operation status.", "Refresh", self.go("job"))
        if state == "running":

            async def cancel(i):
                await i.response.defer()
                await s.cog.store.cancel(s.guild.id, s.job_id)
                await s.show(i, "job", "Stopped remaining work. Completed changes are retained.")

            self.row(
                "STOP",
                "Stop remaining work; an in-flight change may finish.",
                "Stop operation",
                cancel,
                danger=True,
            )
        elif data["failures"]:

            async def retry(i):
                await i.response.defer()
                await s.cog.service.checked_roles(s.guild, s.owner, data["roles"])
                s.review = data | dict(
                    targets=list(data["failures"]),
                    cursor=0,
                    changed=0,
                    skipped=0,
                    failed=0,
                    failures=[],
                    error="",
                    reviewed=time.time(),
                )
                await s.show(i, "review")

            self.row(
                "FAILED MEMBERS", "Review a retry for the failed members only.", "Retry", retry
            )


class PublicRoles(
    discord.ui.DynamicItem[discord.ui.Select], template=r"kyroles:(?P<panel>[a-f0-9]{32})"
):
    def __init__(self, panel_id, *, options=None, single=False):
        super().__init__(
            discord.ui.Select(
                custom_id="kyroles:" + panel_id,
                placeholder="Choose your roles (replaces your choices here)",
                min_values=0,
                max_values=1 if single else len(options or [1]),
                options=options or [discord.SelectOption(label="Roles", value="0")],
            )
        )
        self.panel_id = panel_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        result = cls(match["panel"])
        result.item = item
        return result

    async def callback(self, i):
        await i.response.defer(ephemeral=True, thinking=True)
        cog = i.client.get_cog("RoleManagement")
        try:
            if cog is None:
                raise ValueError("Role menus are temporarily unavailable.")
            await cog.service.self_assign(
                i, self.panel_id, [int(value) for value in self.item.values]
            )
            await i.edit_original_response(content="Your role selections have been updated.")
        except ValueError as error:
            await i.edit_original_response(content=str(error))
        except discord.HTTPException:
            await i.edit_original_response(content="Roles could not be updated. Please try again.")
