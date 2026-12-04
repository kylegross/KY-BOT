"""Real Discord panels, persistent buttons and private staff decision confirmation."""

import asyncio
import copy
import io

import discord

from ky_bot.custom_embeds.model import render as render_embed
from ky_bot.errors import report_error, send_private

from .model import design, expand, live_routes, rules_body


def values(config, guild, ticket=None):
    data = ticket.get("verification", {}) if ticket else {}
    saved = data.get("config", config)
    return dict(
        server_name=guild.name,
        server=guild.name,
        member=f"<@{ticket['owner']}>" if ticket else "@New member",
        entry_role=f"<@&{saved['entry_role']}>",
        verified_role=f"<@&{saved['verified_role']}>",
        welcome_channel=f"<#{saved['channel']}>",
        initial_channel=f"<#{saved.get('initial_channel', 0)}>",
        roles_channel=f"<#{saved.get('role_channel', 0)}>",
        reason=discord.utils.escape_markdown(
            ticket.get("reason", "") if ticket else "Reason shown to the member"
        ),
        hours_left=max(0, 24 - saved["reminder_hours"]),
        outcome=data.get("outcome", "Example"),
        archive_reason=data.get("archive_reason", ""),
    )


def navigation_controls(key, config, guild, *, preview=False):
    """Shared live and preview links; never grant destination access."""
    spec = design(config, key)
    config = config if preview else live_routes(config)
    if key == "journey" and config["channel"]:
        suffix = (
            f"/{config['panel']}"
            if config["panel_channel"] == config["channel"] and config["panel"]
            else ""
        )
        return [
            discord.ui.Button(
                label=spec["button_label"],
                emoji=spec["button_emoji"],
                url=f"https://discord.com/channels/{guild.id}/{config['channel']}{suffix}",
            )
        ]
    if key == "approved" and config.get("role_channel"):
        return [
            discord.ui.Button(
                label=spec["roles_button_label"],
                url=f"https://discord.com/channels/{guild.id}/{config['role_channel']}",
            )
        ]
    return []


