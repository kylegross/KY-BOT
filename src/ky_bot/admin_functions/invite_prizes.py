"""Durable, winner-owned customization of personal invite-contest role prizes."""

import asyncio
import io
import uuid

import discord
from discord import app_commands
from discord.ext import commands
from PIL import Image

from ky_bot.admin_functions.autoreact.service import parse_emojis
from ky_bot.errors import report_error, send_private


def choices(name, emoji, primary, secondary, kind, guild):
    name = " ".join(name.split())
    if kind != "emoji" and (not 1 <= len(name) <= 80 or "@everyone" in name or "@here" in name):
        raise ValueError("Choose a role name between 1 and 80 characters.")
    emoji = emoji.strip()
    if emoji:
        parsed = parse_emojis(emoji, guild)
        if len(parsed) != 1 or kind != "emoji" and parsed[0].startswith("<"):
            raise ValueError("Choose one standard emoji, or leave the emoji blank.")
        emoji = parsed[0]
    if kind == "emoji":
        if not emoji:
            raise ValueError("Choose an emoji for the icon beside your name.")
        return dict(name="Personal prize icon", colours=[], icon=emoji)
    colors = []
    for value in (primary, secondary) if kind == "gradient" else (primary,):
        text = value.strip().removeprefix("#")
        if len(text) != 6 or any(c not in "0123456789abcdefABCDEF" for c in text):
            raise ValueError("Enter six-digit HEX colors, such as #B085EC.")
        colors.append(int(text, 16))
    combined = f"{emoji} {name}".strip()
    if len(combined) > 100:
        raise ValueError("Keep the role name and emoji together within 100 characters.")
    return dict(name=combined, colours=colors)


