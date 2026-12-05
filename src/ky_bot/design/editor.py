"""Settings-only appearance drafts with disabled live-layout previews and atomic apply."""

import asyncio
import base64
import copy
import io

import discord

from ky_bot.checklists.board import BoardView, safe
from ky_bot.design.menu_design import (
    AUTOMATION_KEYS,
    FINISHES,
    automation_profile,
    board_with_profile,
    default_profile,
    normalized_upload,
    profile_for,
)
from ky_bot.errors import report_error, send_private
from ky_bot.views.media import NoAltMediaGalleryItem
from ky_bot.views.menu_context import display_menu, menu_parent
from ky_bot.views.menu_strips import GROUPS, add_strip, category_files, group_sections, strip_files
from ky_bot.views.save_notice import mark_saved, take_notice
from ky_bot.views.sections import navigation_divider, section_dividers

TARGETS = {
    "settings:overview": "Server settings",
    "settings:general": "General settings",
    "settings:welcome": "Welcome settings",
    "settings:logging": "Server activity",
    "settings:autothread": "AutoThread",
    "settings:autoreact": "AutoReact",
    "settings:autodelete": "AutoDelete",
    "settings:leveling": "Leveling",
    "askdm": "Ask to DM/FR · member and admin menus",
    "checklist": "All checklists / default",
    "welcome_image": "Welcome image",
}


FORMAT_GROUPS = {
    "edit": (
        (
            "DESIGN",
            (
                "SELECT MENUS",
                "HEADER IMAGE",
                "FOOTER IMAGE",
                "TEXT & COLORS",
                "IMAGE TEXT & COLORS",
                "IMAGE COLORS",
                "SAVED CUSTOM COLORS",
                "FRAME",
                "RESTORE DEFAULTS",
            ),
        ),
        ("REVIEW & PUBLISH", ("PREVIEW",)),
    ),
    "text_colors": (
        ("DESIGN", ("TEXT & LINE COLORS", "HEADING FINISH", "SAVED CUSTOM COLORS")),
        ("REVIEW & PUBLISH", ("PRIVATE PREVIEW",)),
    ),
}
for part in ("header", "footer"):
    FORMAT_GROUPS[part + "_image"] = (
        (
            part.upper() + " IMAGE",
            ("IMAGE SOURCE", "IMAGE COLORS", "CUSTOM IMAGE COLORS"),
        ),
        ("TITLE", ("IMAGE TEXT & COLORS", "FOOTER ICON", "SAVED CUSTOM COLORS")),
        ("REVIEW & PUBLISH", ("RESET IMAGE", "PRIVATE PREVIEW")),
    )
GROUPS.update({"design:" + page: groups for page, groups in FORMAT_GROUPS.items()})


def checklist_target(key):
    return key == "checklist" or key.startswith("checklist:")


def validate_scope(values):
    if any(checklist_target(key) for key in values) and any(
        not checklist_target(key) for key in values
    ):
        raise ValueError(
            "Edit checklists separately from other menus. Select only checklist targets."
        )


