"""Administrator-only Welcome & Verification setup inside the Command Center."""

import asyncio
import copy
import io

import discord

from ky_bot.design.menu_design import default_profile, render_menu
from ky_bot.design.menu_introductions import with_introduction
from ky_bot.tickets.views import Edit, Panel, button
from ky_bot.views.menu_context import defer_menu, display_menu, menu_parent, private_parent

from .model import PANELS, design

PAGES = dict(
    home="WELCOME & VERIFICATION",
    journey="ENTRY OPTIONS & CHANNELS",
    roles="ROLES & ACCESS",
    rules="RULES SETUP",
    private_rules="PRIVATE ONBOARDING RULES",
    permanent_rules="PERMANENT RULES POST",
    tickets="VERIFICATION TICKETS",
    logging="VERIFICATION LOGS",
    panels="PANEL DESIGN",
    design="PANEL EDITOR",
    active="ACTIVE VERIFICATIONS",
    review="ON/OFF & PUBLISH",
)


async def open_menu(cog, i, parent, *, page="home", selected=None, notice=None, offset=0):
    parent = menu_parent(parent, i)
    if parent is None or not await parent.interaction_check(i):
        return
    await defer_menu(i, parent)
    revision, config = await cog.store.config(i.guild_id)
    tickets = await cog.tickets.store.listed(i.guild_id) if page == "active" else []
    view = Admin(cog, parent, revision, config, page, selected, tickets, notice, offset=offset)
    profile = default_profile("settings:submenu")
    if isinstance(getattr(parent, "design", None), dict):
        profile.update(parent.design)
    profile.update(title="WELCOME & VERIFICATION 𖥸 " + PAGES[page], _rotated_divider=True)
    view.design = profile
    header, footer = await asyncio.to_thread(render_menu, profile, profile["title"])
    header = await asyncio.to_thread(with_introduction, header, "verification")
    files = [
        discord.File(io.BytesIO(header), filename="tickets_header.png"),
        discord.File(io.BytesIO(footer), filename="tickets_footer.png"),
    ]
    files.extend(await asyncio.to_thread(category_artwork, view, profile))
    try:
        await display_menu(i, view, files, parent)
    finally:
        for file in files:
            file.close()