class InvitePrizes(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @property
    def service(self):
        activity = self.bot.get_cog("Activity")
        if activity is None:
            raise ValueError("Invite prizes are temporarily unavailable.")
        return activity.contests

    async def cog_load(self):
        self.bot.add_dynamic_items(ClaimButton)

    def cog_unload(self):
        self.bot.remove_dynamic_items(ClaimButton)

    async def get(self, token):
        rows = await self.service.read(
            "SELECT token,guild_id,member,kind,state,role_id,notified FROM invite_prize_claims "
            "WHERE token=?",
            (token,),
        )
        if not rows:
            raise ValueError("This prize is unavailable.")
        return dict(
            zip(
                ("token", "guild", "member", "kind", "state", "role", "notified"),
                rows[0],
                strict=True,
            )
        )

    async def authorized(self, user, token):
        claim = await self.get(token)
        if str(user) != claim["member"]:
            raise ValueError("Only the winner can customize this prize.")
        guild = self.bot.get_guild(int(claim["guild"]))
        if guild is None:
            raise ValueError("KY BOT is no longer available in the prize server.")
        member = await guild.fetch_member(user)
        if claim["state"] == "claimed":
            raise ValueError("You have already claimed this prize.")
        return claim, guild, member

    async def offer(self, guild, contest, prize, member_id):
        token = uuid.uuid4().hex
        await self.service.db.execute(
            "INSERT INTO invite_prize_claims(token,guild_id,contest,prize,member,kind) "
            "VALUES (?,?,?,?,?,?) ON CONFLICT(contest,prize,member) DO NOTHING",
            (token, str(guild.id), contest["token"], prize["id"], str(member_id), prize["kind"]),
        )
        rows = await self.service.read(
            "SELECT token FROM invite_prize_claims WHERE contest=? AND prize=? AND member=?",
            (contest["token"], prize["id"], str(member_id)),
        )
        claim = await self.get(rows[0][0])
        if claim["state"] == "claimed" or claim["notified"]:
            return claim
        try:
            member = await guild.fetch_member(member_id)
            view = ClaimView(claim["token"], guild.name, claim["kind"])
            await member.send(view=view, allowed_mentions=discord.AllowedMentions.none())
            view.stop()
        except (discord.Forbidden, discord.NotFound):
            # The winner can always use /claim-prize privately in the prize server.
            return claim
        await self.service.db.execute(
            "UPDATE invite_prize_claims SET notified=1 WHERE token=?", (claim["token"],)
        )
        return claim

    async def claim(self, user, token, name, emoji, primary, secondary):
        first = await self.get(token)
        async with self.service.lock(int(first["guild"])):
            claim, guild, member = await self.authorized(user, token)
            data = choices(name, emoji, primary, secondary, claim["kind"], guild)
            icon = None
            if claim["kind"] == "emoji":
                if "ROLE_ICONS" not in guild.features:
                    raise ValueError(
                        "This server needs Discord role-icon support "
                        "before this prize can be claimed."
                    )
                icon = data["icon"]
                if icon.startswith("<"):
                    selected = guild.get_emoji(discord.PartialEmoji.from_str(icon).id)
                    if selected is None:
                        raise ValueError("Choose an available emoji from the prize server.")
                    raw = await selected.read()

                    def normalize():
                        image = Image.open(io.BytesIO(raw)).convert("RGBA")
                        image.thumbnail((128, 128))
                        output = io.BytesIO()
                        image.save(output, "PNG")
                        return output.getvalue()

                    icon = await asyncio.to_thread(normalize)
            bot_member = await guild.fetch_member(self.bot.user.id)
            if not bot_member.guild_permissions.manage_roles:
                raise ValueError("KY BOT needs Manage Roles before this prize can be claimed.")
            all_roles = await guild.fetch_roles()
            role = next((role for role in all_roles if str(role.id) == claim["role"]), None)
            placeholder = "KY PRIZE " + token
            if role is None and claim["state"] == "creating":
                role = next((role for role in all_roles if role.name == placeholder), None)
                if role is None:
                    raise ValueError(
                        "The previous role creation could not be confirmed. "
                        "Ask staff to check this claim before retrying."
                    )
            if role is None:
                await self.service.db.execute(
                    "UPDATE invite_prize_claims SET state='creating' WHERE token=?", (token,)
                )
                try:
                    role = await guild.create_role(
                        name=placeholder,
                        permissions=discord.Permissions.none(),
                        hoist=False,
                        mentionable=False,
                        reason=f"KY BOT invite prize {token}",
                    )
                except discord.HTTPException as error:
                    if 400 <= error.status < 500:
                        await self.service.db.execute(
                            "UPDATE invite_prize_claims SET state='ready' WHERE token=?", (token,)
                        )
                    raise
            # Never modify or assign a role which acquired permissions or a higher position.
            if (
                role.is_default()
                or role.managed
                or role.permissions.value
                or role >= bot_member.top_role
                or any(person.id != user for person in getattr(role, "members", []))
            ):
                raise ValueError("This prize role needs staff attention before it can be claimed.")
            await self.service.db.execute(
                "UPDATE invite_prize_claims SET role_id=?,state='configuring' WHERE token=?",
                (str(role.id), token),
            )
            kwargs = dict(
                name=data["name"],
                mentionable=False,
                hoist=False,
                position=max(1, bot_member.top_role.position - 1),
                reason=f"Winner-customized invite prize {token}",
            )
            if claim["kind"] == "emoji":
                kwargs["display_icon"] = icon
            else:
                kwargs["colour"] = data["colours"][0]
            if claim["kind"] == "gradient":
                kwargs["secondary_colour"] = data["colours"][1]
            try:
                updated = await role.edit(**kwargs)
            except discord.HTTPException as error:
                if error.status == 400 and claim["kind"] == "gradient":
                    raise ValueError(
                        "Discord could not apply this gradient. Staff may need to enable "
                        "gradient roles for this server. Your prize remains unclaimed."
                    ) from error
                raise
            await member.add_roles(
                updated or role, atomic=True, reason="Claimed invite contest prize"
            )
            await self.service.db.execute(
                "UPDATE invite_prize_claims SET state='claimed' WHERE token=?", (token,)
            )
            return updated or role

    @app_commands.command(
        name="claim-prize", description="Privately customize a role prize you won in this server."
    )
    @app_commands.guild_only()
    async def claim_prize(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        rows = await self.service.read(
            "SELECT token, kind FROM invite_prize_claims WHERE guild_id=? AND member=? AND state<>?",
            (str(interaction.guild_id), str(interaction.user.id), "claimed"),
        )
        if not rows:
            return await send_private(
                interaction, "You have no unclaimed role prizes in this server."
            )
        view = discord.ui.LayoutView(timeout=None)
        for row in rows[:5]:
            panel = discord.ui.Container(
                discord.ui.TextDisplay(
                    "**YOUR INVITE PRIZE**\n"
                    + {
                        "role": "Customize your awarded role name, optional emoji and color.",
                        "gradient": "Customize your awarded gradient role.",
                        "emoji": "Choose your awarded role icon beside your name.",
                    }[row[1]]
                )
            )
            panel.add_item(discord.ui.ActionRow(ClaimButton(row[0])))
            view.add_item(panel)
        await interaction.followup.send(view=view, ephemeral=True)


class ClaimView(discord.ui.LayoutView):
    def __init__(self, token, server, kind="role"):
        super().__init__(timeout=None)
        description = (
            "Choose the role icon to display beside your name in messages."
            if kind == "emoji"
            else "Choose your role name, optional emoji and gradient colors."
            if kind == "gradient"
            else "Choose your role name, optional emoji and color."
        )
        self.add_item(
            discord.ui.Container(
                discord.ui.TextDisplay(
                    "**YOUR INVITE PRIZE**\nYou won a personal role in **"
                    + discord.utils.escape_markdown(discord.utils.escape_mentions(server))
                    + "**! "
                    + description
                    + " Your choices apply only to your personal role."
                ),
                discord.ui.ActionRow(ClaimButton(token)),
                accent_colour=0xBDC3CA,
            )
        )


class ClaimButton(
    discord.ui.DynamicItem[discord.ui.Button], template=r"inviteprize:(?P<token>[a-f0-9]{32})"
):
    def __init__(self, token):
        self.token = token
        super().__init__(
            discord.ui.Button(label="Customize your prize", custom_id="inviteprize:" + token)
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["token"])

    async def callback(self, interaction):
        try:
            cog = interaction.client.get_cog("InvitePrizes")
            claim, _, _ = await cog.authorized(interaction.user.id, self.token)
            await interaction.response.send_modal(Customize(cog, self.token, claim["kind"]))
        except ValueError as error:
            await send_private(interaction, str(error))
        except Exception as error:
            await report_error(interaction, error)


class Customize(discord.ui.Modal, title="Customize your prize role"):
    def __init__(self, cog, token, kind):
        super().__init__()
        self.cog, self.token = cog, token
        self.name = discord.ui.TextInput(label="Your role name", max_length=80)
        self.emoji = discord.ui.TextInput(
            label="Emoji beside your name · optional", required=False, max_length=30
        )
        self.primary = discord.ui.TextInput(
            label="Gradient start · HEX" if kind == "gradient" else "Role color · HEX",
            placeholder="#B085EC",
            max_length=7,
        )
        self.secondary = discord.ui.TextInput(
            label="Gradient end · HEX", placeholder="#E8C47C", max_length=7
        )
        if kind == "emoji":
            self.emoji.label = "Role icon · standard or server emoji"
            self.emoji.required = True
            self.emoji.max_length = 100
            self.add_item(self.emoji)
            return
        for field in (self.name, self.emoji, self.primary):
            self.add_item(field)
        if kind == "gradient":
            self.add_item(self.secondary)

    async def on_submit(self, interaction):
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            role = await self.cog.claim(
                interaction.user.id,
                self.token,
                str(self.name),
                str(self.emoji),
                str(self.primary),
                str(self.secondary),
            )
            await send_private(
                interaction,
                f"Your prize role **{discord.utils.escape_markdown(role.name)}** "
                "is ready and assigned to you.",
            )
        except ValueError as error:
            await send_private(interaction, str(error))
        except Exception as error:
            await report_error(interaction, error)


async def setup(bot):
    await bot.add_cog(InvitePrizes(bot))