class DesignSession:
    def __init__(self, interaction, service, revision, profiles):
        self.owner, self.guild_id = interaction.user.id, interaction.guild_id
        self.service, self.bot, self.guild = service, interaction.client, interaction.guild
        self.revision, self.profiles = revision, profiles
        self.targets = dict(TARGETS)
        checklists = getattr(self.bot, "checklists", None)
        if checklists:
            for board in checklists.store.boards():
                if board["guild"] == self.guild_id:
                    channel = self.guild.get_channel(board["channel"])
                    name = getattr(channel, "name", board["channel"])
                    self.targets[f"checklist:{board['channel']}"] = (
                        f"Checklist: {board['name'][:50]} · #{name}"
                    )
        self.selected, self.drafts = [], {}
        self.generation, self.page, self.preview_key = 0, 0, None
        self.lock = asyncio.Lock()
        self.command_center = None
        self.preview_origin = None

    @classmethod
    async def create(cls, interaction, service):
        revision, profiles = await service.repository.get_designs(interaction.guild_id)
        return cls(interaction, service, revision, profiles)

    async def allowed(self, interaction, generation):
        if (
            interaction.guild_id == self.guild_id
            and interaction.user.id == self.owner
            and interaction.permissions.administrator
            and generation == self.generation
        ):
            self.command_center = menu_parent(self.command_center, interaction)
            if self.command_center is not None:
                return await self.command_center.interaction_check(interaction)
            return True
        await interaction.response.send_message(
            "Reopen /settings as an administrator to edit designs.", ephemeral=True
        )
        return False

    async def select(self, values):
        validate_scope(values)
        if any(key not in self.targets for key in values):
            raise ValueError("Select menus from this server's design menu.")
        if "welcome_image" in values and len(values) > 1:
            raise ValueError(
                "Edit the single-image welcome card separately from header/footer menus."
            )
        self.selected = list(values)
        for key in values:
            if key not in self.drafts:
                profile = (
                    automation_profile(self.profiles, key.removeprefix("settings:"))
                    if key.removeprefix("settings:") in AUTOMATION_KEYS
                    else profile_for(self.profiles, key)
                )
                if key.startswith("checklist:") and key not in self.profiles:
                    board = self.bot.checklists.store.board(int(key.split(":")[1]))
                    if board and "checklist" not in self.profiles:
                        profile.update(
                            style=board["style"],
                            height=board["height"],
                            title=board["name"],
                            footer_text=board["footer_text"],
                        )
                        for field in ("header_background", "footer_background", "footer_icon"):
                            profile[field] = (
                                base64.b64encode(board[field]).decode() if board[field] else None
                            )
                if key == "welcome_image" and key not in self.profiles:
                    art = await self.service.repository.get_welcome_artwork(self.guild_id)
                    profile.update(
                        title=art.title,
                        dim=art.dim,
                        header_background=base64.b64encode(art.background).decode()
                        if art.background
                        else None,
                    )
                self.drafts[key] = profile

    def change(self, **values):
        mark_saved(self, "Draft updated. Preview and Apply design to save.")
        for key in self.selected:
            self.drafts[key].update(values)
            for color in ("text_color", "header_text_color", "footer_text_color"):
                if color in values:
                    self.drafts[key][color.removesuffix("_color") + "_palette"] = None

    async def open_saved_colors(self, i, *, part=None):
        from ky_bot.design.saved_colors import open_library

        if len(self.selected) != 1:
            raise ValueError("Select one menu to manage its saved custom colors.")
        key = self.selected[0]
        generation = self.generation

        async def allowed(event):
            if self.generation != generation or self.selected != [key]:
                await send_private(event, "The design editor changed. Reopen saved colors.")
                return False
            return True

        async def commit(event, colors, target, color):
            async with self.lock:
                if not await allowed(event):
                    raise ValueError("The design editor changed. Reopen saved colors.")
                self.drafts[key]["saved_colors"] = dict(colors)
                if target:
                    self.drafts[key][target] = color

        await open_library(
            i,
            self.drafts[key].get("saved_colors", {}),
            {
                "text_color": "Section heading text",
                "line_color": "Heading lines",
                "header_text_color": "Header image text",
                "footer_text_color": "Footer image text",
            }
            if key != "welcome_image" and not part
            else {(part or "header") + "_text_color": (part or "Welcome title").title() + " text"},
            commit,
            allowed=allowed,
            draft=True,
        )

    async def show(self, interaction, page="edit", notice=None):
        from .palette_editor import load_palettes

        notice = take_notice(self, notice)
        self.generation += 1
        if self.preview_origin is not None:
            closed = discord.ui.LayoutView(timeout=180)
            closed.add_item(
                discord.ui.TextDisplay(
                    notice or "Preview closed. Continue editing in the Command Center."
                )
            )
            manager = self.preview_origin.panel_manager
            entry = manager.entries.get(self.guild_id) if manager is not None else None
            jump = getattr(getattr(entry, "message", None), "jump_url", None)
            if isinstance(jump, str):
                closed.add_item(
                    discord.ui.ActionRow(discord.ui.Button(label="Open Command Center", url=jump))
                )
            await interaction.edit_original_response(
                content=None,
                embeds=[],
                view=closed,
                attachments=[],
                allowed_mentions=discord.AllowedMentions.none(),
            )
            return
        self.palettes = (
            await load_palettes(interaction)
            if page in {"header_image", "footer_image", "finish"}
            else {}
        )
        view = Editor(self, page, notice)
        attachments = (
            strip_files(view.strip_menu, "silver_neon")
            if view.strip_menu
            else category_files([view.category_title], "silver_neon")
        )
        if page == "edit":
            from ky_bot.design.menu_introductions import introduce_files

            introduce_files(attachments, "menu_appearance")
        try:
            self.command_center = menu_parent(self.command_center, interaction)
            await display_menu(interaction, view, attachments, self.command_center)
        finally:
            for attachment in attachments:
                attachment.close()

    async def preview(self, interaction, key=None):
        if self.command_center is not None and self.command_center.panel_manager:
            # A private preview owns its own draft and navigation context. The
            # shared editor remains active and cannot be edited by its callbacks.
            preview = copy.copy(self)
            preview.preview_origin = self.command_center
            preview.command_center = None
            preview.lock = asyncio.Lock()
            preview.selected = list(self.selected)
            preview.drafts = copy.deepcopy(self.drafts)
            preview.profiles = copy.deepcopy(self.profiles)
            await preview.preview(interaction, key)
            return
        key = key or self.preview_key or self.selected[0]
        self.preview_key = key
        profile = self.drafts[key]
        uploads = []
        if key == "askdm":
            from ky_bot.askdm.views import PublicPanel
            from ky_bot.askdm.views import uploads as ask_uploads
            from ky_bot.design.collection import COLOURS

            sample = PublicPanel(self.bot.get_cog("AskDM"))
            sample.panel.accent_colour = int(COLOURS[profile["style"]][1:], 16)
            uploads = await asyncio.to_thread(ask_uploads, profile, sample)
        elif key == "settings:leveling":
            from ky_bot.leveling.menu import Menu, Session, artwork

            session = Session(self.bot.get_cog("Leveling"), interaction)
            session.config = (await session.cog.store.config(self.guild_id))[1]
            session.design = profile
            sample = Menu(session)
            uploads = await asyncio.to_thread(artwork, profile)
        elif key.startswith("settings:") and key.removeprefix("settings:") not in AUTOMATION_KEYS:
            from ky_bot.admin_functions.settings_view import SettingsView, settings_files

            section = key.split(":")[1]
            sample = SettingsView(self.owner, self.guild_id, self.service)
            sample.settings = await self.service.repository.get(self.guild_id)
            sample.guild, sample.design = self.guild, profile
            sample.show_section(section)
            uploads = await asyncio.to_thread(settings_files, section, profile)
        elif key.removeprefix("settings:") in AUTOMATION_KEYS:
            automation = key.removeprefix("settings:")
            if automation == "autoreact":
                from ky_bot.admin_functions.autoreact.command import Menu, Session, artwork

                cog = self.bot.get_cog("AutoReact")
            elif automation == "autothread":
                from ky_bot.admin_functions.autothread.command import Menu, Session, artwork

                cog = self.bot.get_cog("AutoThread")
            else:
                from ky_bot.admin_functions.autodelete.command import Menu, Session, artwork

                cog = self.bot.get_cog("AutoDelete")
            session = Session(cog, interaction)
            session.design = profile
            sample = Menu(session)
            uploads = await asyncio.to_thread(artwork, profile)
        elif key == "welcome_image":
            image = await self.service.render_welcome_card(interaction.user, design=profile)
            sample = discord.ui.LayoutView()
            sample.add_item(
                discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://welcome_draft.png"))
            )
            uploads = [discord.File(io.BytesIO(image), filename="welcome_draft.png")]
        else:
            from ky_bot.checklists.artwork import board_artwork

            service = self.bot.checklists
            boards = [b for b in service.store.boards() if b["guild"] == self.guild_id]
            board = (
                service.store.board(int(key.split(":")[1]))
                if ":" in key
                else boards[0]
                if boards
                else None
            )
            if ":" in key and (board is None or board["guild"] != self.guild_id):
                raise ValueError("That checklist no longer exists in this server.")
            if board is None:
                # Read-only example data; no board is created in the server or database.
                from types import SimpleNamespace

                board = dict(
                    channel=0, guild=self.guild_id, name="ADMIN CHECKLIST", page=0, task_view="open"
                )
                store = SimpleNamespace(tasks=lambda _: [], categories=lambda _: [])
                service = SimpleNamespace(store=store)
            else:
                # One real example task keeps preview controls within Discord's 40-item limit.
                from types import SimpleNamespace

                tasks = service.store.tasks(board["channel"])[:1]
                categories = service.store.categories(board["channel"])
                if tasks:
                    categories = [c for c in categories if c["id"] == tasks[0]["category_id"]]
                else:
                    categories = categories[:1]
                service = SimpleNamespace(
                    store=SimpleNamespace(tasks=lambda _: tasks, categories=lambda _: categories)
                )
                board = dict(board, page=0, task_view="open")
            board = board_with_profile(board, profile)
            sample = BoardView(service, board)
            artwork = await asyncio.to_thread(
                board_artwork,
                board,
                service.store.categories(board["channel"]),
                service.store.tasks(board["channel"]),
            )
            uploads = [
                discord.File(io.BytesIO(data), filename=name) for name, data in artwork.items()
            ]
        # Sample controls never retain active callbacks or clickable links.
        for child in sample.walk_children():
            if hasattr(child, "disabled"):
                child.disabled = True
            if isinstance(child, discord.ui.Button) and child.url:
                child.url = None
                child.style = discord.ButtonStyle.secondary
        self.generation += 1
        view = Editor(self, "preview", sample=sample)
        try:
            await interaction.edit_original_response(
                content=None,
                embeds=[],
                view=view,
                attachments=uploads,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        finally:
            for upload in uploads:
                upload.close()
            sample.stop()

    async def apply(self, interaction):
        validate_scope(self.selected)
        if not self.selected:
            raise ValueError("Select at least one menu.")
        # Render all selected drafts before writing anything; font/image errors stay in draft.
        for key in self.selected:
            from ky_bot.design.menu_design import render_menu

            if key == "welcome_image":
                await self.service.render_welcome_card(interaction.user, design=self.drafts[key])
            else:
                await asyncio.to_thread(render_menu, self.drafts[key], "PREVIEW")
        profiles = copy.deepcopy(self.profiles)
        if "checklist" in self.selected:
            profiles = {
                key: value
                for key, value in profiles.items()
                if not key.startswith("checklist:") or key in self.selected
            }
        for key in self.selected:
            profiles[key] = copy.deepcopy(self.drafts[key])
        self.revision = await self.service.repository.apply_designs(
            self.guild_id, profiles, self.revision
        )
        self.profiles = profiles
        # Only existing board messages are refreshed. No new checklist or automation rule.
        checklists = getattr(self.bot, "checklists", None)
        if checklists:
            for board in checklists.store.boards():
                if board["guild"] == self.guild_id and (
                    "checklist" in self.selected or f"checklist:{board['channel']}" in self.selected
                ):
                    style = profile_for(profiles, f"checklist:{board['channel']}")["style"]
                    checklists.store.update_board(board["channel"], style=style, dirty=1)
            checklists.wakeup.set()
        ask_notice = ""
        if "askdm" in self.selected:
            ask = self.bot.get_cog("AskDM")
            if ask:
                try:
                    await ask.refresh_design(self.guild)
                except (discord.HTTPException, ValueError):
                    ask_notice = (
                        " Ask to DM/FR artwork is saved; refresh its member "
                        "panel after restoring channel access."
                    )
        await self.show(
            interaction,
            notice=(
                "Design applied. Existing checklists refresh automatically; "
                "private menus use it when reopened or refreshed." + ask_notice
            ),
        )


class AppearanceModal(discord.ui.Modal):
    def __init__(self, session, upload=None, *, formatting=False, part=None, page="edit"):
        super().__init__(title="Upload design image" if upload else "Edit appearance")
        self.session, self.generation, self.upload_key = session, session.generation, upload
        profile = session.drafts[session.selected[0]]
        self.return_page = page
        self.fields = {}
        if upload:
            self.upload = discord.ui.FileUpload(max_values=1, required=True)
            self.add_item(
                discord.ui.Label(text="Choose an image (up to 8 MB)", component=self.upload)
            )
        else:
            welcome = session.selected == ["welcome_image"]
            specs = (
                [
                    ("title", "Welcome title", profile["title"] or "", 48),
                    ("dim", "Background darkening (0–80)", str(profile["dim"]), 2),
                ]
                if welcome
                else [
                    (
                        "title",
                        "Header title (blank keeps each menu's title)",
                        profile["title"] or "",
                        48,
                    ),
                    ("height", "Header height (240–800 pixels)", str(profile["height"]), 3),
                    (
                        "footer_text",
                        "Footer image text (blank uses icon)",
                        profile["footer_text"],
                        80,
                    ),
                ]
            )
            if formatting:
                specs = [
                    (
                        "text_color",
                        "Default text hex (blank uses preset)",
                        profile.get("text_color") or "",
                        7,
                    ),
                    (
                        "header_text_color",
                        "Header text hex (blank uses default)",
                        profile.get("header_text_color") or "",
                        7,
                    ),
                    (
                        "footer_text_color",
                        "Footer text hex (blank uses default)",
                        profile.get("footer_text_color") or "",
                        7,
                    ),
                ]
            if formatting:
                specs.append(
                    (
                        "line_color",
                        "Heading line hex (blank follows text)",
                        profile.get("line_color") or "",
                        7,
                    )
                )
            if welcome and not formatting:
                specs.append(
                    (
                        "header_text_color",
                        "Metallic title hex (blank uses preset)",
                        profile.get("header_text_color") or "",
                        7,
                    )
                )
            if part:
                keys = {"title", "height", "dim"} if part == "header" else {"footer_text"}
                specs = [spec for spec in specs if spec[0] in keys]
                specs.append(
                    (
                        part + "_text_color",
                        "Metallic text hex (blank uses preset)",
                        profile.get(part + "_text_color") or "",
                        7,
                    )
                )
            for key, label, value, limit in specs:
                from .controls import color_field_label

                field = discord.ui.TextInput(
                    label=color_field_label(key, label),
                    default=value,
                    required=key in ("height", "dim"),
                    max_length=limit,
                )
                self.fields[key] = field
                self.add_item(field)

    async def on_submit(self, interaction):
        s = self.session
        async with s.lock:
            if not await s.allowed(interaction, self.generation):
                return
            await interaction.response.defer()
            if self.upload_key:
                attachment = self.upload.values[0]
                if attachment.size > 8 * 1024 * 1024:
                    raise ValueError("Use an image under 8 MB.")
                encoded = await asyncio.to_thread(
                    normalized_upload,
                    await attachment.read(),
                    icon=self.upload_key == "footer_icon",
                )
                s.change(**{self.upload_key: encoded})
                if self.upload_key == "footer_icon":
                    s.change(footer_text="")
            else:
                values = {key: str(field).strip() for key, field in self.fields.items()}
                for key, low, high in (("height", 240, 800), ("dim", 0, 80)):
                    if key in values:
                        try:
                            values[key] = int(values[key])
                        except ValueError:
                            raise ValueError(f"Enter a number from {low} to {high}.") from None
                        if not low <= values[key] <= high:
                            raise ValueError(f"Enter a number from {low} to {high}.")
                if any(any(ord(c) < 32 for c in v) for v in values.values() if isinstance(v, str)):
                    raise ValueError("Use single-line text.")
                if any(
                    key in values
                    for key in (
                        "text_color",
                        "header_text_color",
                        "footer_text_color",
                        "line_color",
                    )
                ):
                    from ky_bot.design.text_colour import text_colour

                    for key in (
                        "text_color",
                        "header_text_color",
                        "footer_text_color",
                        "line_color",
                    ):
                        if key in values:
                            values[key] = text_colour(values[key])
                if "title" in values:
                    values["title"] = values["title"] or None
                from .color_review import preview_hex

                async def save(event):
                    async with s.lock:
                        if not await s.allowed(event, self.generation):
                            return
                        await event.response.defer()
                        s.change(**values)
                        await s.show(event, self.return_page)

                if await preview_hex(interaction, values, save):
                    return
                s.change(**values)
            await s.show(interaction, self.return_page)

    async def on_error(self, interaction, error):
        await editor_error(interaction, error)


async def editor_error(interaction, error):
    if isinstance(error, ValueError):
        if interaction.response.is_done():
            await interaction.followup.send(str(error), ephemeral=True)
        else:
            await interaction.response.send_message(str(error), ephemeral=True)
    else:
        await report_error(interaction, error)


class Editor(discord.ui.LayoutView):
    def __init__(self, session, page="edit", notice=None, sample=None):
        super().__init__(timeout=600)
        self.session, self.generation = session, session.generation
        self.strip_menu = "design:" + page if page in FORMAT_GROUPS and not sample else None
        s = session
        if sample:
            # Preview approval controls replace the sample's bottom navigation.
            for container in sample.children:
                if isinstance(container, discord.ui.Container):
                    for child in list(container.children):
                        # Drafts use this editor's approval controls and timeout,
                        # rather than the live menu's autosave/session notice.
                        if isinstance(child, discord.ui.TextDisplay) and child.content.startswith(
                            "-# Private admin controls"
                        ):
                            container.remove_item(child)
                            continue
                        if isinstance(child, discord.ui.ActionRow) and all(
                            isinstance(button, discord.ui.Button)
                            and button.label in ("Back", "Refresh", "Close", "Preview")
                            for button in child.children
                        ):
                            container.remove_item(child)
                            continue
                        if (
                            isinstance(child, discord.ui.Section)
                            and isinstance(child.accessory, discord.ui.Button)
                            and child.accessory.label in ("Back", "Close")
                        ):
                            container.remove_item(child)
            for item in list(sample.children):
                sample.remove_item(item)
                self.add_item(item)
        panel = discord.ui.Container(accent_colour=0xD6E2F3)
        self.category_title = {"targets": "SELECT MENUS", "finish": "DESIGN"}.get(
            page, "MENU APPEARANCE"
        )
        if sample:
            # These are bottom approval controls, not a category of sample settings.
            panel.add_item(discord.ui.TextDisplay("**DESIGN PREVIEW**"))
        elif not self.strip_menu:
            add_strip(panel, self.category_title)
        if notice:
            panel.add_item(discord.ui.TextDisplay(notice))
        if page == "edit":
            panel.add_item(
                discord.ui.TextDisplay(
                    "Choose the menus to update, set images/text/colors, "
                    "then Preview and Apply design to save."
                )
            )

        def row(title, description, label, action, *, disabled=False, private=False):
            button = discord.ui.Button(label=label, disabled=disabled)

            async def click(i):
                async with s.lock:
                    if not await s.allowed(i, self.generation):
                        return
                    if isinstance(action, tuple):
                        await i.response.send_modal(
                            AppearanceModal(
                                s,
                                action[0],
                                formatting=len(action) > 1,
                                part=page.removesuffix("_image")
                                if page in {"header_image", "footer_image"} and action[0] is None
                                else None,
                                page=page,
                            )
                        )
                    else:
                        if (
                            private
                            and s.command_center is not None
                            and s.command_center.panel_manager
                        ):
                            await i.response.defer(ephemeral=True, thinking=True)
                        else:
                            await i.response.defer()
                        await action(i)

            button.callback = click
            panel.add_item(discord.ui.Section(f"**{title}**\n-# {description}", accessory=button))

        async def edit(i):
            await s.show(i)

        async def preview_current(i):
            await s.preview(i, s.selected[0])

        if page == "preview":
            group = s.selected.index(s.preview_key) // 24
            preview_keys = s.selected[group * 24 : (group + 1) * 24]
            selector = discord.ui.Select(
                placeholder="Preview another selected menu",
                options=[
                    discord.SelectOption(
                        label=s.targets[key][:100], value=key, default=key == s.preview_key
                    )
                    for key in preview_keys
                ],
            )
            if len(s.selected) > 24:
                selector.append_option(
                    discord.SelectOption(label="Next preview group", value="__next")
                )

            async def change_preview(i):
                async with s.lock:
                    if not await s.allowed(i, self.generation):
                        return
                    await i.response.defer()
                    key = selector.values[0]
                    if key == "__next":
                        key = s.selected[((group + 1) * 24) % len(s.selected)]
                    await s.preview(i, key)

            selector.callback = change_preview
            panel.add_item(discord.ui.ActionRow(selector))
            row(
                "APPLY DESIGN", "Save all selected drafts for this server.", "Apply design", s.apply
            )
            row("BACK TO EDITING", "Keep the draft without applying it.", "Back to editing", edit)
        elif page in ("targets", "finish"):
            if page == "targets":
                entries = list(s.targets.items())
                s.page = min(s.page, max(0, (len(entries) - 1) // 25))
                batch = entries[s.page * 25 : (s.page + 1) * 25]
                selector = discord.ui.Select(
                    min_values=0,
                    max_values=len(batch),
                    placeholder="Choose checklists OR other menus",
                    options=[
                        discord.SelectOption(
                            label=label[:100], value=key, default=key in s.selected
                        )
                        for key, label in batch
                    ],
                )

                async def chosen(i):
                    async with s.lock:
                        if not await s.allowed(i, self.generation):
                            return
                        await i.response.defer()
                        keys = {key for key, _ in batch}
                        values = [key for key in s.selected if key not in keys] + selector.values
                        added = set(selector.values) - set(s.selected)
                        new_checklists = any(checklist_target(key) for key in added)
                        new_menus = any(not checklist_target(key) for key in added)
                        # Switching scope also clears selections hidden on other pages.
                        if new_checklists and not new_menus:
                            values = [key for key in values if checklist_target(key)]
                        elif new_menus and not new_checklists:
                            values = [key for key in values if not checklist_target(key)]
                        await s.select(values)
                        await s.show(i, "targets")

                selector.callback = chosen
                panel.add_item(discord.ui.ActionRow(selector))
                for delta, label in ((-1, "Previous"), (1, "Next")):

                    async def turn(i, delta=delta):
                        s.page += delta
                        await s.show(i, "targets")

                    row(
                        label.upper(),
                        "Menu selection pages.",
                        label,
                        turn,
                        disabled=s.page == 0 if delta < 0 else (s.page + 1) * 25 >= len(entries),
                    )
            else:
                from .palette_editor import CREATE_PALETTE, named_palettes

                saved = named_palettes(getattr(s, "palettes", {}))
                finish = discord.ui.Select(
                    placeholder="Choose metallic colors",
                    options=[
                        discord.SelectOption(label=label, value=key)
                        for key, label in FINISHES.items()
                    ]
                    + [entry[0] for entry in saved.values()]
                    + [CREATE_PALETTE],
                )

                async def choose(i):
                    if finish.values[0] == CREATE_PALETTE.value:
                        return await custom(i, "header")
                    async with s.lock:
                        if not await s.allowed(i, self.generation):
                            return
                        await i.response.defer()
                        selected = finish.values[0]
                        named = saved.get(selected)
                        palette = named[1] if named else None
                        s.change(
                            **({"style": selected} if named is None else {}),
                            header_palette=palette,
                            footer_palette=palette if s.selected != ["welcome_image"] else None,
                            header_finish=None,
                            footer_finish=None,
                        )
                        await s.show(i)

                finish.callback = choose
                panel.add_item(discord.ui.ActionRow(finish))
            if page == "finish":
                for part in (
                    ("header",) if s.selected == ["welcome_image"] else ("header", "footer")
                ):

                    async def custom(i, part=part):
                        from .menu_design import render_menu
                        from .palette_editor import PaletteModal, palette_defaults

                        generation = self.generation
                        if not await s.allowed(i, generation):
                            return
                        profile = copy.deepcopy(s.drafts[s.selected[0]])

                        def render(palette):
                            draft = dict(profile, **{part + "_palette": palette})
                            pair = render_menu(draft, "CUSTOM COLOR PREVIEW")
                            return [
                                ("palette_" + part + ".png", pair[0 if part == "header" else 1])
                            ]

                        async def allowed(i):
                            return await s.allowed(i, generation)

                        async def commit(i, palette):
                            await i.response.defer()
                            s.change(**{part + "_palette": palette})
                            await s.show(
                                i, notice="Colors added to draft. Preview and Apply to save."
                            )

                        await i.response.send_modal(
                            PaletteModal(
                                palette_defaults(profile, part),
                                render,
                                commit,
                                allowed,
                                title="Choose " + part + " colors",
                                save_label="Use in draft",
                            )
                        )

                    async def launch(i, part=part, custom=custom):
                        await custom(i, part)

                    # This control launches a modal directly, before any defer.
                    control = discord.ui.Button(label="Custom colors")
                    control.callback = launch
                    panel.add_item(
                        discord.ui.Section(
                            "**CUSTOM "
                            + part.upper()
                            + " COLORS**\nBase, highlights, shadows and iridescence.",
                            accessory=control,
                        )
                    )
            if page == "finish":
                row(
                    "PRIVATE PREVIEW",
                    "Review the complete layout before applying the draft.",
                    "Preview",
                    preview_current,
                    disabled=not s.selected,
                    private=True,
                )
            row("RETURN TO EDITING", "Keep selected options.", "Back", edit)
        elif page in {"header_image", "footer_image", "text_colors"}:
            part = page.removesuffix("_image")
            current = s.drafts[s.selected[0]]
            if page != "text_colors":
                row(
                    "IMAGE SOURCE",
                    "Your uploaded image" if current[part + "_background"] else "KY BOT artwork",
                    "Upload image",
                    (part + "_background",),
                )
                panel.add_item(
                    discord.ui.TextDisplay("**IMAGE COLORS**\nChoose a KY BOT artwork preset.")
                )
                from .palette_editor import CREATE_PALETTE, named_palettes

                saved = named_palettes(getattr(s, "palettes", {}), current.get(part + "_palette"))
                picker = discord.ui.Select(
                    placeholder="Choose image colors",
                    options=[
                        discord.SelectOption(
                            label=label,
                            value=key,
                            default=key == (current.get(part + "_finish") or current["style"])
                            and not current.get(part + "_palette"),
                        )
                        for key, label in FINISHES.items()
                    ]
                    + [entry[0] for entry in saved.values()]
                    + [CREATE_PALETTE],
                )

                async def choose_image(i):
                    if picker.values[0] == CREATE_PALETTE.value:
                        return await custom(i)
                    async with s.lock:
                        if not await s.allowed(i, self.generation):
                            return
                        await i.response.defer()
                        named = saved.get(picker.values[0])
                        s.change(
                            **{
                                part + "_finish": current.get(part + "_finish")
                                if named
                                else picker.values[0],
                                part + "_palette": named[1] if named else None,
                                part + "_background": None,
                            }
                        )
                        await s.show(i, page)

                picker.callback = choose_image
                panel.add_item(discord.ui.ActionRow(picker))

                async def custom(i):
                    from .menu_design import render_menu
                    from .palette_editor import PaletteModal, palette_defaults

                    generation = self.generation
                    if not await s.allowed(i, generation):
                        return
                    snapshot = copy.deepcopy(current)

                    def render(palette):
                        pair = render_menu(
                            dict(
                                snapshot, **{part + "_palette": palette, part + "_background": None}
                            ),
                            "COLOR PREVIEW",
                        )
                        return [("palette_" + part + ".png", pair[0 if part == "header" else 1])]

                    async def allowed(event):
                        return await s.allowed(event, generation)

                    async def commit(event, palette):
                        await event.response.defer()
                        s.change(**{part + "_palette": palette, part + "_background": None})
                        await s.show(event, page)

                    await i.response.send_modal(
                        PaletteModal(
                            palette_defaults(current, part),
                            render,
                            commit,
                            allowed,
                            save_label="Use in draft",
                        )
                    )

                control = discord.ui.Button(label="Custom colors")
                control.callback = custom
                panel.add_item(
                    discord.ui.Section(
                        "**CUSTOM IMAGE COLORS**\nPreview the metallic colors before saving.",
                        accessory=control,
                    )
                )
                row(
                    "IMAGE TEXT & COLORS",
                    "Edit metallic lettering on this image, including uploads.",
                    "Edit text & colors",
                    (None,),
                )
                if part == "footer":
                    row(
                        "FOOTER ICON",
                        "Upload an icon to use when footer text is blank.",
                        "Upload",
                        ("footer_icon",),
                    )

                async def reset_image(i):
                    s.change(
                        **{
                            part + "_background": None,
                            part + "_palette": None,
                            part + "_finish": None,
                        }
                    )
                    await s.show(i, page)

                row("RESET IMAGE", "Restore this image's default artwork.", "Restore", reset_image)
            else:
                row(
                    "TEXT & LINE COLORS",
                    "Set metallic heading colors and the lines beside them.",
                    "Edit colors",
                    (None, "formatting"),
                )

                panel.add_item(
                    discord.ui.TextDisplay(
                        "**HEADING FINISH**\nChoose a metallic finish for section text."
                    )
                )
                finish_picker = discord.ui.Select(
                    placeholder="Choose a heading finish",
                    options=[
                        discord.SelectOption(
                            label=label,
                            value=key,
                            default=current["style"] == key and not current.get("text_color"),
                        )
                        for key, label in FINISHES.items()
                    ],
                )

                async def heading_finish(i):
                    async with s.lock:
                        if not await s.allowed(i, self.generation):
                            return
                        await i.response.defer()
                        for target in s.selected:
                            draft = s.drafts[target]
                            # Choosing a text finish must preserve both image designs.
                            for image in ("header", "footer"):
                                draft[image + "_finish"] = (
                                    draft.get(image + "_finish") or draft["style"]
                                )
                                draft[image + "_text_color"] = draft.get(
                                    image + "_text_color"
                                ) or draft.get("text_color")
                        s.change(style=finish_picker.values[0], text_color=None)
                        await s.show(i, page)

                finish_picker.callback = heading_finish
                panel.add_item(discord.ui.ActionRow(finish_picker))
            row(
                "SAVED CUSTOM COLORS",
                "Use named colors shared across this server.",
                "Saved colors",
                lambda i: s.open_saved_colors(i, part=part if page != "text_colors" else None),
                disabled=len(s.selected) != 1,
            )
            row(
                "PRIVATE PREVIEW",
                "Review the complete layout before applying the draft.",
                "Preview",
                preview_current,
                private=True,
            )
            row(
                "RETURN TO EDITING",
                "Keep this draft and return to the design options.",
                "Back",
                edit,
            )
        else:
            names = (", ".join(s.targets[key] for key in s.selected) or "None selected")[:1000]

            async def targets(i):
                await s.show(i, "targets")

            row("SELECT MENUS", safe(names), "Choose", targets)
            active = bool(s.selected)
            welcome = s.selected == ["welcome_image"]
            current = s.drafts[s.selected[0]] if active else default_profile("settings:overview")

            async def finish(i):
                await s.show(i, "finish")

            if welcome:
                row(
                    "HEADER IMAGE",
                    "Choose the background image for the welcome card.",
                    "Upload image",
                    ("header_background",),
                )
                row(
                    "IMAGE TEXT & COLORS",
                    "Edit the card title, darkening and metallic text color.",
                    "Edit text & colors",
                    (None,),
                )
                row("IMAGE COLORS", FINISHES[current["style"]], "Choose", finish)
                row(
                    "SAVED CUSTOM COLORS",
                    "Use named colors shared across this server.",
                    "Saved colors",
                    s.open_saved_colors,
                )
            else:
                for part in ("header", "footer"):

                    async def open_image(i, part=part):
                        await s.show(i, part + "_image")

                    row(
                        part.upper() + " IMAGE",
                        "Source, artwork colors and metallic lettering.",
                        "Edit " + part,
                        open_image,
                        disabled=not active,
                    )

                async def text_colors(i):
                    await s.show(i, "text_colors")

                row(
                    "TEXT & COLORS",
                    "Section headings, line colors and shared saved colors.",
                    "Edit text & colors",
                    text_colors,
                    disabled=not active,
                )

                async def frame(i):
                    s.change(framed=not s.drafts[s.selected[0]]["framed"])
                    await s.show(i)

                row(
                    "FRAME",
                    "On" if current["framed"] else "Off",
                    "Turn on / off",
                    frame,
                    disabled=not active,
                )

            async def reset(i):
                for key in s.selected:
                    colors = dict(s.drafts[key].get("saved_colors", {}))
                    s.drafts[key] = default_profile(key) | {"saved_colors": colors}
                await s.show(
                    i, notice="Default artwork restored in this draft. Preview to approve."
                )

            row(
                "RESTORE DEFAULTS",
                "Changes stay in draft until approved.",
                "Restore",
                reset,
                disabled=not active,
            )

            async def preview(i):
                await s.preview(i, s.selected[0])

            row(
                "PREVIEW",
                "Private sample; its example buttons are disabled.",
                "Preview",
                preview,
                disabled=not active,
                private=True,
            )

        async def cancel(i):
            from ky_bot.admin_functions.settings_view import SettingsView

            if s.preview_origin is not None:
                await s.show(i, notice="Preview closed. Continue editing in the Command Center.")
                self.stop()
                return
            parent = menu_parent(s.command_center, i)
            cog = s.bot.get_cog("CustomEmbeds")
            if cog is not None:
                from ky_bot.custom_embeds.views import Library, editor_display

                await editor_display(
                    i,
                    Library(
                        cog, s.owner, s.guild_id, await cog.store.listing(s.guild_id), parent=parent
                    ),
                )
                self.stop()
                return
            menu = SettingsView(s.owner, s.guild_id, s.service)
            await menu.refresh(i)
            self.stop()

        if s.command_center is not None and page == "edit":
            row(
                "MANAGE EMBEDS",
                "Return to Manage Embeds; unapplied changes are discarded.",
                "Back",
                cancel,
            )
        else:
            row("CANCEL", "Discard this draft and return to server settings.", "Cancel", cancel)
        # Keep navigation as ordinary buttons, reserving section rows for settings.
        navigation = []
        for item in list(panel.children):
            if isinstance(item, discord.ui.Section) and item.accessory.label in (
                ("Apply design", "Back to editing", "Cancel") if sample else ("Cancel",)
            ):
                panel.remove_item(item)
                navigation.append(item.accessory)
        if navigation:
            panel.add_item(discord.ui.ActionRow(*navigation))
        if self.strip_menu:
            group_sections(panel, self.strip_menu)
        if page in {"header_image", "footer_image", "text_colors", "finish"}:
            from .color_review import swatch_row

            panel.add_item(swatch_row())
        section_dividers(panel)
        # Notices (including the post-apply confirmation) need a component too.
        # Sacrifice only decorative rules, never draft data or working controls.
        if not sample:
            for child in reversed(panel.children):
                if panel._total_count <= 40:
                    break
                if isinstance(child, discord.ui.Separator) and not navigation_divider(panel, child):
                    panel.remove_item(child)
            if panel._total_count > 40:
                raise ValueError("Design editor exceeds Discord's component limit.")
        if sample and self.total_children_count + panel._total_count > 40:
            # Keep every preview action while dropping redundant labels and empty rules.
            # The artwork already identifies the menu, and navigation has been removed above.
            for child in list(panel.children):
                if isinstance(child, discord.ui.TextDisplay) or (
                    isinstance(child, discord.ui.Separator) and not navigation_divider(panel, child)
                ):
                    panel.remove_item(child)
            for sample_panel in self.children:
                if isinstance(sample_panel, discord.ui.Container):
                    while sample_panel.children and isinstance(
                        sample_panel.children[-1], discord.ui.Separator
                    ):
                        sample_panel.remove_item(sample_panel.children[-1])
            # A footer gallery can follow a now-orphaned rule, so trimming only
            # trailing rules no longer suffices after navigation moves above it.
            for sample_panel in self.children:
                if isinstance(sample_panel, discord.ui.Container):
                    for child in reversed(sample_panel.children):
                        if self.total_children_count + panel._total_count - 1 <= 40:
                            break
                        if isinstance(child, discord.ui.Separator) and not navigation_divider(
                            sample_panel, child
                        ):
                            sample_panel.remove_item(child)
            destination = self.children[-1]
            # Larger Command Center previews keep every inline action and both
            # artwork banners; omit only redundant category strips if necessary.
            for sample_panel in self.children:
                if isinstance(sample_panel, discord.ui.Container):
                    for child in reversed(sample_panel.children):
                        if self.total_children_count + panel._total_count - 1 <= 40:
                            break
                        if isinstance(child, discord.ui.MediaGallery) and any(
                            "attachment://ky_strip_" in item.media.url for item in child.items
                        ):
                            sample_panel.remove_item(child)
            if not isinstance(destination, discord.ui.Container):
                raise ValueError("Preview exceeds Discord's component limit.")
            for item in list(panel.children):
                panel.remove_item(item)
                destination.add_item(item)
        else:
            self.add_item(panel)

    async def interaction_check(self, interaction):
        return await self.session.allowed(interaction, self.generation)

    async def on_error(self, interaction, error, item):
        await editor_error(interaction, error)
