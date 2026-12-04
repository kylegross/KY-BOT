"""Dashboard setup and prize delivery for the server invite contest."""

import asyncio
import base64
import hashlib
import io
import json
import re
import time
from datetime import UTC, datetime
from html import escape

from aiohttp import web
from PIL import Image

from ky_bot.admin_functions.autoreact.service import parse_emojis
from ky_bot.admin_functions.invite_contest import (
    REGIONS,
    STYLES,
    contest_time,
    defaults,
    png,
    render,
)
from ky_bot.confessions.command import destination
from ky_bot.design.collection import COLOURS, FINISHES
from ky_bot.design.footers import MAX_UPLOAD, read_upload
from ky_bot.design.metallic import PALETTE_FIELDS, parse_palette
from ky_bot.design.typography import text_mask
from ky_bot.leveling.store import MAX_XP

from .command_center import MANAGE, channel_select, color_field, field, form, option, snowflake

PRIZE_TYPES = {
    "xp": "Add XP",
    "role": "Custom Role · winner chooses",
    "gradient": "Custom Gradient · winner chooses",
    "emoji": "Custom Emoji Beside Name · winner chooses",
    "custom": "Add custom prize",
}
PALETTES = {COLOURS[key]: label for key, label in FINISHES.items()}


def contest_service(center):
    activity = center.bot.get_cog("Activity")
    if activity is None:
        raise ValueError("Invite tracking is unavailable.")
    return activity.contests


def choice(name, label, choices, current):
    return (
        f'<label>{label}<select name="{name}">'
        + "".join(option(key, text, key == current) for key, text in choices.items())
        + "</select></label>"
    )


def layout_picker(guild, config, *, fresh=False):
    base = f"{MANAGE}{guild.id}/invite-contest/preview/style-"
    query = "?fresh=1" if fresh else ""
    return (
        f'<fieldset class="contest-layout-picker" data-contest-layouts data-fresh="{int(fresh)}">'
        "<legend>Preview gallery</legend><p>Choose a leaderboard style and preview your palette "
        'across all three.</p><div class="contest-layout-grid">'
        + "".join(
            f'<label><span><input type="radio" name="style" value="{style}"'
            f"{' checked' if config['style'] == style else ''}> {escape(name)}</span>"
            f'<img src="{base}{style}{query}" alt="{escape(name)} sample leaderboard" '
            f'loading="lazy" data-layout-preview="{style}" tabindex="0"></label>'
            for style, name in STYLES.items()
        )
        + "</div></fieldset>"
    )