def category_artwork(view, profile):
    from ky_bot.checklists.artwork import title_image
    from ky_bot.views.media import NoAltMediaGalleryItem
    from ky_bot.views.menu_strips import heading
    from ky_bot.views.sections import navigation_item, preview_action, section_dividers

    children, files = [], []
    for child in list(view.panel.children):
        if isinstance(child, discord.ui.Separator):
            continue
        title = heading(child)
        if title and not navigation_item(child) and not preview_action(child):
            name = f"ky_strip_verification_{len(files)}.png"
            raw = title_image(title, profile["style"], profile.get("text_color"), layout="trailing")
            files.append(discord.File(io.BytesIO(raw), filename=name))
            children.append(discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://" + name)))
            text = child.children[0] if isinstance(child, discord.ui.Section) else child
            text.content = text.content.partition("\n")[2] or "\u200b"
        children.append(child)
    view.panel.clear_items()
    for child in children:
        view.panel.add_item(child)
    section_dividers(view.panel)
    return files


class Admin(Panel):
    def __init__(self, cog, parent, revision, config, page, selected, tickets, notice, *, offset=0):
        super().__init__(artwork=True)
        self.cog, self.parent, self.revision, self.config = cog, parent, revision, config
        if page in {"private_rules", "permanent_rules"}:
            selected = "entry_rules" if page == "private_rules" else "rules"
        self.page, self.selected = page, selected
        self.offset = offset
        self.menu_path = (
            "WELCOME EXPERIENCE" if page == "home" else "WELCOME & VERIFICATION",
            PAGES[page],
        )
        if notice:
            self.text(notice)
        if page == "home":
            for key, description in (
                (
                    "journey",
                    "Start here: turn rules and staff approval on or off, choose destinations, "
                    "and enable or pause onboarding.",
                ),
                (
                    "rules",
                    "Write and format the rules, customize the panel, then choose "
                    "whether to publish a permanent rules post.",
                ),
                (
                    "roles",
                    "Choose entry and member roles, staff access and newcomer channel permissions.",
                ),
                (
                    "panels",
                    "Customize the member-facing messages, artwork, text, colors and buttons.",
                ),
                ("tickets", "Optional staff-review intake questions, tools and ticket timing."),
                (
                    "logging",
                    "Optionally save the conversation and a compact staff log before archiving.",
                ),
                ("review", "Change the on/off controls, check access, and publish the setup."),
                ("active", "Review active newcomer tickets using KY BOT’s existing ticket tools."),
            ):
                if key in {"tickets", "active"} and not config.get("require_staff", True):
                    continue
                self.row(
                    PAGES[key], description, "Manage" if key != "review" else "Review", self.go(key)
                )
        elif page == "journey":
            self.switch(
                "enabled",
                "WELCOME ONBOARDING",
                "Keep Off while setting up. On publishes and enables the current setup; "
                "Off pauses new onboarding without changing existing roles or permissions.",
            )
            self.switch(
                "require_rules",
                "RULES CHECK",
                "On: members read and agree to the rules. Off: skip this check. "
                "The permanent rules post is a separate option in Rules Setup.",
            )
            self.switch(
                "require_staff",
                "VERIFICATION STEP",
                "On: staff approve members in a ticket. Off: no staff review. "
                "The rules check remains independent.",
            )
            self.text(
                "**ARRIVAL CHANNEL · OPTIONAL**\n-# Members first land here. "
                "The welcome post links to the rules/verification channel and reposts on joins."
            )
            self.channel(
                "initial_channel", "Initial welcome channel · repost on every join", optional=True
            )
            self.text(
                "**ENTRY PANEL CHANNEL**\n-# Members begin here. This panel follows your "
                "rules-check and staff-approval choices below."
            )
            self.channel("channel", "Entry panel channel")
            self.text(
                "**ROLE-SELECTION CHANNEL · OPTIONAL**\n-# The success panel links here "
                "only after the member has completed entry."
            )
            self.channel("role_channel", "Role-selection destination · after entry", optional=True)
            self.row(
                "MEMBER PANEL DESIGN" if config["channel"] else "CREATE ENTRY CHANNEL",
                "Customize the arrival message, rules, success message, and other panels."
                if config["channel"]
                else "Create the channel where members begin onboarding.",
                "Customize" if config["channel"] else "Create",
                self.go("panels")
                if config["channel"]
                else self.create_channel("channel", "welcome"),
            )
        elif page == "roles":
            self.switch(
                "require_staff",
                "VERIFICATION STEP · STAFF APPROVAL",
                "On: staff approve newcomers in a ticket. Off: no staff review. "
                "The rules check is controlled separately in Rules Setup.",
            )
            self.role("entry_role", "Entry role given when a member joins", multiple=False)
            self.role("verified_role", "Member role given after completing entry", multiple=False)
            if config.get("require_staff", True) or config["log_enabled"] or config["staff_roles"]:
                self.role(
                    "staff_roles",
                    "Staff access roles · used for staff review or private logs",
                    multiple=True,
                )
            self.row(
                "CHANNEL DESTINATIONS",
                "Choose or create the arrival, entry-panel, and role-selection channels.",
                "Edit channels",
                self.go("journey"),
            )
            self.row(
                "NEWCOMER ACCESS",
                "Restrict only the selected entry role to the initial welcome, "
                "verification and optional rules channels. "
                "Existing members and other role permissions are preserved. Review other "
                "autoroles for conflicting grants.",
                "Apply access",
                self.apply_access,
            )
        elif page == "rules":
            self.switch(
                "require_rules",
                "RULES CHECK",
                "On: members read and agree to the rules before entry or staff review. "
                "Off: skip this step. This does not disable the permanent rules post.",
            )
            self.switch(
                "public_rules",
                "PERMANENT RULES POST",
                "Include a permanent reference post when publishing welcome settings. "
                "Turning this off leaves an already-published rules post in place.",
            )
            self.row(
                "RULES LIST",
                "Add multiple rules with bullets, numbers, arrows or a custom marker.",
                "Edit list",
                self.edit_rules_list,
            )
            formats = discord.ui.Select(
                placeholder="Rules list format",
                options=[
                    discord.SelectOption(
                        label=label, value=value, default=config["rules_list_style"] == value
                    )
                    for value, label in (
                        ("bullets", "Bullets"),
                        ("numbered", "Numbered list"),
                        ("arrows", "Arrows"),
                        ("dashes", "Dashes"),
                        ("custom", "Custom marker"),
                        ("plain", "No markers"),
                    )
                ],
            )

            async def rule_format(i):
                await self.commit(i, rules_list_style=formats.values[0])

            self.text("-# Rules list format")
            self.picker(formats, rule_format)
            self.row(
                "PRIVATE ONBOARDING RULES",
                "Rules shown privately after a member clicks Read the rules in the entry channel.",
                "Set up",
                self.go("private_rules"),
            )
            self.row(
                "PERMANENT RULES POST",
                "Optional public reference post, separate from the private agreement panel.",
                "Set up",
                self.go("permanent_rules"),
            )
        elif page == "private_rules":
            self.switch(
                "require_rules",
                "RULES CHECK",
                "Members must read and agree before receiving access or staff review.",
            )
            self.text(
                "Only the member sees these rules after clicking Read the rules on the "
                "entry card in your secondary onboarding channel. With staff approval off, "
                "agreeing assigns the member role and removes the entry role."
            )
            self.row(
                "RULES LIST",
                "Edit the rules shared with the permanent reference post.",
                "Edit list",
                self.edit_rules_list,
            )
            self.row(
                "PRIVATE PANEL DESIGN",
                "Customize the private rules header, footer and text.",
                "Customize",
                self.go("design", "entry_rules"),
            )
            self.row(
                "AGREEMENT BUTTON",
                "Choose the agreement label and optional emoji.",
                "Edit",
                self.edit_controls,
            )
            self.row(
                "PREVIEW PRIVATE RULES", "Only you will see this preview.", "Preview", self.preview
            )
            self.row(
                "PUBLIC ENTRY CARD",
                "Customize the card members click to open the private rules.",
                "Customize",
                self.go("design", "welcome"),
            )
            self.row(
                "APPLY CHANGES",
                "Publish your saved panel changes to the entry card.",
                "Go to publish",
                self.go("review"),
            )
        elif page == "permanent_rules":
            self.switch(
                "public_rules",
                "PERMANENT RULES POST",
                "Publish a public reference post. This post has no agreement button.",
            )
            self.row(
                "PERMANENT PANEL DESIGN",
                "Customize the public rules header, footer and text.",
                "Customize",
                self.go("design", "rules"),
            )
            self.channel("rules_channel", "Permanent rules destination · optional")
            if not config["rules_channel"]:
                self.row(
                    "CREATE RULES CHANNEL",
                    "Create a permanent reference channel for the saved server rules.",
                    "Create",
                    self.create_channel("rules_channel", "server-rules"),
                )
            self.row(
                "PREVIEW RULES",
                "Review the rules list and panel before publishing.",
                "Preview",
                self.preview_rules,
            )
            self.row(
                "PUBLISH PERMANENT RULES",
                "Post or refresh this rules panel without enabling verification.",
                "Publish rules" if config["public_rules"] else "Publish & enable rules",
                self.publish_rules,
            )
        elif page == "tickets":
            self.role("staff_roles", "Verification staff roles", multiple=True)
            self.row(
                "INTAKE QUESTIONS",
                f"{len(config['questions'])} questions · optional · up to five.",
                "Edit",
                self.edit_questions,
            )
            reminders = discord.ui.Select(
                placeholder=f"Remind after {config['reminder_hours']} hours",
                options=[
                    discord.SelectOption(
                        label=f"{hours} hours",
                        value=str(hours),
                        default=config["reminder_hours"] == hours,
                    )
                    for hours in (6, 12, 18, 23)
                ],
            )

            async def reminder(i):
                await self.commit(i, reminder_hours=int(reminders.values[0]))

            self.picker(reminders, reminder)
            self.text(
                "**TICKET TIMING**\n-# Approved and denied tickets archive 12 hours after "
                "the decision. "
                "Unanswered tickets archive 24 hours after opening only if the newcomer "
                "never interacts. "
                "Requests waiting on staff do not expire under that rule. Expiration "
                "notices are sent privately by DM."
            )
            self.row(
                "STAFF TICKET TOOLS",
                "Claim tickets, manage participants, add private notes, send saved "
                "replies and export transcripts.",
                "Active tickets",
                self.go("active"),
            )
            self.row(
                "SAVED REPLIES",
                f"{len(config['saved_replies'])} verification replies · "
                "separate from support tickets.",
                "Edit",
                self.edit_replies,
            )
            self.row(
                "TRANSCRIPTS & LOGS",
                "Choose whether conversations are saved before archiving.",
                "Manage",
                self.go("logging"),
            )
        elif page == "logging":
            self.toggle(
                "log_enabled",
                "VERIFICATION LOGGING",
                "Rules-only entry records acceptance. Staff verification saves the conversation "
                "before archiving; failed delivery keeps the thread open for retry.",
            )
            self.channel("log_channel", "Private verification log channel")
            self.row(
                "PRIVATE LOG ACCESS",
                "Restrict the selected log channel to verification staff, administrators "
                "and KY BOT.",
                "Apply privacy",
                self.log_privacy,
            )
            self.text(
                "**LOG FORMAT**\n-# Member · Outcome · Archive reason · Transcript link. "
                "Uses KY BOT’s standard log title and emblem footer. Conversation "
                "exports include current messages, "
                "timestamps, attachments and panel content; previously deleted messages "
                "are unavailable."
            )
        elif page == "panels":
            options = [
                discord.SelectOption(
                    label={
                        "entry_rules": "Private onboarding rules",
                        "rules": "Permanent rules post",
                        "welcome": "Secondary-channel entry card",
                        "journey": "Arrival welcome post",
                    }.get(key, title.title()),
                    value=key,
                )
                for key, (title, _, _) in PANELS.items()
                if key not in {"archived", "log"}
                and (
                    config.get("require_staff", True)
                    or key not in {"onboarding", "ticket", "reminder", "denied", "expired"}
                )
            ]
            picker = discord.ui.Select(
                placeholder="Choose the verification panel to customize", options=options
            )

            async def choose(i):
                await open_menu(cog, i, parent, page="design", selected=picker.values[0])

            self.picker(picker, choose)
            self.toggle(
                "use_server_name",
                "SERVER-NAME WORDING",
                "Optional server-name wording for default member messages. Custom text "
                "supports {server_name}.",
            )
            self.channel("landing_channel", "Optional channel members visit after approval")
        elif page == "design":
            spec = design(config, selected, published=False)
            self.text(
                f"**{PANELS[selected][0]}**\n-# Changes save as drafts. "
                + (
                    "This public reference post has no agreement button. "
                    "Private onboarding rules have their own design in Rules Setup."
                    if selected == "rules"
                    else "On/Off & Publish applies them to published panels."
                )
            )
            self.row(
                "FULL EMBED CUSTOMIZATION",
                "Headers and footers, uploaded artwork, sections, KY BOT typography, "
                "colors and saved palettes.",
                "Open editor",
                self.edit_appearance,
            )
            self.row(
                "DESCRIPTION" if selected == "rules" else "DESCRIPTION & BUTTON",
                "Centered italic description below the header."
                if selected == "rules"
                else "Centered italic description, button wording, emoji and style.",
                "Edit",
                self.edit_controls,
            )
            if selected == "approved":
                self.row(
                    "ROLE NAVIGATION",
                    "Customize the role-selection button label. This link has no icon.",
                    "Edit",
                    self.edit_role_navigation,
                )
            styles = discord.ui.Select(
                placeholder="Button style",
                options=[
                    discord.SelectOption(
                        label=key.title(), value=key, default=spec["button_color"] == key
                    )
                    for key in ("primary", "secondary", "success", "danger")
                ],
            )

            async def style(i):
                spec["button_color"] = styles.values[0]
                await self.save_panel(i, spec)

            if selected != "rules":
                self.picker(styles, style)
            self.row(
                "PRIVATE PREVIEW",
                "Review this panel without publishing or changing member roles.",
                "Preview",
                self.preview,
            )
        elif page == "active":
            records = [
                t
                for t in tickets
                if t.get("verification")
                and not t.get("thread_archived_at")
                and t["state"] not in {"failed", "deleted", "creating"}
            ]
            self.offset = min(max(0, offset), max(0, (len(records) - 1) // 25 * 25))
            self.text(
                f"**ACTIVE VERIFICATIONS**\n-# {len(records)} active tickets · "
                f"Page {self.offset // 25 + 1} of {max(1, (len(records) + 24) // 25)}."
            )
            if records:
                picker = discord.ui.Select(
                    placeholder="Choose a verification ticket",
                    options=[
                        discord.SelectOption(
                            label=f"{t['owner_username']} · {t['verification']['stage']}"[:100],
                            value=t["id"],
                        )
                        for t in records[self.offset : self.offset + 25]
                    ],
                )

                async def choose(i):
                    await cog.tickets.action(i, picker.values[0], "manage")

                self.picker(picker, choose)
            if self.offset:
                self.row(
                    "VERIFICATION QUEUE",
                    "View the previous group of tickets.",
                    "Previous page",
                    self.go("active", offset=self.offset - 25),
                )
            if self.offset + 25 < len(records):
                self.row(
                    "VERIFICATION QUEUE",
                    "View the next group of tickets.",
                    "Next page",
                    self.go("active", offset=self.offset + 25),
                )
            self.row(
                "VERIFICATION QUEUE",
                "Refresh this view after reviewing a ticket.",
                "Refresh",
                self.go("active"),
            )
        elif page == "review":
            self.switch(
                "enabled",
                "WELCOME ONBOARDING",
                "On publishes and enables the current setup. Off pauses new onboarding. "
                "Existing members, roles, permissions, and open tickets are preserved.",
            )
            self.switch(
                "require_rules",
                "RULES CHECK",
                "On: read and agree to the rules. Off: skip this step.",
            )
            self.switch(
                "require_staff",
                "VERIFICATION STEP",
                "On: staff approval in a private ticket. Off: no staff review.",
            )
            self.switch(
                "public_rules",
                "PERMANENT RULES POST",
                "Include the permanent reference post when publishing. "
                "Turning this off does not delete an existing rules post.",
            )
            self.row(
                "CHECK ACCESS",
                "Review the selected roles and channel restrictions before publishing.",
                "Check",
                self.check_access,
            )
            self.row(
                "PUBLISH SETTINGS",
                "Publish the welcome panel, optional rules panel and saved designs. "
                "Keeps your onboarding On/Off choice.",
                "Publish updates",
                self.publish,
            )
        self.row(
            "BACK",
            "Return to the previous menu.",
            "Back",
            self.go(
                "rules"
                if page in {"private_rules", "permanent_rules"}
                else "permanent_rules"
                if page == "design" and selected == "rules"
                else "private_rules"
                if page == "design" and selected == "entry_rules"
                else "panels"
                if page == "design"
                else "home"
            )
            if page != "home"
            else self.back,
        )
        if page != "home":
            self.row("COMMAND CENTER", "Return to the main Command Center.", "Home", self.home)
        self.finish()

    async def interaction_check(self, i):
        return await self.parent.interaction_check(i)

    def go(self, page, selected=None, *, offset=None):
        async def callback(i):
            await open_menu(
                self.cog,
                i,
                self.parent,
                page=page,
                selected=selected,
                offset=self.offset if offset is None and page == "active" else offset or 0,
            )

        return callback

    async def commit(self, i, **changes):
        if not await self.interaction_check(i):
            return
        config = copy.deepcopy(self.config) | changes
        notice = "Settings saved."
        async with self.cog.tickets.config_lock:
            await self.cog.store.save(i.guild_id, self.revision, config)
            if {"require_staff", "require_rules"} & changes.keys():
                try:
                    await self.cog.refresh_entry_panels(i.guild)
                    notice = "Options saved and published entry messages updated."
                except (discord.HTTPException, ValueError):
                    notice = (
                        "Options saved. Published messages could not refresh; "
                        "check channel access and use Publish updates to retry."
                    )
        await open_menu(
            self.cog,
            i,
            self.parent,
            page=self.page,
            selected=self.selected,
            notice=notice,
        )

    async def preview_rules(self, i):
        self.selected = "rules"
        await self.preview(i)

    async def publish_rules(self, i):
        if not await self.interaction_check(i):
            return
        await i.response.defer()
        async with self.cog.tickets.config_lock:
            await self.cog.publish_rules(i.guild, i.user, self.revision)
        await open_menu(
            self.cog,
            i,
            self.parent,
            page=self.page,
            notice="Permanent rules published. Verification settings were not enabled or changed.",
        )

    def role(self, key, placeholder, *, multiple):
        self.text("-# " + placeholder)
        ids = self.config[key] if multiple else [self.config[key]] if self.config[key] else []
        control = discord.ui.RoleSelect(
            placeholder=placeholder,
            min_values=0 if multiple else 1,
            max_values=25 if multiple else 1,
            default_values=[discord.Object(id=id) for id in ids],
        )

        async def choose(i):
            if not await self.interaction_check(i):
                return
            roles = control.values
            if key != "staff_roles":
                await self.cog.roles.checked_roles(
                    i.guild, i.user.id, [r.id for r in roles], public=True
                )
            elif any(r.is_default() for r in roles):
                raise ValueError("@everyone cannot review verification tickets.")
            await self.commit(i, **{key: [r.id for r in roles] if multiple else roles[0].id})

        self.picker(control, choose)

    def channel(self, key, placeholder, *, optional=False):
        if self.page != "journey":
            self.text("-# " + placeholder)
        control = discord.ui.ChannelSelect(
            placeholder=placeholder,
            channel_types=[discord.ChannelType.text],
            min_values=0 if optional else 1,
            default_values=[discord.Object(id=self.config[key])] if self.config[key] else [],
        )

        async def choose(i):
            await self.commit(i, **{key: control.values[0].id if control.values else 0})

        self.picker(control, choose)

    def switch(self, key, title, description):
        self.text(f"**{title}**\n-# {description}")
        control = discord.ui.Select(
            placeholder=title.title(),
            options=[
                discord.SelectOption(
                    label=label, value=value, default=self.config[key] is (value == "on")
                )
                for value, label in (("on", "On"), ("off", "Off"))
            ],
        )

        async def change(i):
            enabled = control.values[0] == "on"
            if key == "enabled" and enabled:
                await self.publish(i, enable=True)
            else:
                await self.commit(i, **{key: enabled})

        self.picker(control, change)

    def toggle(self, key, title, description):
        async def change(i):
            await self.commit(i, **{key: not self.config[key]})

        self.row(
            title,
            description + (" Enabled." if self.config[key] else " Disabled."),
            "Disable" if self.config[key] else "Enable",
            change,
        )

    def create_channel(self, key, name):
        async def create(i):
            if not await self.interaction_check(i):
                return
            await i.response.defer()
            channel = await i.guild.create_text_channel(name, reason="Welcome verification setup")
            await self.commit(i, **{key: channel.id})

        return create

    async def apply_access(self, i):
        if not await self.interaction_check(i):
            return
        await i.response.defer()
        from .permissions import apply_gate

        await apply_gate(self.cog, i.guild, i.user, self.config)
        await open_menu(
            self.cog, i, self.parent, page="roles", notice="Newcomer role access applied."
        )

    async def log_privacy(self, i):
        if not await self.interaction_check(i):
            return
        await i.response.defer()
        from ky_bot.tickets.log_access import privacy_overwrites

        channel = i.guild.get_channel(self.config["log_channel"])
        if not isinstance(channel, discord.TextChannel):
            raise ValueError("Select the verification log channel first.")
        await channel.edit(
            overwrites=privacy_overwrites(channel, set(self.config["staff_roles"])),
            reason="Private verification logs",
        )
        await open_menu(
            self.cog, i, self.parent, page="logging", notice="Private log access applied."
        )

    async def edit_questions(self, i):
        async def save(event, values):
            await self.commit(
                event, questions=[q.strip() for q in values["questions"].splitlines() if q.strip()]
            )

        await i.response.send_modal(
            Edit(
                self,
                "Verification intake questions",
                [
                    (
                        "questions",
                        "One question per line · up to five",
                        "\n".join(self.config["questions"]),
                        229,
                    )
                ],
                save,
            )
        )

    async def edit_replies(self, i):
        async def save(event, values):
            replies = {}
            for line in values["replies"].splitlines():
                if line.strip():
                    name, sep, text = line.partition(" | ")
                    if not sep or not 1 <= len(name.strip()) <= 100 or not text.strip():
                        raise ValueError("Use name | message on each line.")
                    replies[name.strip()] = text.strip()
            if len(replies) > 25:
                raise ValueError("Save up to 25 verification replies.")
            await self.commit(event, saved_replies=replies)

        await i.response.send_modal(
            Edit(
                self,
                "Verification saved replies",
                [
                    (
                        "replies",
                        "One per line: name | message",
                        "\n".join(f"{k} | {v}" for k, v in self.config["saved_replies"].items()),
                        3500,
                    )
                ],
                save,
            )
        )

    async def edit_appearance(self, i):
        from .editor import open_editor

        if await self.interaction_check(i):
            await defer_menu(i, self.parent)
            await open_editor(self.cog, i, self.parent, self.selected)

    async def save_panel(self, i, panel):
        panels = copy.deepcopy(self.config["panels"])
        panels[self.selected] = panel
        await self.commit(i, panels=panels)

    async def edit_controls(self, i):
        spec = design(self.config, self.selected, published=False)

        async def save(event, values):
            if values.get("button_emoji"):
                from ky_bot.admin_functions.autoreact.service import parse_emojis

                emojis = parse_emojis(values["button_emoji"], event.guild)
                if len(emojis) != 1:
                    raise ValueError("Choose one button emoji.")
                values["button_emoji"] = emojis[0]
            elif "button_emoji" in values:
                values["button_emoji"] = None
            spec.update(values)
            await self.save_panel(event, spec)

        await i.response.send_modal(
            Edit(
                self,
                "Panel description & button",
                [
                    (
                        "introduction",
                        "Centered italic description below header",
                        spec["introduction"],
                        250,
                    ),
                    *(
                        []
                        if self.selected == "rules"
                        else [
                            (
                                "ack_label" if self.selected == "entry_rules" else "button_label",
                                "Agreement button label"
                                if self.selected == "entry_rules"
                                else "Button label",
                                spec["ack_label"]
                                if self.selected == "entry_rules"
                                else spec["button_label"],
                                80,
                            ),
                            (
                                "button_emoji",
                                "Button emoji · optional",
                                spec["button_emoji"] or "",
                                100,
                            ),
                        ]
                    ),
                ],
                save,
            )
        )

    async def edit_role_navigation(self, i):
        spec = design(self.config, self.selected, published=False)

        async def save(event, values):
            spec.update(values, roles_button_emoji=None)
            await self.save_panel(event, spec)

        await i.response.send_modal(
            Edit(
                self,
                "Role navigation button",
                [
                    (
                        "roles_button_label",
                        "Role-selection button label",
                        spec["roles_button_label"],
                        80,
                    ),
                ],
                save,
            )
        )

    async def edit_rules_list(self, i):
        rules = self.config.get("rules_list")
        if rules is None:
            rules = design(self.config, "rules", published=False)["appearance"]["body"].splitlines()

        async def save(event, values):
            await self.commit(
                event,
                rules_list=[line.strip() for line in values["rules"].splitlines() if line.strip()],
                rules_marker=values["marker"],
            )

        await i.response.send_modal(
            Edit(
                self,
                "Server rules list",
                [
                    ("rules", "One rule per line", "\n".join(rules), 3000),
                    ("marker", "Custom list marker · optional", self.config["rules_marker"], 30),
                ],
                save,
            )
        )

    async def preview(self, i):
        from .panels import button as member_button
        from .panels import render_panel

        await i.response.defer(ephemeral=True, thinking=True)
        config = copy.deepcopy(self.config)
        config["published_panels"] = copy.deepcopy(config["panels"])
        view, files = await asyncio.to_thread(
            render_panel,
            self.selected,
            config,
            i.guild,
            controls=[]
            if self.selected in {"journey", "rules"}
            else [
                member_button(
                    "0" * 32,
                    "accept" if self.selected == "entry_rules" else "start",
                    design(config, self.selected),
                    label=design(config, self.selected)["ack_label"]
                    if self.selected == "entry_rules"
                    else None,
                )
            ],
            preview=True,
        )
        back = button("Back", self.go(self.page, self.selected))
        # Preview belongs only to this administrator and opens its own navigation.
        parent = private_parent(self.parent, i)

        async def return_to(event):
            await open_menu(self.cog, event, parent, page=self.page, selected=self.selected)

        back.callback = return_to
        view.add_item(discord.ui.ActionRow(back))
        try:
            await i.followup.send(view=view, files=files, ephemeral=True)
        finally:
            for file in files:
                file.close()

    async def check_access(self, i):
        from .permissions import validate_setup

        if await self.interaction_check(i):
            await i.response.defer()
            await validate_setup(self.cog, i.guild, i.user, self.config)
            await open_menu(
                self.cog,
                i,
                self.parent,
                page="review",
                notice="Selected roles, channels and newcomer restrictions passed review.",
            )

    async def publish(self, i, *, enable=None):
        enable = self.config["enabled"] if enable is None else enable
        if await self.interaction_check(i):
            await i.response.defer()
            async with self.cog.tickets.config_lock:
                revision, _ = await self.cog.store.config(i.guild_id)
                if revision != self.revision:
                    raise ValueError("Settings changed. Refresh before publishing.")
                await self.cog.publish(i.guild, i.user, self.revision, self.config, enable=enable)
            await open_menu(
                self.cog,
                i,
                self.parent,
                page=self.page,
                notice=(
                    "Welcome panels published. Onboarding is "
                    + ("On. " if enable else "Off. ")
                    + "Entry card button: "
                    + design(self.config, "welcome", published=False)["button_label"]
                    + (
                        " · staff approval."
                        if self.config.get("require_staff", True)
                        else " · private rules agreement; no staff ticket."
                        if self.config["require_rules"]
                        else " · direct entry."
                    )
                ),
            )

    async def disable(self, i):
        await self.commit(i, enabled=False)

    async def back(self, i):
        self.parent.section = "welcome"
        await self.parent.refresh(i)

    async def home(self, i):
        self.parent.section = "overview"
        self.parent.home_page = 1
        await self.parent.refresh(i)
