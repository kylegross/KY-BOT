"""Invite contest persistence, scoring, and Discord leaderboard delivery."""

import asyncio
import base64
import io
import json
import logging
import time
import uuid
from collections import Counter
from datetime import UTC, datetime

import discord
from PIL import Image, ImageDraw

from ky_bot.design.collection import COLOURS, floral_background
from ky_bot.design.footers import centered_overlay, rectangular_frame
from ky_bot.design.headers import render_header
from ky_bot.design.menu_design import default_profile, render_menu
from ky_bot.design.metallic import tint, using_palette
from ky_bot.design.typography import UnsupportedCharacterError, font_file, text_mask
from ky_bot.design.unicode_text import fit_text
from ky_bot.views.media import NoAltMediaGalleryItem
from ky_bot.views.menu_strips import add_strip, category_files
from ky_bot.views.sections import section_dividers

STYLES = {
    "garden": "Follow the Leader",
    "podium": "Podium of Champions",
    "ladder": "Leader Ladder",
}
REGIONS = ("header", "standings", "winner", "footer")
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS invite_prize_claims (token TEXT PRIMARY KEY, "
    "guild_id TEXT NOT NULL, "
    "contest TEXT NOT NULL, prize TEXT NOT NULL, member TEXT NOT NULL, kind TEXT NOT NULL, "
    "state TEXT NOT NULL DEFAULT 'ready', role_id TEXT NOT NULL DEFAULT '', "
    "notified INTEGER NOT NULL DEFAULT 0, UNIQUE(contest,prize,member))",
    "CREATE TABLE IF NOT EXISTS invite_contests (guild_id TEXT PRIMARY KEY, token TEXT NOT NULL, "
    "starts BIGINT NOT NULL, ends BIGINT NOT NULL, config TEXT NOT NULL, "
    "post_channel TEXT, message_id TEXT, signature TEXT)",
    "CREATE TABLE IF NOT EXISTS invite_contest_joins (token TEXT NOT NULL, "
    "member_id TEXT NOT NULL, inviter_id TEXT NOT NULL, joined BIGINT NOT NULL, "
    "departed BIGINT, PRIMARY KEY(token,member_id))",
    "CREATE TABLE IF NOT EXISTS invite_contest_links (token TEXT NOT NULL, code TEXT NOT NULL, "
    "inviter_id TEXT NOT NULL, PRIMARY KEY(token,code))",
)
log = logging.getLogger(__name__)


def defaults():
    return dict(
        title="SERVER INVITE CONTEST",
        stay=True,
        channel=0,
        style="garden",
        accent="#D6E2F3",
        limit=10,
        art={},
        finishes={},
        framed=True,
        prizes=[],
    )


def contest_time(value):
    try:
        parsed = datetime.fromisoformat(value)
        if parsed.tzinfo is not None:
            raise ValueError
        return int(parsed.replace(tzinfo=UTC).timestamp())
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Enter a date and time in UTC, such as 2026-12-01 18:00.") from None


async def open_contest(interaction):
    from ky_bot.errors import send_private

    activity = interaction.client.get_cog("Activity")
    if activity is None or not interaction.permissions.administrator:
        return await send_private(interaction, "Invite contest settings are unavailable.")
    await interaction.response.defer(ephemeral=True, thinking=True)
    view = ContestSetup(interaction, activity.contests)
    header, footer = await asyncio.to_thread(render_menu, view.design, "SERVER INVITE CONTEST")
    from ky_bot.design.menu_introductions import with_introduction

    header = await asyncio.to_thread(with_introduction, header, "invite_contest")
    attachments = [
        discord.File(io.BytesIO(header), filename="contest_setup_header.png"),
        discord.File(io.BytesIO(footer), filename="contest_setup_footer.png"),
        *category_files(("CHANNEL & DELIVERY", "SETUP"), view.design["style"]),
    ]
    try:
        await interaction.edit_original_response(view=view, attachments=attachments)
    finally:
        for attachment in attachments:
            attachment.close()