def palette_editor(config, palettes, *, save_label="Save design"):
    palette = config.get("metallic_palette") or {"base": config["accent"]}
    swatches, editors = [], []
    for key, label in PALETTE_FIELDS.items():
        value = palette.get(key) or ""
        swatches.append(
            f'<button type="button" class="button" data-palette-swatch="{key}">'
            f"<i></i>{label}<span>{value or 'Automatic'}</span></button>"
        )
        editors.append(
            f'<div data-palette-editor="{key}">'
            + color_field(f"metallic_{key}", label, value, optional=True)
            + "</div>"
        )
    finish = config["accent"]
    if config.get("metallic_palette") or finish not in PALETTES:
        preferred = config.get("metallic_palette_name")
        name = (
            preferred
            if palettes.get(preferred) == palette
            else next((name for name, saved in palettes.items() if saved == palette), "")
        )
        finish = f"palette:{name}" if name else "custom"
    named = "".join(
        f'<option value="{escape("palette:" + name)}" '
        f'data-metallic="{escape(json.dumps(saved))}"'
        f"{' selected' if finish == 'palette:' + name else ''}>{escape(name)}</option>"
        for name, saved in palettes.items()
    )
    return (
        '<section class="contest-palette" data-contest-palette><h3>Custom metallic palette</h3>'
        '<label>Accent finish<select name="palette">'
        + "".join(option(value, label, finish == value) for value, label in PALETTES.items())
        + named
        + option("custom", "Create custom colors…", finish == "custom")
        + "</select></label>"
        + '<div class="contest-palette-grid" data-custom-palette>'
        '<div class="contest-swatches" data-contest-swatches hidden>'
        + "".join(swatches)
        + '<p>Choose a swatch to edit it.</p></div><div class="contest-palette-editors">'
        + "".join(editors)
        + '</div><div class="contest-palette-review">'
        '<p class="palette-preview-label">Palette preview</p>'
        '<div class="contest-palette-colors" data-palette-colors hidden>'
        + "".join(
            f'<span data-preview-color="{key}" role="img" aria-label="{label}"></span>'
            for key, label in PALETTE_FIELDS.items()
        )
        + "</div><p>Apply the draft palette to all three examples.</p>"
        '<div class="setting-actions"><button class="button primary" type="button" '
        "data-preview-contest hidden>Preview all styles</button>"
        f'<button class="button" type="submit">{save_label}</button></div>'
        '<p data-design-status role="status"></p></div></div>'
        '<dialog class="contest-enlarged-preview" data-name-palette aria-label="Name this palette">'
        "<h3>Name this color palette</h3><p>Make these colors reusable in this server.</p>"
        '<label>Palette name<input name="palette_name" maxlength="40" '
        'placeholder="Example: Rose Quartz"></label>'
        '<div class="setting-actions"><button class="button" type="button" data-cancel-name>'
        'Cancel</button><button class="button primary" type="button" data-confirm-name>'
        "Save palette</button></div></dialog></section>"
    )


def consolidated_colors(config, palettes):
    from ky_bot.design.embed_styling import validate as validate_styling

    from .styling import editor

    style = config.get("styling")
    if not style:
        preset = next((key for key, color in COLOURS.items() if color == config["accent"]), None)
        overall = (
            dict(
                mode="custom", palette=config.get("metallic_palette") or {"base": config["accent"]}
            )
            if config.get("metallic_palette") or not preset
            else dict(mode=preset, palette=None)
        )
        overrides = {}
        for region in REGIONS:
            if config.get("artwork_palettes", {}).get(region):
                overrides[region] = dict(mode="custom", palette=config["artwork_palettes"][region])
            elif config.get("finishes", {}).get(region):
                overrides[region] = dict(mode=config["finishes"][region], palette=None)
        style = validate_styling(
            dict(version=2, overall=overall, overrides=overrides, saved={}, colors={})
        )
    return editor(
        {"styling": style},
        palettes=palettes,
        targets={
            "overall": "Overall palette",
            "header": "Header artwork & lettering",
            "standings": "Leaderboard",
            "winner": "Winner card",
            "footer": "Footer artwork & lettering",
        },
    ) + (
        '<div class="setting-actions"><button class="button primary" type="submit">'
        "Save design</button></div>"
    )


def artwork_editor(config, palettes):
    def upload(region, label):
        return (
            "<label>" + label + f'<input type="file" name="image_{region}" '
            'accept="image/png,image/jpeg,image/webp"></label>'
            + (
                f'<label class="check"><input type="checkbox" name="reset_{region}">'
                " Restore standard artwork</label>"
                if region in config["art"]
                else ""
            )
        )

    return (
        '<section class="contest-artwork"><h3>Artwork &amp; lettering</h3>'
        "<details><summary><span>Header</span><small>Image · Title</small></summary>"
        + field("title", "Header text", config["title"], 'required maxlength="48"')
        + upload("header", "Header image")
        + "</details><details><summary><span>Leaderboard</span>"
        "<small>Background · Winner card</small></summary>"
        + upload("standings", "Leaderboard background")
        + upload("winner", "Winner card image")
        + "</details><details><summary><span>Footer</span>"
        "<small>Image · Emoji or emblem</small></summary>"
        + upload("footer", "Footer image")
        + field(
            "footer_emoji",
            "Footer emoji",
            config.get("footer_emoji", ""),
            'maxlength="32" placeholder="Blank uses the KY BOT emblem"',
        )
        + upload("emblem", "Custom footer emblem")
        + '</details><label class="check"><input type="checkbox" name="tint_uploads"'
        + (" checked" if config.get("tint_uploads") else "")
        + "> Apply the custom palette to uploaded images</label>"
        '<label class="check"><input type="checkbox" name="framed"'
        + (" checked" if config.get("framed", True) else "")
        + "> Frame the header and footer</label>"
        '<input type="hidden" name="appearance_editor" value="1"></section>'
    )


