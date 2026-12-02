"""Private bug intake and the separately curated server issue panels."""

import asyncio
import io
import json
import logging
import os
import secrets

import discord
from discord import app_commands
from discord.ext import commands, tasks

from ky_bot.checklists.artwork import title_image
from ky_bot.design.menu_design import default_profile, render_menu
from ky_bot.errors import send_private
from ky_bot.views.media import NoAltMediaGalleryItem
from ky_bot.views.sections import section_dividers

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS bug_reports (id TEXT PRIMARY KEY, private_data TEXT NOT NULL, "
    "public_data TEXT)",
    "CREATE TABLE IF NOT EXISTS bug_developers (user_id TEXT PRIMARY KEY)",
    "CREATE TABLE IF NOT EXISTS bug_issue_panels (guild_id TEXT PRIMARY KEY, "
    "channel_id TEXT NOT NULL, message_id TEXT NOT NULL)",
)
STATUSES = ("New", "Investigating", "Fix in progress", "Resolved", "Duplicate")
log = logging.getLogger(__name__)


class BugReports(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.server_settings.repository.connection
        self.lock = asyncio.Lock()
        self.panel_lock = asyncio.Lock()
        self.owner = None
        self.updated = set()

    async def rows(self, query, parameters=()):
        async with self.db.execute(query, parameters) as cursor:
            return await cursor.fetchall()

    async def cog_load(self):
        for statement in SCHEMA:
            await self.db.execute(statement)
        view = discord.ui.View(timeout=None)
        view.add_item(self.report_button())
        view.add_item(self.browse_button())
        self.bot.add_view(view)
        self.report_view = view
        self.sync_panels.start()

    async def cog_unload(self):
        self.report_view.stop()
        self.sync_panels.cancel()

    async def owner_id(self):
        if self.owner is None:
            configured = os.getenv("KY_BUG_DEVELOPER_ID", "")
            if configured:
                self.owner = int(configured)
            else:
                app = await self.bot.application_info()
                self.owner = app.team.owner_id if app.team else app.owner.id
        return self.owner

    async def allowed(self, user):
        return user == await self.owner_id() or bool(
            await self.rows("SELECT user_id FROM bug_developers WHERE user_id=?", (str(user),))
        )

    async def developers(self):
        return [
            await self.owner_id(),
            *(int(row[0]) for row in await self.rows("SELECT user_id FROM bug_developers")),
        ]

    async def reports(self):
        rows = await self.rows("SELECT id, private_data, public_data FROM bug_reports")
        return sorted(
            (
                (key, json.loads(private), json.loads(public) if public else None)
                for key, private, public in rows
            ),
            key=lambda row: row[1]["created"],
            reverse=True,
        )

    async def active(self):
        rows = await self.rows(
            "SELECT id, public_data FROM bug_reports WHERE public_data IS NOT NULL"
        )
        return sorted(((key, json.loads(data)) for key, data in rows), key=lambda row: row[0])

    async def report(self, key):
        rows = await self.rows(
            "SELECT private_data, public_data FROM bug_reports WHERE id=?", (key,)
        )
        if not rows:
            raise ValueError("Report not found.")
        private, public = rows[0]
        return json.loads(private), json.loads(public) if public else None

    async def update(self, key, private, public):
        if private["status"] in ("Resolved", "Duplicate"):
            public = None
        await self.db.execute(
            "UPDATE bug_reports SET private_data=?, public_data=? WHERE id=?",
            (json.dumps(private), json.dumps(public) if public else None, key),
        )
        self.updated.clear()

    def report_button(self):
        button = discord.ui.Button(label="Report a bug", custom_id="ky:report-bug")
        button.callback = self.open_report
        return button

    async def open_report(self, interaction):
        await interaction.response.send_modal(ReportForm(self))

    def browse_button(self):
        button = discord.ui.Button(label="View all issues", custom_id="ky:browse-issues")

        async def callback(interaction):
            await self.show_known(interaction, admin=False)

        button.callback = callback
        return button

    @app_commands.command(
        name="bug", description="Send a private bug report to KY BOT's developer."
    )
    async def bug(self, interaction: discord.Interaction):
        await self.open_report(interaction)

    async def notify(self, key):
        configured = os.getenv("KY_BUG_NOTIFICATION_CHANNEL_ID", "")
        if not configured.isdecimal() or not self.bot.settings.dashboard:
            return
        from ky_bot.confessions.command import destination

        try:
            channel = self.bot.get_channel(int(configured))
            if not isinstance(channel, discord.TextChannel):
                return
            destination(channel.guild, channel.id, private=True)
            view = discord.ui.View()
            view.add_item(
                discord.ui.Button(
                    label="Open in portal",
                    url=f"{self.bot.settings.dashboard.origin}/dashboard/developer/{key}",
                )
            )
            await channel.send(f"**NEW REPORT · {key}**", view=view)
        except (ValueError, discord.HTTPException):
            log.warning("Could not send private bug report notification")

    async def open_known(self, interaction, parent):
        await self.show_known(interaction, admin=True)
        if parent.panel_manager:
            await parent.panel_manager.reset(parent.guild_id)

    async def show_known(self, interaction, *, admin):
        await interaction.response.defer(ephemeral=True, thinking=True)
        view = KnownPanel(self, interaction.user.id, interaction.guild_id, admin=admin)
        uploads = await view.build(await self.active())
        try:
            await interaction.edit_original_response(view=view, attachments=uploads)
        finally:
            for upload in uploads:
                upload.close()

    async def publish_panel(self, guild, channel_id, *, refresh=False, issues=None):
        from ky_bot.confessions.command import destination

        async with self.panel_lock:
            rows = await self.rows(
                "SELECT channel_id, message_id FROM bug_issue_panels WHERE guild_id=?",
                (str(guild.id),),
            )
            if refresh and (not rows or int(rows[0][0]) != channel_id):
                return False
            channel = destination(guild, channel_id)
            issues = await self.active() if issues is None else issues
            view = KnownPanel(self)
            uploads = await view.build(issues)
            try:
                if rows and int(rows[0][0]) == channel_id:
                    try:
                        await channel.get_partial_message(int(rows[0][1])).edit(
                            view=view,
                            attachments=uploads,
                        )
                        return True
                    except discord.NotFound:
                        if refresh:
                            return False
                        for upload in uploads:
                            upload.close()
                        uploads = await view.build(issues)
                if refresh:
                    return False
                message = await channel.send(view=view, files=uploads)
                await self.db.execute(
                    "INSERT INTO bug_issue_panels VALUES (?,?,?) ON CONFLICT(guild_id) DO UPDATE "
                    "SET channel_id=excluded.channel_id,message_id=excluded.message_id",
                    (str(guild.id), str(channel_id), str(message.id)),
                )
                if rows and (old := guild.get_channel(int(rows[0][0]))):
                    try:
                        await old.get_partial_message(int(rows[0][1])).delete()
                    except discord.HTTPException:
                        log.warning("Could not remove previous Known Issues panel in %s", guild.id)
                return True
            finally:
                for upload in uploads:
                    upload.close()
                view.stop()

    @tasks.loop(minutes=1)
    async def sync_panels(self):
        await self.bot.wait_until_ready()
        issues = await self.active()
        stamp = json.dumps(issues, sort_keys=True)
        for guild_id, channel in await self.rows(
            "SELECT guild_id,channel_id FROM bug_issue_panels"
        ):
            key = (guild_id, channel, stamp)
            if key in self.updated or (guild := self.bot.get_guild(int(guild_id))) is None:
                continue
            try:
                await self.publish_panel(guild, int(channel), refresh=True, issues=issues)
            except (ValueError, discord.HTTPException):
                continue
            self.updated = {entry for entry in self.updated if entry[0] != guild_id}
            self.updated.add(key)


class ReportForm(discord.ui.Modal, title="Report a KY BOT bug"):
    summary = discord.ui.TextInput(label="Short summary", max_length=100)
    happened = discord.ui.TextInput(
        label="What happened?", style=discord.TextStyle.paragraph, max_length=1500
    )
    expected = discord.ui.TextInput(
        label="What did you expect?", style=discord.TextStyle.paragraph, max_length=1000
    )
    steps = discord.ui.TextInput(
        label="Steps to reproduce",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=1500,
    )

    def __init__(self, cog):
        super().__init__()
        self.cog = cog

    async def on_submit(self, interaction):
        values = {
            name: getattr(self, name).value.strip()
            for name in ("summary", "happened", "expected", "steps")
        }
        if not all(values[name] for name in ("summary", "happened", "expected")):
            return await send_private(
                interaction, "Fill in the summary, what happened and what you expected."
            )
        await interaction.response.defer(ephemeral=True, thinking=True)
        key = "KY-" + secrets.token_hex(5).upper()
        values.update(
            reporter=str(interaction.user.id),
            guild=str(interaction.guild_id or ""),
            created=interaction.id,
            status="New",
            notes=[],
            assignee="",
            duplicate="",
        )
        await self.cog.db.execute(
            "INSERT INTO bug_reports (id,private_data) VALUES (?,?)", (key, json.dumps(values))
        )
        await interaction.edit_original_response(content=f"**Report received · {key}**")
        await self.cog.notify(key)


class KnownPanel(discord.ui.LayoutView):
    def __init__(self, cog, owner=None, guild=None, *, admin=False):
        super().__init__(timeout=180 if owner else None)
        self.cog, self.owner, self.guild = cog, owner, guild
        self.admin = admin
        self.channel = None
        self.page = 0

    async def interaction_check(self, interaction):
        return self.owner is None or (
            interaction.user.id == self.owner
            and interaction.guild_id == self.guild
            and (not self.admin or interaction.permissions.administrator)
        )

    async def build(self, issues):
        self.clear_items()
        admin = self.admin
        title = "COMMAND CENTER 𖥸 KNOWN ISSUES" if admin else "KNOWN ISSUES"
        profile = default_profile("settings:overview") | {"_rotated_divider": admin}
        header, footer = await asyncio.to_thread(render_menu, profile, title)
        if admin:
            from ky_bot.design.menu_introductions import with_introduction

            header = await asyncio.to_thread(with_introduction, header, "known_issues")
        panel = discord.ui.Container(accent_colour=0xD6E2F3)
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://issues_header.png"))
        )
        uploads = [
            discord.File(io.BytesIO(header), filename="issues_header.png"),
            discord.File(io.BytesIO(footer), filename="issues_footer.png"),
        ]

        def strip(title, name):
            image = title_image(title, "silver_neon", layout="trailing")
            uploads.append(discord.File(io.BytesIO(image), filename=f"issues_{name}.png"))
            panel.add_item(
                discord.ui.MediaGallery(NoAltMediaGalleryItem(f"attachment://issues_{name}.png"))
            )

        if admin:
            strip("ACTIVE ISSUES", "active")
        page_size = 5
        page_count = max(1, (len(issues) + page_size - 1) // page_size)
        self.page = min(self.page, page_count - 1)
        for index, (key, issue) in enumerate(
            issues[self.page * page_size : (self.page + 1) * page_size]
        ):
            if index:
                panel.add_item(discord.ui.Separator())
            safe = discord.utils.escape_markdown
            text = (
                f"**{safe(issue['title'])}**\n-# {key} · {issue['status']}\n"
                f"{safe(issue['summary'])}"
            )
            if issue["workaround"]:
                text += "\n**Workaround:** " + safe(issue["workaround"])
            text = discord.utils.escape_mentions(text)
            if admin:
                view_issue = discord.ui.Button(label="View issue")

                async def details(interaction, description=text):
                    await send_private(interaction, description)

                view_issue.callback = details
                label = f"**{safe(issue['title'])}**\n-# {key} · {issue['status']}"
                panel.add_item(
                    discord.ui.Section(discord.utils.escape_mentions(label), accessory=view_issue)
                )
            else:
                panel.add_item(discord.ui.TextDisplay(text))
        if not issues:
            panel.add_item(discord.ui.TextDisplay("No active known issues."))
        if self.owner is not None:
            if page_count > 1:
                controls = discord.ui.ActionRow()
                for delta, label in ((-1, "Previous page"), (1, "Next page")):
                    item = discord.ui.Button(
                        label=label, disabled=not 0 <= self.page + delta < page_count
                    )

                    async def turn(interaction, change=delta):
                        await interaction.response.defer()
                        self.page += change
                        uploads = await self.build(await self.cog.active())
                        try:
                            await interaction.edit_original_response(view=self, attachments=uploads)
                        finally:
                            for upload in uploads:
                                upload.close()

                    item.callback = turn
                    controls.add_item(item)
                panel.add_item(controls)
        if admin:
            strip("CHANNEL & DELIVERY", "delivery")
            picker = discord.ui.ChannelSelect(
                placeholder="Select a destination channel",
                channel_types=[discord.ChannelType.text],
            )

            async def choose(interaction):
                self.channel = picker.values[0].id
                await interaction.response.defer()

            async def publish(interaction):
                if self.channel is None:
                    return await send_private(interaction, "Select a destination channel first.")
                await interaction.response.defer(ephemeral=True, thinking=True)
                try:
                    await self.cog.publish_panel(interaction.guild, self.channel)
                except (ValueError, discord.HTTPException) as error:
                    message = (
                        str(error)
                        if isinstance(error, ValueError)
                        else "Discord could not publish the panel."
                    )
                    return await interaction.edit_original_response(content=message)
                await interaction.edit_original_response(content="Known Issues panel published.")

            picker.callback = choose
            panel.add_item(discord.ui.ActionRow(picker))
            submit = discord.ui.Button(label="Publish to Server")
            submit.callback = publish
            panel.add_item(
                discord.ui.Section(
                    "**DESTINATION CHANNEL**\n-# Post the list of active known issues.",
                    accessory=submit,
                )
            )
            home = discord.ui.Button(label="Home")

            async def close(interaction):
                closed = discord.ui.LayoutView(timeout=1)
                closed.add_item(discord.ui.TextDisplay("Known Issues closed."))
                await interaction.response.edit_message(view=closed, attachments=[])
                self.stop()

            home.callback = close
            panel.add_item(
                discord.ui.Section(
                    "**COMMAND CENTER**\n-# Return to the main Command Center.", accessory=home
                )
            )
        else:
            row = discord.ui.ActionRow(self.cog.report_button())
            if self.owner is None and page_count > 1:
                row.add_item(self.cog.browse_button())
            panel.add_item(row)
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://issues_footer.png"))
        )
        section_dividers(panel)
        self.add_item(panel)
        return uploads


async def setup(bot):
    await bot.add_cog(BugReports(bot))