def render_panel(key, config, guild, ticket=None, *, controls=(), preview=False):
    spec = design(config, key)
    data = copy.deepcopy(spec["appearance"])
    if key in {"rules", "entry_rules"} and (body := rules_body(config)) is not None:
        data["body"] = body
    replacements = values(config, guild, ticket)
    for name in ("title", "header_title", "body", "footer_text", "footer_image_text"):
        data[name] = expand(data[name], replacements)
    data["header_title"] = data["header_title"].upper()
    for section in data["sections"]:
        for name in ("heading", "body"):
            section[name] = expand(section.get(name, ""), replacements)
    journey_steps = {}
    if key == "journey":
        from .rules_art import numbered_steps

        for index, section in enumerate(data["sections"]):
            steps = numbered_steps(section["body"])
            if steps:
                journey_steps[index] = steps
                section["body"] = ""
    styled_rules = (
        key in {"rules", "entry_rules"}
        and config.get("rules_list") is not None
        and config.get("rules_list_style") != "plain"
    )
    if styled_rules:
        data["body"] = ""
    from ky_bot.roles.panels import prepare_artwork

    prepare_artwork(spec, data)
    view, files = render_embed(data, prepared=True)
    panel = view.children[0]
    if journey_steps:
        from ky_bot.design.embed_styling import resolve

        from .rules_art import rules_images

        finish, palette, color = (
            resolve(data["styling"], "sections")
            if data.get("styling")
            else (data["text_finish"], None, data["text_color"])
        )
        children = []
        for child in panel.children:
            children.append(child)
            if not isinstance(child, discord.ui.MediaGallery):
                continue
            for index, (steps, labels) in journey_steps.items():
                if not any(
                    item.media.url == f"attachment://custom_section_{index}.png"
                    for item in child.items
                ):
                    continue
                for number, (raw, description) in enumerate(
                    rules_images(
                        steps,
                        "numbered",
                        "",
                        labels=labels,
                        headings=True,
                        finish=finish,
                        palette=palette,
                        color=color,
                    )
                ):
                    name = f"verification_journey_steps_{index}_{number}.png"
                    files.append(
                        discord.File(io.BytesIO(raw), filename=name, description=description)
                    )
                    children.append(
                        discord.ui.MediaGallery(
                            discord.MediaGalleryItem(
                                "attachment://" + name, description=description
                            )
                        )
                    )
        panel.clear_items()
        for child in children:
            panel.add_item(child)
    if styled_rules:
        from ky_bot.design.embed_styling import resolve

        from .rules_art import rules_images

        finish, palette, color = (
            resolve(data["styling"], "sections")
            if data.get("styling")
            else (data["text_finish"], None, data["text_color"])
        )
        images = rules_images(
            [expand(rule, replacements) for rule in config["rules_list"]],
            config["rules_list_style"],
            config["rules_marker"],
            finish=finish,
            palette=palette,
            color=color,
            body_color=resolve(data["styling"], "body")[2] if data.get("styling") else "#D6E2F3",
        )
        children = list(panel.children)
        position = bool(data["header"]) + bool(data["title"].strip())
        for index, (raw, description) in enumerate(images):
            name = f"verification_rules_{index}.png"
            files.append(discord.File(io.BytesIO(raw), filename=name, description=description))
            children.insert(
                position + index,
                discord.ui.MediaGallery(
                    discord.MediaGalleryItem("attachment://" + name, description=description)
                ),
            )
        panel.clear_items()
        for child in children:
            panel.add_item(child)
    if spec["introduction"].strip():
        from ky_bot.design.menu_introductions import introduction_band
        from ky_bot.design.typography import font_file
        from ky_bot.views.media import NoAltMediaGalleryItem

        band = introduction_band(
            "verification",
            1600,
            str(font_file("body")),
            font_size=44,
            text=expand(spec["introduction"], replacements),
        )
        buffer = io.BytesIO()
        band.save(buffer, format="PNG")
        files.append(
            discord.File(io.BytesIO(buffer.getvalue()), filename="verification_description.png")
        )
        children = list(panel.children)
        children.insert(
            1 if data["header"] else 0,
            discord.ui.MediaGallery(
                NoAltMediaGalleryItem("attachment://verification_description.png")
            ),
        )
        panel.clear_items()
        for child in children:
            panel.add_item(child)
    footer = panel.children[-1] if data["footer"] else None
    if footer:
        panel.remove_item(footer)
    questions = (ticket or {}).get("verification", {}).get("config", config).get("questions", [])
    if key in {"onboarding", "ticket"} and questions:
        from ky_bot.views.media import NoAltMediaGalleryItem

        from .question_art import question_image

        for index, question in enumerate(questions, 1):
            name = f"verification_question_{index}.png"
            files.append(discord.File(io.BytesIO(question_image(index, question)), filename=name))
            panel.add_item(discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://" + name)))
    controls = [*controls, *navigation_controls(key, config, guild, preview=preview)]
    if controls:
        for control in controls:
            if preview:
                control.disabled = True
        panel.add_item(discord.ui.ActionRow(*controls))
    if footer:
        panel.add_item(footer)
    if view.total_children_count > 40 or len(files) > 10 or view.content_length() > 4000:
        for file in files:
            file.close()
        raise ValueError("Shorten this panel so its controls fit within Discord’s limit.")
    view.timeout = None
    return view, files


async def deliver(
    target, key, config, guild, ticket=None, *, controls=(), message=None, ping=False
):
    view, files = await asyncio.to_thread(
        render_panel, key, config, guild, ticket, controls=controls
    )
    try:
        kwargs = dict(
            view=view,
            allowed_mentions=discord.AllowedMentions(
                users=[discord.Object(id=ticket["owner"])] if ping and ticket else False,
                roles=False,
                everyone=False,
                replied_user=False,
            ),
        )
        if message:
            try:
                return await target.get_partial_message(message).edit(
                    content=None, embeds=[], attachments=files, **kwargs
                )
            except discord.NotFound:
                return await deliver(
                    target, key, config, guild, ticket, controls=controls, ping=ping
                )
        return await target.send(
            content=f"<@{ticket['owner']}>" if ping and ticket else None, files=files, **kwargs
        )
    finally:
        for file in files:
            file.close()
        view.stop()


def button(token, action, spec=None, *, label=None, disabled=False):
    return VerifyButton(
        token,
        action,
        label=label or (spec or {}).get("button_label"),
        emoji=(spec or {}).get("button_emoji"),
        color=(spec or {}).get("button_color", "secondary"),
        disabled=disabled,
    )


class VerifyButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"kyverify:(?P<token>[0-9a-f]{32}):(?P<action>start|return|ack|review|approve|deny|accept)",
):
    def __init__(self, token, action, *, label=None, emoji=None, color="secondary", disabled=False):
        self.token, self.action = token, action
        super().__init__(
            discord.ui.Button(
                label=label or action.title(),
                emoji=emoji,
                disabled=disabled,
                style=getattr(discord.ButtonStyle, color),
                custom_id=f"kyverify:{token}:{action}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(match["token"], match["action"])

    async def callback(self, i):
        try:
            cog = i.client.get_cog("Verification")
            if cog is None:
                raise ValueError("Verification is temporarily unavailable.")
            if self.action in {"approve", "deny"}:
                await cog.access(i, self.token, staff=True)
                if self.action == "deny":
                    return await i.response.send_modal(Deny(cog, self.token))
                return await i.response.send_message(
                    view=Decision(cog, self.token, i.user.id, "approved", ""), ephemeral=True
                )
            if self.action == "review":
                ticket = await cog.access(i, self.token)
                meta = ticket["verification"]
                if meta["config"]["require_rules"] and not meta["acknowledged"]:
                    raise ValueError("Read and acknowledge the rules first.")
                questions = meta["config"].get("questions", [])
                if questions:
                    return await i.response.send_modal(Intake(cog, self.token, questions))
            await i.response.defer(ephemeral=True, thinking=True)
            if self.action == "start":
                await cog.start(i, self.token)
            elif self.action == "accept":
                from .rules_only import enter

                await enter(cog, i, self.token, accepted=True)
            elif self.action == "return":
                await cog.return_to_panel(i, self.token)
            else:
                await cog.member_action(i, self.token, self.action)
        except ValueError as error:
            await send_private(i, str(error))
        except Exception as error:
            await report_error(i, error)


class Intake(discord.ui.Modal, title="Welcome verification"):
    def __init__(self, cog, token, questions):
        super().__init__()
        self.cog, self.token = cog, token
        self.answers = []
        for index, question in enumerate(questions, 1):
            field = discord.ui.TextInput(
                label=f"{index}. {question}"[:45],
                required=True,
                max_length=1000,
                style=discord.TextStyle.paragraph,
            )
            self.answers.append(field)
            self.add_item(field)

    async def on_submit(self, i):
        await i.response.defer(ephemeral=True, thinking=True)
        await self.cog.member_action(
            i, self.token, "review", answers=[field.value.strip() for field in self.answers]
        )

    async def on_error(self, i, error):
        if isinstance(error, ValueError):
            await send_private(i, str(error))
        else:
            await report_error(i, error)


class Deny(discord.ui.Modal, title="Deny verification"):
    reason = discord.ui.TextInput(
        label="Reason shown to the member",
        max_length=500,
        style=discord.TextStyle.paragraph,
        required=False,
    )

    def __init__(self, cog, token):
        super().__init__()
        self.cog, self.token = cog, token

    async def on_submit(self, i):
        await self.cog.access(i, self.token, staff=True)
        await i.response.send_message(
            view=Decision(self.cog, self.token, i.user.id, "denied", self.reason.value.strip()),
            ephemeral=True,
        )

    async def on_error(self, i, error):
        await report_error(i, error)


class Decision(discord.ui.LayoutView):
    def __init__(self, cog, token, actor, outcome, reason):
        super().__init__(timeout=180)
        self.cog, self.token, self.actor, self.outcome, self.reason = (
            cog,
            token,
            actor,
            outcome,
            reason,
        )
        panel = discord.ui.Container(
            discord.ui.TextDisplay(
                "**CONFIRM VERIFICATION DECISION**\n"
                + (
                    "Assign the verified role, remove the entry role, and approve membership."
                    if outcome == "approved"
                    else "Keep the entry role and deny verification."
                )
                + "\n-# This completed ticket archives 12 hours after the decision.\n"
                + (discord.utils.escape_markdown(reason) if reason else "")
            )
        )
        confirm = discord.ui.Button(
            label="Confirm approval" if outcome == "approved" else "Confirm denial",
            style=discord.ButtonStyle.success
            if outcome == "approved"
            else discord.ButtonStyle.danger,
        )
        cancel = discord.ui.Button(label="Cancel")
        confirm.callback, cancel.callback = self.confirm, self.cancel
        panel.add_item(discord.ui.ActionRow(confirm, cancel))
        self.add_item(panel)

    async def interaction_check(self, i):
        return i.user.id == self.actor

    async def confirm(self, i):
        await i.response.defer(ephemeral=True, thinking=True)
        try:
            await self.cog.decide(i, self.token, self.outcome, self.reason)
            self.stop()
        except ValueError as error:
            await send_private(i, str(error))

    async def cancel(self, i):
        self.stop()
        await i.response.edit_message(view=None, content="Decision cancelled.")