async def contest_forms(center, guild):
    try:
        service = contest_service(center)
    except ValueError as error:
        return f"<p>{error}</p>"
    contest = await service.get(guild.id)
    config = contest["config"] if contest else defaults()
    palettes = await center.bot.server_settings.repository.get_palettes(guild.id)

    def date(key):
        return (
            datetime.fromtimestamp(contest[key], UTC).strftime("%Y-%m-%dT%H:%M") if contest else ""
        )

    timing = (
        field("starts", "Start (UTC)", date("starts"), 'type="datetime-local" required')
        + field("ends", "End (UTC)", date("ends"), 'type="datetime-local" required')
        + '<label class="check"><input type="checkbox" name="stay"'
        + (" checked" if config["stay"] else "")
        + "> Count only members who stay through the end</label>"
        + "<p>Example: 15 joined and 3 left early. With this on, 12 count. "
        "With it off, 15 count.</p>"
    )
    styles = layout_picker(guild, config)
    settings = (
        timing
        + channel_select(guild, "Leaderboard channel", config["channel"], disable=False)
        + styles
        + consolidated_colors(config, palettes)
        + artwork_editor(config, palettes)
        + choice("limit", "Rankings shown", {3: "Top 3", 5: "Top 5", 10: "Top 10"}, config["limit"])
    )
    cards = [form("settings", "Schedule & Leaderboard", settings, None, upload=True)]
    if contest:
        base = f"{MANAGE}{guild.id}/invite-contest/preview/"
        images = "".join(
            f'<img src="{base}{region}" alt="{label}" loading="lazy">'
            for region, label in (
                ("header", "Contest header"),
                ("standings", "Sample standings"),
                ("footer", "Contest footer"),
            )
        )
        saved_preview = (
            '<details class="setting contest-preview contest-disclosure">'
            "<summary><span>Preview saved design</span></summary>"
            f"{images}</details>"
        )
        if time.time() >= contest["ends"]:
            new_config = config | {"art": {}}
            new_settings = settings.replace(styles, layout_picker(guild, new_config, fresh=True), 1)
            new_settings = new_settings.replace(
                artwork_editor(config, palettes), artwork_editor(new_config, palettes), 1
            )
            new_settings = new_settings.replace(
                consolidated_colors(config, palettes),
                consolidated_colors(config, palettes),
                1,
            )
            cards.append(
                form(
                    "new",
                    "Start Another Contest",
                    new_settings,
                    None,
                    upload=True,
                )
            )
        link = (
            '<a class="button dark-silver" href="https://discord.com/channels/'
            f'{guild.id}/{contest["post_channel"]}/{contest["message"]}">View in Server</a>'
            if contest["message"]
            else ""
        )
        for index, prize in enumerate(
            config["prizes"]
            + (
                [
                    dict(
                        place=1,
                        kind="xp",
                        amount=500,
                        role="",
                        custom="",
                        primary="#E8C47C",
                        secondary="#B085EC",
                    )
                ]
                if len(config["prizes"]) < 5
                else []
            )
        ):
            fields = (
                f'<input type="hidden" name="index" value="{index}">'
                + choice(
                    "place",
                    "Placement",
                    {0: "All qualifying inviters", 1: "1st", 2: "2nd", 3: "3rd"},
                    prize["place"],
                )
                + choice("kind", "Prize type", PRIZE_TYPES, prize["kind"])
                + '<div data-prize-for="xp">'
                + field("amount", "XP amount", prize["amount"], 'type="number" min="1"')
                + '</div><div data-prize-for="custom">'
                + field("custom", "Custom prize description", prize["custom"], 'maxlength="100"')
                + '</div><p data-prize-for="role gradient">The winner chooses their own role name, '
                "colors through a private prize claim. Role icons are a separate prize. "
                "Each winner gets a "
                "separate personal role. They can use /claim-prize if their DMs are closed.</p>"
                '<p data-prize-for="emoji">The winner chooses a role icon beside their name '
                "in messages. Requires Discord role-icon support in the server. "
                "They can use /claim-prize if their DMs are closed.</p>"
            )
            if index < len(config["prizes"]):
                fields += (
                    '<label class="check"><input type="checkbox" name="remove">'
                    " Remove prize</label>"
                )
            prize_title = "Add prize" if index == len(config["prizes"]) else f"Prize {index + 1}"
            cards.append(
                '<details class="setting contest-disclosure"><summary>'
                f"<span>{prize_title}</span><small>{len(config['prizes'])} of 5 configured</small>"
                '</summary><form method="post">'
                f'<input type="hidden" name="action" value="prize">{fields}'
                '<div class="setting-actions"><button class="button primary" '
                'type="submit">Save prize</button></div></form></details>'
            )
        if len(config["prizes"]) >= 5:
            cards.append(
                "<p>Prize limit reached. Edit or remove an existing prize to make room.</p>"
            )
        cards.append(saved_preview)
        if time.time() >= contest["ends"] and config["prizes"]:
            cards.append(
                form(
                    "award",
                    "Final Rewards",
                    "<p>Custom prizes are fulfilled by an admin.</p>",
                    "Award configured rewards",
                )
            )
        cards.append(
            '<form method="post" class="setting-actions publish-actions">'
            '<input type="hidden" name="action" value="publish">'
            f"{link}"
            '<button class="button primary" type="submit">'
            "Publish or refresh leaderboard</button></form>"
        )
    return '<div class="contest-settings">' + "".join(cards) + "</div>"