class ContestSetup(discord.ui.LayoutView):
    def __init__(self, interaction, service):
        super().__init__(timeout=300)
        self.owner = interaction.user.id
        self.service = service
        self.channel_id = None
        self.design = default_profile("settings:members")
        panel = discord.ui.Container(accent_colour=int(COLOURS[self.design["style"]][1:], 16))
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://contest_setup_header.png"))
        )
        add_strip(panel, "CHANNEL & DELIVERY")
        panel.add_item(
            discord.ui.TextDisplay(
                "**LEADERBOARD CHANNEL**\n-# Choose where to publish the standings."
            )
        )
        self.selector = discord.ui.ChannelSelect(
            channel_types=[discord.ChannelType.text], placeholder="Leaderboard channel"
        )
        self.selector.callback = self.channel
        panel.add_item(discord.ui.ActionRow(self.selector))
        add_strip(panel, "SETUP")

        def row(text, label, callback):
            button = discord.ui.Button(label=label)
            button.callback = callback
            panel.add_item(discord.ui.Section(text, accessory=button))

        row(
            "**SCHEDULE**\n-# Set dates in UTC and choose whether members must stay to count.",
            "Set Schedule",
            self.schedule,
        )
        row(
            "**LEADERBOARD**\n-# Publish the standings or refresh the existing post.",
            "Publish or Refresh",
            self.publish,
        )
        row(
            "**CONTEST PRIZES**\n-# Assign separate rewards to each placement. Up to five prizes.",
            "Manage Prizes",
            self.prizes,
        )
        dashboard = interaction.client.settings.dashboard
        if dashboard:
            panel.add_item(
                discord.ui.Section(
                    "**DESIGN & PRIZES**\n-# Customize the leaderboard and contest rewards.",
                    accessory=discord.ui.Button(
                        label="Leaderboard Design & Prizes",
                        url=f"{dashboard.origin}/dashboard/manage/{interaction.guild_id}/invite-contest",
                    ),
                )
            )
        row("**INVITE CONTEST**\n-# Close these private settings.", "Close", self.close)
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://contest_setup_footer.png"))
        )
        section_dividers(panel)
        self.add_item(panel)

    async def interaction_check(self, interaction):
        return interaction.user.id == self.owner and interaction.permissions.administrator

    async def channel(self, interaction):
        self.channel_id = self.selector.values[0].id
        await interaction.response.defer()

    async def close(self, interaction):
        closed = discord.ui.LayoutView(timeout=1)
        closed.add_item(discord.ui.TextDisplay("Invite contest settings closed."))
        await interaction.response.edit_message(view=closed, attachments=[])
        closed.stop()
        self.stop()

    async def schedule(self, interaction):
        contest = await self.service.get(interaction.guild_id)
        await interaction.response.send_modal(ContestSchedule(self, contest))

    async def prizes(self, interaction):
        contest = await self.service.get(interaction.guild_id)
        if not contest:
            return await interaction.response.send_message(
                "Save the contest schedule first.", ephemeral=True
            )
        await interaction.response.edit_message(view=ContestPrizes(self, contest))

    async def publish(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            if not await self.service.get(interaction.guild_id):
                raise ValueError("Save the contest schedule first.")
            await self.service.publish(interaction.guild, force=True)
        except ValueError as error:
            await interaction.followup.send(str(error), ephemeral=True)
        except discord.HTTPException:
            await interaction.followup.send(
                "Discord could not publish the leaderboard.", ephemeral=True
            )
        else:
            await interaction.followup.send("Leaderboard updated.", ephemeral=True)


class ContestPrizes(discord.ui.LayoutView):
    """Native editor sharing the dashboard's placement and prize validation."""

    def __init__(self, setup, contest, selected=None):
        from ky_bot.dashboard.invite_contest import PRIZE_TYPES

        super().__init__(timeout=300)
        self.setup, self.contest, self.selected = setup, contest, selected
        prizes = contest["config"]["prizes"]
        current = next((p for p in prizes if p["id"] == selected), None)
        self.kind = current["kind"] if current else "role"
        self.place = current["place"] if current else 1
        panel = discord.ui.Container(accent_colour=0xBDC3CA)
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://contest_setup_header.png"))
        )
        panel.add_item(
            discord.ui.TextDisplay(
                "**CONTEST PRIZES**\nEach entry awards only its selected prize. "
                "Add another entry for the same placement to award multiple prizes. "
                "Role icons are separate from role names and colors.\n"
                + ("\n".join(prize_label(p) for p in prizes) or "No prizes configured.")
            )
        )
        options = [discord.SelectOption(label="Add prize", value="new", default=not current)]
        options.extend(
            discord.SelectOption(label=f"Prize {i + 1}", value=p["id"], default=p["id"] == selected)
            for i, p in enumerate(prizes)
        )
        self.entries = discord.ui.Select(placeholder="Choose a prize to edit", options=options)
        self.entries.callback = self.choose_entry
        self.types = discord.ui.Select(
            placeholder="Prize type",
            options=[
                discord.SelectOption(label=label, value=kind, default=kind == self.kind)
                for kind, label in PRIZE_TYPES.items()
            ],
        )
        self.types.callback = self.choose_type
        self.places = discord.ui.Select(
            placeholder="Placement",
            options=[
                discord.SelectOption(label=label, value=str(place), default=place == self.place)
                for place, label in {
                    1: "1st",
                    2: "2nd",
                    3: "3rd",
                    0: "All qualifying inviters",
                }.items()
            ],
        )
        self.places.callback = self.choose_place
        for selector in (self.entries, self.types, self.places):
            panel.add_item(discord.ui.ActionRow(selector))
        panel.add_item(discord.ui.Separator())
        actions = discord.ui.ActionRow()
        for label, callback in (
            ("Back", self.back),
            ("Save prize", self.save),
            ("Remove prize", self.remove),
            ("Award prizes", self.award),
        ):
            button = discord.ui.Button(label=label)
            button.callback = callback
            if label == "Remove prize":
                button.disabled = current is None
            actions.add_item(button)
        panel.add_item(actions)
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://contest_setup_footer.png"))
        )
        self.add_item(panel)

    async def interaction_check(self, interaction):
        return await self.setup.interaction_check(interaction)

    async def choose_entry(self, interaction):
        contest = await self.setup.service.get(interaction.guild_id)
        await interaction.response.edit_message(
            view=ContestPrizes(self.setup, contest, self.entries.values[0])
        )

    async def choose_type(self, interaction):
        self.kind = self.types.values[0]
        await interaction.response.defer()

    async def choose_place(self, interaction):
        self.place = int(self.places.values[0])
        await interaction.response.defer()

    async def back(self, interaction):
        await interaction.response.edit_message(view=self.setup)

    async def save(self, interaction):
        if self.kind in ("xp", "custom"):
            return await interaction.response.send_modal(ContestPrizeDetails(self))
        await self.persist(interaction)

    async def remove(self, interaction):
        await self.persist(interaction, remove=True)

    async def persist(self, interaction, *, remove=False, detail=""):
        from ky_bot.dashboard.invite_contest import save_prize

        if not await self.interaction_check(interaction):
            return await interaction.response.send_message(
                "Administrator access is required.", ephemeral=True
            )
        try:
            async with self.setup.service.lock(interaction.guild_id):
                contest = await self.setup.service.get(interaction.guild_id)
                if not contest or contest["token"] != self.contest["token"]:
                    raise ValueError("The contest changed. Reopen its prize settings.")
                if time.time() >= contest["ends"]:
                    raise ValueError("Prizes are locked once the contest ends.")
                prizes = contest["config"]["prizes"]
                index = next(
                    (i for i, p in enumerate(prizes) if p["id"] == self.selected), len(prizes)
                )
                if self.selected not in (None, "new") and index == len(prizes):
                    raise ValueError("This prize was removed. Reopen its settings.")
                fields = dict(
                    index=str(index),
                    place=str(self.place),
                    kind=self.kind,
                    amount=detail,
                    custom=detail,
                )
                if remove:
                    fields["remove"] = "yes"
                save_prize(interaction.guild, contest["config"], fields)
                await self.setup.service.save(
                    interaction.guild_id, contest["starts"], contest["ends"], contest["config"]
                )
            await interaction.response.edit_message(view=ContestPrizes(self.setup, contest))
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)

    async def award(self, interaction):
        from ky_bot.dashboard.invite_contest import award

        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            async with self.setup.service.lock(interaction.guild_id):
                contest = await self.setup.service.get(interaction.guild_id)
                if not contest or contest["token"] != self.contest["token"]:
                    raise ValueError("The contest changed. Reopen its prize settings.")
                await award(interaction.client, interaction.guild, self.setup.service, contest)
            await interaction.followup.send(
                "Prizes awarded. Customization is private to each winner.", ephemeral=True
            )
        except ValueError as error:
            await interaction.followup.send(str(error), ephemeral=True)