async def contest_preview(center, guild, region, *, accent=None, framed=None, fresh=False):
    style = region.removeprefix("style-") if region.startswith("style-") else None
    if (style is not None and style not in STYLES) or (
        style is None and region not in ("header", "standings", "footer")
    ):
        raise web.HTTPNotFound()
    contest = None if fresh and style else await contest_service(center).get(guild.id)
    if not contest and not style:
        raise web.HTTPNotFound()
    config = dict(contest["config"] if contest else defaults())
    if style:
        config["style"] = style
        if accent is not None:
            try:
                config["accent"] = hex_color(accent)
            except ValueError as error:
                raise web.HTTPBadRequest(text=str(error)) from error
        if framed is not None:
            config["framed"] = framed == "1"
    if style:
        image = await asyncio.to_thread(layout_thumbnail, config, preview_members())
    else:
        images = await asyncio.to_thread(render, config, preview_members())
        image = images[region]
    return web.Response(body=image, content_type="image/png")


def preview_members():
    from types import SimpleNamespace

    return [
        (
            index,
            SimpleNamespace(display_name=name, name=f"Member {index}"),
            score,
            score + 2,
            3,
            None,
        )
        for index, (name, score) in enumerate(
            (("✧ Nóva ✧", 15), ("𝙀𝙘𝙝𝙤", 12), ("月影", 10), ("Raven 👩🏽‍💻", 8)), 1
        )
    ]


async def draft_preview(center, guild, fields):
    try:
        contest = await contest_service(center).get(guild.id)
        config = defaults() if not contest or fields.get("action") == "new" else contest["config"]
        selection = await selected_palette(center, guild.id, fields)
        artwork = await selected_artwork_palettes(center, guild.id, fields)
        config = await asyncio.to_thread(
            appearance_config, config, fields, guild, selection, artwork
        )
        sample = preview_members()
        images = await asyncio.to_thread(
            lambda: {
                style: base64.b64encode(
                    layout_thumbnail(config | {"style": style}, sample)
                ).decode()
                for style in STYLES
            }
        )
    except ValueError as error:
        return web.json_response({"error": str(error)}, status=400)
    return web.json_response(images)


def layout_thumbnail(config, sample):
    rendered = render(config, sample)
    images = [
        Image.open(io.BytesIO(rendered[region])).convert("RGB")
        for region in ("header", "standings", "footer")
    ]
    thumbnail = Image.new("RGB", (images[0].width, sum(image.height for image in images) + 24))
    y = 0
    for image in images:
        thumbnail.paste(image, (0, y))
        y += image.height + 12
    thumbnail.thumbnail((1000, 660), Image.Resampling.LANCZOS)
    return png(thumbnail)


def reward_role(guild, role):
    return (
        role is not None
        and guild.me is not None
        and not role.is_default()
        and not role.managed
        and not role.permissions.administrator
        and role < guild.me.top_role
    )


def hex_color(value):
    value = "#" + value.strip().removeprefix("#")
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
        raise ValueError("Choose a six-digit hex color.")
    return value.upper()


async def selected_palette(center, guild_id, fields):
    finish = fields.get("palette", "")
    if not isinstance(finish, str) or not finish.startswith("palette:"):
        return None
    name = finish.removeprefix("palette:")
    palettes = await center.bot.server_settings.repository.get_palettes(guild_id)
    if name not in palettes:
        raise ValueError("Choose a palette saved in this server.")
    return name, palettes[name]


async def selected_artwork_palettes(center, guild_id, fields):
    selections = {}
    for region in REGIONS:
        value = fields.get(f"finish_{region}", "")
        if isinstance(value, str) and value.startswith("palette:"):
            selections[region] = await selected_palette(center, guild_id, {"palette": value})
    return selections


def appearance_config(config, fields, guild, selection=None, artwork=None):
    if fields.get("styling"):
        from ky_bot.design.embed_styling import resolve
        from ky_bot.design.embed_styling import validate as validate_styling

        style = validate_styling(fields["styling"])
        proxy = fields.copy()
        proxy.pop("styling", None)
        _, palette, accent = resolve(style)
        proxy["palette"] = "custom" if palette else accent
        proxy["appearance_editor"] = "1"
        custom_art = {}
        for region in REGIONS:
            item = style["overrides"].get(region)
            if item and item["mode"] != "inherit":
                finish, region_palette, _ = resolve(style, region)
                proxy["finish_" + region] = finish
                if region_palette:
                    custom_art[region] = ("Custom", region_palette)
            else:
                proxy["finish_" + region] = "accent"
        result = appearance_config(
            config, proxy, guild, ("Custom", palette) if palette else None, custom_art
        )
        result["styling"] = style
        result["metallic_palette_name"] = None
        return result
    title = str(fields.get("title", "")).strip()
    if not title or len(title) > 48:
        raise ValueError("Use a title with 1–48 characters.")
    text_mask(title, role="display", size=58)
    finish = fields.get("palette", "")
    changes = dict(title=title, framed="framed" in fields)
    if "appearance_editor" not in fields:
        accent = str(fields.get("accent", "")) if finish == "custom" else str(finish)
        return config | changes | {"accent": hex_color(accent), "metallic_palette": None}
    metallic = None
    palette_name = None
    if selection:
        palette_name, metallic = selection
        accent = metallic["base"]
    elif finish == "custom":
        metallic = parse_palette({key: fields.get(f"metallic_{key}") for key in PALETTE_FIELDS})
        accent = metallic["base"]
    elif finish in PALETTES:
        accent = finish
    else:
        raise ValueError("Choose an accent finish.")
    emoji = str(fields.get("footer_emoji", "")).strip()
    if emoji:
        emojis = parse_emojis(emoji, guild)
        if len(emojis) != 1 or emojis[0].startswith("<"):
            raise ValueError("Enter one standard footer emoji, or upload a custom footer emblem.")
        emoji = emojis[0]
    art = dict(config["art"])
    finishes = dict(config.get("finishes", {}))
    artwork = artwork or {}
    artwork_palettes = {}
    artwork_palette_names = {}
    for region in (*REGIONS, "emblem"):
        if f"reset_{region}" in fields:
            art.pop(region, None)
        elif isinstance(upload := fields.get(f"image_{region}"), web.FileField) and upload.filename:
            image = read_upload(upload.file.read(MAX_UPLOAD + 1), icon=region == "emblem")
            image.thumbnail((1600, 1000), Image.Resampling.LANCZOS)
            art[region] = base64.b64encode(png(image)).decode("ascii")
        if region in REGIONS:
            region_finish = fields.get(f"finish_{region}", "accent")
            if region in artwork:
                artwork_palette_names[region], artwork_palettes[region] = artwork[region]
                finishes.pop(region, None)
            elif region_finish == "accent":
                finishes.pop(region, None)
            elif region_finish in FINISHES:
                finishes[region] = region_finish
            else:
                raise ValueError("Choose a supported artwork finish.")
    return (
        config
        | changes
        | dict(
            accent=accent,
            metallic_palette=metallic,
            metallic_palette_name=palette_name,
            artwork_palettes=artwork_palettes,
            artwork_palette_names=artwork_palette_names,
            footer_emoji=emoji,
            art=art,
            finishes=finishes,
            tint_uploads="tint_uploads" in fields,
        )
    )