class ContestPrizeDetails(discord.ui.Modal, title="Contest prize details"):
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.detail = discord.ui.TextInput(
            label="XP amount" if view.kind == "xp" else "Custom prize description", max_length=100
        )
        self.add_item(self.detail)

    async def on_submit(self, interaction):
        await self.view.persist(interaction, detail=self.detail.value)


class ContestSchedule(discord.ui.Modal, title="Server Invite Contest"):
    starts = discord.ui.TextInput(label="Start (UTC)", placeholder="2026-12-01 18:00")
    ends = discord.ui.TextInput(label="End (UTC)", placeholder="2026-12-14 21:00")
    retention = discord.ui.TextInput(label="Require members to stay? (yes or no)", default="yes")

    def __init__(self, view, contest):
        super().__init__()
        self.setup = view
        if contest:
            self.starts.default = datetime.fromtimestamp(contest["starts"], UTC).strftime(
                "%Y-%m-%d %H:%M"
            )
            self.ends.default = datetime.fromtimestamp(contest["ends"], UTC).strftime(
                "%Y-%m-%d %H:%M"
            )
            self.retention.default = "yes" if contest["config"]["stay"] else "no"

    async def on_submit(self, interaction):
        from ky_bot.confessions.command import destination

        service = self.setup.service
        if not await self.setup.interaction_check(interaction):
            return await interaction.response.send_message(
                "Administrator access is required.", ephemeral=True
            )
        try:
            start, end = contest_time(self.starts.value), contest_time(self.ends.value)
            stay = self.retention.value.strip().lower()
            if start >= end or stay not in ("yes", "no"):
                raise ValueError("Choose an end after the start and enter yes or no for retention.")
            async with service.lock(interaction.guild_id):
                old = await service.get(interaction.guild_id)
                config = old["config"] if old else defaults()
                channel = self.setup.channel_id or config["channel"]
                destination(interaction.guild, channel)
                if old and time.time() >= old["ends"] and (stay == "yes") != config["stay"]:
                    raise ValueError("Scoring cannot change after the contest ends.")
                config.update(channel=channel, stay=stay == "yes")
                await service.save(interaction.guild_id, start, end, config)
        except ValueError as error:
            await interaction.response.send_message(str(error), ephemeral=True)
        else:
            await interaction.response.send_message("Contest settings saved.", ephemeral=True)