async def save_contest(center, guild, fields, action):
    service = contest_service(center)
    if action == "publish":
        contest = await service.get(guild.id)
        if not contest:
            raise ValueError("Save the contest first.")
        destination(guild, contest["config"]["channel"])
        await service.publish(guild, force=True)
        return
    async with service.lock(guild.id):
        contest = await service.get(guild.id)
        config = contest["config"] if contest else defaults()
        if action in ("settings", "new"):
            try:
                starts, ends = (contest_time(fields[key]) for key in ("starts", "ends"))
                limit = int(fields["limit"])
            except (KeyError, TypeError, ValueError, OverflowError):
                raise ValueError("Choose valid contest dates and a ranking limit.") from None
            style = fields.get("style")
            if starts >= ends or style not in STYLES or limit not in (3, 5, 10):
                raise ValueError("Choose valid contest dates and a leaderboard style.")
            channel = snowflake(fields.get("channel"))
            destination(guild, channel)
            if action == "new":
                config = defaults()
            elif (
                contest and time.time() >= contest["ends"] and ("stay" in fields) != config["stay"]
            ):
                raise ValueError("Scoring cannot change after the contest ends.")
            selection = await selected_palette(center, guild.id, fields)
            artwork = await selected_artwork_palettes(center, guild.id, fields)
            config = await asyncio.to_thread(
                appearance_config, config, fields, guild, selection, artwork
            )
            config.update(
                style=style,
                channel=channel,
                limit=limit,
                stay="stay" in fields,
            )
            if fields.get("palette") == "custom" and "appearance_editor" in fields:
                name = " ".join(str(fields.get("palette_name", "")).split())
                await center.bot.server_settings.repository.add_palette(
                    guild.id, name, config["metallic_palette"]
                )
                config["metallic_palette_name"] = name
            await service.save(guild.id, starts, ends, config, replace=action == "new")
            from .styling import save_palettes

            await save_palettes(center.bot, guild.id, config.get("styling"))
            return
        if not contest:
            raise ValueError("Save the contest first.")
        if action == "award":
            await award(center.bot, guild, service, contest)
            return
        if action == "art":
            region = fields.get("region")
            finish = fields.get("finish")
            if region not in REGIONS or finish not in (FINISHES.keys() | {"accent"}):
                raise ValueError("Choose a leaderboard background and finish.")
            finishes = config.setdefault("finishes", {})
            if finish == "accent":
                finishes.pop(region, None)
            else:
                finishes[region] = finish
            if "reset" in fields:
                config["art"].pop(region, None)
            elif isinstance(upload := fields.get("artwork"), web.FileField) and upload.filename:
                raw = upload.file.read(MAX_UPLOAD + 1)
                image = read_upload(raw)
                image.thumbnail((1600, 1000))
                config["art"][region] = base64.b64encode(png(image)).decode("ascii")
        elif action == "prize":
            if time.time() >= contest["ends"]:
                raise ValueError("Prizes are locked once the contest ends.")
            save_prize(guild, config, fields)
        else:
            raise ValueError("Choose a contest settings action.")
        await service.save(guild.id, contest["starts"], contest["ends"], config)


def save_prize(guild, config, fields):
    try:
        index, place = int(fields["index"]), int(fields["place"])
    except (KeyError, ValueError, TypeError):
        raise ValueError("Choose a prize and placement.") from None
    prizes = config["prizes"]
    if not 0 <= index <= len(prizes) or place not in (0, 1, 2, 3):
        raise ValueError("Choose a prize and placement.")
    if "remove" in fields and index < len(prizes):
        prizes.pop(index)
        return
    kind = fields.get("kind")
    if index == len(prizes) and len(prizes) >= 5:
        raise ValueError(
            "A contest can have up to five prizes. Remove a prize before adding another."
        )
    if kind not in PRIZE_TYPES:
        raise ValueError("Choose a prize type.")
    prize = dict(
        id=prizes[index]["id"] if index < len(prizes) else new_prize_id(),
        place=place,
        kind=kind,
        amount=500,
        role="",
        custom="",
        primary="#E8C47C",
        secondary="#B085EC",
    )
    if kind == "xp":
        try:
            prize["amount"] = int(fields["amount"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("Enter a valid XP amount.") from None
        if not 1 <= prize["amount"] <= MAX_XP:
            raise ValueError("Enter a valid XP amount.")
    elif kind == "custom":
        prize["custom"] = str(fields.get("custom", "")).strip()
        if not 1 <= len(prize["custom"]) <= 100:
            raise ValueError("Enter a prize description with 1–100 characters.")
    else:
        prize.update(role="", primary="", secondary="", winner_customizes=True)
    prizes[index : index + 1] = [prize]


def new_prize_id():
    from uuid import uuid4

    return uuid4().hex


async def award(bot, guild, service, contest):
    if time.time() < contest["ends"]:
        raise ValueError("Wait for the contest to end before awarding prizes.")
    standings = await service.standings(contest)
    for prize in contest["config"]["prizes"]:
        kind = prize["kind"]
        if kind == "custom":
            continue
        place = prize["place"]
        recipients = standings[place - 1 : place] if place else standings
        if kind in {"role", "gradient", "emoji"}:
            prizes = bot.get_cog("InvitePrizes")
            if prizes is None:
                raise ValueError("Private prize claims are temporarily unavailable.")
            for member_id, *_ in recipients:
                await prizes.offer(guild, contest, prize, member_id)
            continue
        for member_id, *_ in recipients:
            if kind == "xp":
                leveling = bot.get_cog("Leveling")
                if leveling is None:
                    raise ValueError("Leveling is unavailable.")
                identifier = f"invite:{contest['token']}:{prize['id']}:{member_id}"
                operation = int.from_bytes(hashlib.sha256(identifier.encode()).digest()[:8], "big")
                operation = -(operation >> 1) - 1
                await leveling.store.adjust(
                    guild.id,
                    member_id,
                    "add",
                    prize["amount"],
                    actor=bot.user.id,
                    operation=operation,
                )