class InviteContests:
    def __init__(self, bot):
        self.bot = bot
        self.db = bot.server_settings.repository.connection
        self.locks = {}

    def lock(self, guild_id):
        return self.locks.setdefault(guild_id, asyncio.Lock())

    async def read(self, sql, params=()):
        async with self.db.execute(sql, params) as cursor:
            return await cursor.fetchall()

    async def get(self, guild_id):
        rows = await self.read(
            "SELECT token,starts,ends,config,post_channel,message_id,signature "
            "FROM invite_contests WHERE guild_id=?",
            (str(guild_id),),
        )
        if not rows:
            return None
        token, starts, ends, config, channel, message, signature = rows[0]
        return dict(
            token=token,
            starts=starts,
            ends=ends,
            config=json.loads(config),
            post_channel=int(channel or 0),
            message=int(message or 0),
            signature=signature,
        )

    async def save(self, guild_id, starts, ends, config, *, replace=False):
        old = await self.get(guild_id)
        now = time.time()
        if replace and old and now < old["ends"]:
            raise ValueError("Wait for the current contest to end before starting another.")
        if (replace or old is None) and ends <= now:
            raise ValueError("Choose an end time in the future.")
        token = old["token"] if old and not replace else uuid.uuid4().hex
        if (
            old
            and not replace
            and now >= old["starts"]
            and (starts, ends) != (old["starts"], old["ends"])
        ):
            raise ValueError("Contest dates are locked once the contest starts.")
        await self.db.execute(
            "INSERT INTO invite_contests(guild_id,token,starts,ends,config) VALUES (?,?,?,?,?) "
            "ON CONFLICT(guild_id) DO UPDATE SET token=excluded.token,starts=excluded.starts,"
            "ends=excluded.ends,config=excluded.config,signature=NULL,"
            "post_channel=CASE WHEN invite_contests.token=excluded.token "
            "THEN invite_contests.post_channel ELSE NULL END,"
            "message_id=CASE WHEN invite_contests.token=excluded.token "
            "THEN invite_contests.message_id ELSE NULL END",
            (str(guild_id), token, starts, ends, json.dumps(config)),
        )

    async def record_link(self, guild, code, inviter, at):
        await self.db.execute(
            "INSERT INTO invite_contest_links(token,code,inviter_id) "
            "SELECT token,?,? FROM invite_contests WHERE guild_id=? AND starts<=? AND ends>? "
            "ON CONFLICT(token,code) DO NOTHING",
            (code, str(inviter), str(guild), at, at),
        )

    async def record_join(self, guild, member, inviter, at):
        if member == inviter:
            return
        await self.db.execute(
            "INSERT INTO invite_contest_joins(token,member_id,inviter_id,joined,departed) "
            "SELECT token,?,?,?,NULL FROM invite_contests "
            "WHERE guild_id=? AND starts<=? AND ends>? "
            "ON CONFLICT(token,member_id) DO NOTHING",
            (str(member), str(inviter), at, str(guild), at, at),
        )

    async def record_departure(self, guild, member, at):
        await self.db.execute(
            "UPDATE invite_contest_joins SET departed=? WHERE member_id=? AND joined<=? "
            "AND departed IS NULL AND token IN "
            "(SELECT token FROM invite_contests WHERE guild_id=? AND ends>?)",
            (at, str(member), at, str(guild), at),
        )

    async def standings(self, contest):
        rows = await self.read(
            "SELECT inviter_id,departed FROM invite_contest_joins WHERE token=?",
            (contest["token"],),
        )
        totals = Counter(int(inviter) for inviter, _ in rows)
        credits = Counter(
            int(inviter)
            for inviter, departed in rows
            if departed is None or not contest["config"]["stay"]
        )
        links = dict(
            await self.read(
                "SELECT inviter_id,COUNT(*) FROM invite_contest_links "
                "WHERE token=? GROUP BY inviter_id",
                (contest["token"],),
            )
        )
        return [
            (member, score, totals[member], links.get(str(member), 0))
            for member, score in sorted(credits.items(), key=lambda row: (-row[1], row[0]))
        ]

    async def publish(self, guild, *, force=False):
        async with self.lock(guild.id):
            contest = await self.get(guild.id)
            if not contest or not (force or contest["message"]):
                return
            config = contest["config"]
            rows = (await self.standings(contest))[: config["limit"]]
            now = time.time()
            phase = (
                "Final standings"
                if now >= contest["ends"]
                else ("Upcoming contest" if now < contest["starts"] else "Live standings")
            )
            signature = json.dumps(["prize-popup-v1", rows, phase])
            if not force and signature == contest["signature"]:
                return
            channel = guild.get_channel(config["channel"])
            if not isinstance(channel, discord.TextChannel):
                raise ValueError("Choose a leaderboard text channel.")
            files, view = await leaderboard(guild, contest, rows, phase)
            message = None
            if contest["message"] and contest["post_channel"] == channel.id:
                try:
                    message = await channel.get_partial_message(contest["message"]).edit(
                        view=view,
                        attachments=files,
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except discord.NotFound:
                    files, view = await leaderboard(guild, contest, rows, phase)
            if message is None:
                message = await channel.send(
                    view=view, files=files, allowed_mentions=discord.AllowedMentions.none()
                )
            await self.db.execute(
                "UPDATE invite_contests SET post_channel=?,message_id=?,signature=? "
                "WHERE guild_id=? AND token=?",
                (str(channel.id), str(message.id), signature, str(guild.id), contest["token"]),
            )

    async def refresh(self):
        rows = await self.read("SELECT guild_id FROM invite_contests WHERE message_id IS NOT NULL")
        for (guild_id,) in rows:
            guild = self.bot.get_guild(int(guild_id))
            if guild:
                try:
                    await self.publish(guild)
                except (ValueError, discord.HTTPException):
                    log.warning("Could not update invite contest in guild %s", guild_id)


def png(image):
    out = io.BytesIO()
    image.save(out, "PNG")
    return out.getvalue()


def artwork_finish(config, region):
    explicit = config.get("finishes", {}).get(region)
    if explicit:
        return explicit
    accent = next((style for style, color in COLOURS.items() if color == config["accent"]), None)
    if accent in (None, "silver_neon") and region in ("standings", "winner"):
        return "dark_silver"
    return accent or "silver_neon"


def background(config, region, size):
    stored = config["art"].get(region)
    if not stored:
        return floral_background(artwork_finish(config, region), size)
    from PIL import ImageOps

    with Image.open(io.BytesIO(base64.b64decode(stored))) as image:
        fitted = ImageOps.fit(image.convert("RGBA"), size)
    return tint(fitted) if config.get("tint_uploads") else fitted


def name_image(member, user_id, size, width):
    path = str(font_file("body"))
    names = [member.display_name, member.name] if member else []
    for name in (*names, f"Member {user_id}"):
        try:
            text_mask(name, role="body", size=size, min_size=14, max_width=width)
            return fit_text(name, size, path, "#F3F2FA", width)
        except UnsupportedCharacterError:
            continue


async def leaderboard(guild, contest, rows, phase):
    config = contest["config"]
    people = []
    for uid, score, joined, links in rows:
        member = guild.get_member(uid)
        if member is None:
            try:
                member = await guild.fetch_member(uid)
            except discord.NotFound:
                pass
        avatar = None
        if member is not None:
            try:
                avatar = await member.display_avatar.with_size(128).with_format("png").read()
            except discord.HTTPException:
                pass
        people.append((uid, member, score, joined, links, avatar))
    data = await asyncio.to_thread(render, config, people)
    view = discord.ui.LayoutView(timeout=None)
    panel = discord.ui.Container(accent_colour=int(config["accent"][1:], 16))
    view.add_item(panel)
    for kind in ("header", "standings"):
        panel.add_item(discord.ui.MediaGallery(NoAltMediaGalleryItem(f"attachment://{kind}.png")))
    description = (
        f"**{phase}**\n-# Starts <t:{contest['starts']}:f>\n-# Ends <t:{contest['ends']}:f>"
    )
    panel.add_item(discord.ui.TextDisplay(description))
    if config["prizes"]:
        panel.add_item(discord.ui.ActionRow(ViewPrizes(contest["token"])))
    panel.add_item(discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://footer.png")))
    return [discord.File(io.BytesIO(raw), filename=f"{key}.png") for key, raw in data.items()], view


PRIZE_PLACES = {1: "FIRST PLACE", 2: "SECOND PLACE", 3: "THIRD PLACE", 0: "ALL QUALIFYING INVITERS"}


def prize_groups(config):
    return {
        place: [prize for prize in config["prizes"] if prize["place"] == place]
        for place in PRIZE_PLACES
        if any(prize["place"] == place for prize in config["prizes"])
    }


def prize_artwork(config):
    from ky_bot.design.footers import text_ink
    from ky_bot.design.typography import section_heading_mask

    rendered = render(config | {"title": "CONTEST PRIZES"}, [])
    images = {key: rendered[key] for key in ("header", "footer")}
    palette = region_palette(config, "header")
    accent = (palette or {}).get("base", config["accent"])
    for place in prize_groups(config):
        mask = section_heading_mask(PRIZE_PLACES[place])
        strip = Image.new("RGBA", (1600, 75))
        with using_palette(palette):
            ink = text_ink(mask, artwork_finish(config, "header"), accent)
        strip.alpha_composite(ink, (30, (75 - mask.height) // 2))
        ImageDraw.Draw(strip).line((mask.width + 65, 38, 1570, 38), fill=accent, width=1)
        images[f"place-{place}"] = png(strip)
    return images


def prize_popup(config, images):
    view = discord.ui.LayoutView(timeout=300)
    panel = discord.ui.Container(accent_colour=int(config["accent"][1:], 16))
    view.add_item(panel)
    panel.add_item(discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://header.png")))
    labels = {"role": "Custom role", "gradient": "Custom gradient", "emoji": "Custom role icon"}
    for place, prizes in prize_groups(config).items():
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem(f"attachment://place-{place}.png"))
        )
        rewards = []
        for prize in prizes:
            value = (
                f"{prize['amount']:,} XP"
                if prize["kind"] == "xp"
                else discord.utils.escape_markdown(discord.utils.escape_mentions(prize["custom"]))
                if prize["kind"] == "custom"
                else labels[prize["kind"]]
            )
            rewards.append("• " + value)
        panel.add_item(discord.ui.TextDisplay("\n".join(rewards)))
    panel.add_item(discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://footer.png")))
    return [
        discord.File(io.BytesIO(raw), filename=key + ".png") for key, raw in images.items()
    ], view


class ViewPrizes(
    discord.ui.DynamicItem[discord.ui.Button], template=r"contestprizes:(?P<token>[a-f0-9]{32})"
):
    def __init__(self, token):
        self.token = token
        super().__init__(discord.ui.Button(label="View prizes", custom_id="contestprizes:" + token))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["token"])

    async def callback(self, interaction):
        from ky_bot.errors import send_private

        await interaction.response.defer(ephemeral=True, thinking=True)
        activity = interaction.client.get_cog("Activity")
        contest = (
            await activity.contests.get(interaction.guild_id)
            if activity and interaction.guild_id
            else None
        )
        if not contest or contest["token"] != self.token:
            return await send_private(
                interaction, "This contest's prize list is no longer available."
            )
        images = await asyncio.to_thread(prize_artwork, contest["config"])
        files, view = prize_popup(contest["config"], images)
        try:
            await interaction.followup.send(
                view=view,
                files=files,
                ephemeral=True,
                allowed_mentions=discord.AllowedMentions.none(),
            )
        finally:
            for file in files:
                file.close()


def prize_label(prize):
    place = "All qualifying inviters" if not prize["place"] else f"Place {prize['place']}"
    kind = prize["kind"]
    label = (
        f"{prize['amount']:,} XP"
        if kind == "xp"
        else discord.utils.escape_markdown(prize["custom"])
        if kind == "custom"
        else "Emoji beside name · winner chooses a role icon"
        if kind == "emoji"
        else "Personal gradient role · winner chooses name and colors"
        if kind == "gradient"
        else "Personal role · winner chooses name and solid color"
    )
    return f"-# **{place}** · {label}"


def region_palette(config, region):
    palette = config.get("artwork_palettes", {}).get(region)
    if palette is not None or region in config.get("finishes", {}):
        return palette
    palette = config.get("metallic_palette")
    if palette is None and config["accent"] not in COLOURS.values():
        palette = {"base": config["accent"]}
    return palette


def render(config, people):
    with using_palette(region_palette(config, "standings")):
        return render_artwork(config, people)


def render_artwork(config, people):
    from PIL import ImageOps

    accent = config["accent"]
    header_palette = region_palette(config, "header")
    with using_palette(header_palette):
        heading = render_header(
            png(background(config, "header", (1600, 280))),
            artwork_finish(config, "header"),
            framed=config.get("framed", True),
            height=280,
            title=config["title"],
            text_color=(header_palette or {}).get("base", accent),
            dim=25,
        )
    footer_palette = region_palette(config, "footer")
    with using_palette(footer_palette):
        footer = background(config, "footer", (1600, 150))
        finish = artwork_finish(config, "footer")
        art = config["art"]
        emoji = config.get("footer_emoji")
        if art.get("emblem"):
            with Image.open(io.BytesIO(base64.b64decode(art["emblem"]))) as image:
                emblem = ImageOps.contain(
                    image.convert("RGBA"), (140, 88), Image.Resampling.LANCZOS
                )
            if config.get("tint_uploads"):
                emblem = tint(emblem)
        elif emoji:
            emblem = fit_text(
                emoji,
                70,
                str(font_file("body")),
                (footer_palette or {}).get("base", accent),
                220,
                height=92,
            )
        else:
            emblem = centered_overlay(finish, footer.size)
        footer.alpha_composite(
            emblem, ((footer.width - emblem.width) // 2, (footer.height - emblem.height) // 2)
        )
        if config.get("framed", True):
            footer.alpha_composite(rectangular_frame(finish, footer.size, matte=True))
    accent = (region_palette(config, "standings") or {}).get("base", accent)
    winner_palette = region_palette(config, "winner")
    winner_accent = (winner_palette or {}).get("base", config["accent"])
    style = config["style"]
    height = max(330, len(people) * 68 + (230 if style == "podium" else 48))
    board = background(config, "standings", (1600, height))
    board.alpha_composite(Image.new("RGBA", board.size, "#080e17aa"))
    draw = ImageDraw.Draw(board)

    def lettering(value, xy, size, color=accent):
        draw.text(xy, str(value), font=body_font(size), fill=color)

    def avatar(person, xy, size):
        if person[5]:
            with Image.open(io.BytesIO(person[5])) as image:
                icon = ImageOps.fit(image.convert("RGBA"), (size, size))
        else:
            icon = Image.new("RGBA", (size, size), "#3b4964")
        mask = Image.new("L", icon.size)
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        icon.putalpha(mask)
        board.alpha_composite(icon, xy)

    def podium_card(person, index, x, y, width, h):
        with using_palette(winner_palette):
            card = background(config, "winner", (width, h))
        card.alpha_composite(Image.new("RGBA", card.size, "#080e17bb"))
        board.alpha_composite(card, (x, y))
        draw.rounded_rectangle(
            (x, y, x + width - 1, y + h - 1), radius=12, outline=winner_accent, width=3
        )
        lettering(
            ("FIRST PLACE", "SECOND PLACE", "THIRD PLACE")[index],
            (x + 20, y + 13),
            32,
            winner_accent,
        )
        avatar(person, (x + 20, y + 62), 100)
        board.alpha_composite(name_image(person[1], person[0], 40, width - 155), (x + 135, y + 62))
        lettering(person[2], (x + 135, y + 110), 53, winner_accent)

    x, y, start = 35, 30, 0
    if people and style == "garden":
        from ky_bot.design.image_text import metallic_ink

        first = people[0]
        with using_palette(winner_palette):
            card = background(config, "winner", (525, height - 56))
        card.alpha_composite(Image.new("RGBA", card.size, "#080e17bb"))
        board.alpha_composite(card, (35, 28))
        draw.rounded_rectangle(
            (35, 28, 559, height - 29), radius=14, outline=winner_accent, width=3
        )
        center_y = height // 2
        mask = text_mask("FIRST PLACE", role="display", size=38)
        with using_palette(winner_palette):
            title = metallic_ink(mask, artwork_finish(config, "winner"), winner_accent)
        board.alpha_composite(title, (297 - title.width // 2, center_y - 118))
        avatar(first, (249, center_y - 72), 96)
        name = name_image(first[1], first[0], 43, 465)
        board.alpha_composite(name, (297 - name.width // 2, center_y + 30))
        draw.text(
            (297, center_y + 83), str(first[2]), font=body_font(56), fill=winner_accent, anchor="mm"
        )
        draw.text(
            (297, center_y + 116), "CREDITED JOINS", font=body_font(23), fill="#E2E8F2", anchor="mm"
        )
        x, start = 590, 1
    elif people and style == "podium":
        for index, person in enumerate(people[:3]):
            podium_card(person, index, 35 + index * 513, 25, 493, 190)
        y, start = 240, min(3, len(people))
    if not people:
        draw.text(
            (board.width // 2, board.height // 2),
            "No credited joins yet",
            font=body_font(48),
            fill=accent,
            anchor="mm",
        )
    for index, person in enumerate(people[start:], start + 1):
        draw.line((x, y + 63, 1550, y + 63), fill="#8697ae", width=1)
        lettering(f"{index:02}", (x, y + 9), 35)
        avatar(person, (x + 70, y + 2), 50)
        name_right = 1015 if style == "ladder" else 1390
        name = name_image(person[1], person[0], 41, name_right - x - 135)
        board.alpha_composite(name, (x + 135, y + 8))
        lettering(person[2], (1420, y + 7), 40)
        if style == "ladder":
            lettering(f"{person[3]} joined · {person[4]} links", (1040, y + 15), 24, "#E2E8F2")
        y += 68
    return {"header": heading, "standings": png(board), "footer": png(footer)}


def body_font(size):
    from PIL import ImageFont

    return ImageFont.truetype(str(font_file("body")), size)
