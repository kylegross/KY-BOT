"""Leveling's full-width dashboard forms and native card previews."""

import asyncio
import base64
import json
from html import escape
from urllib.parse import urlencode

import discord

from ky_bot.design.menu_design import profile_for, render_menu
from ky_bot.leveling.store import MAX_LEVEL, MAX_XP, level_for
from ky_bot.leveling.styling import TARGETS, seed

from . import ROOT
from .channel_picker import channel_picker
from .checklist_editor import actions, button, hidden, toggle
from .custom_embeds import field
from .leveling import EXCLUSION_TYPES, VIEWS
from .roles import select
from .styling import editor as styling_editor
from .ticket_editor import fold


def navigation(view):
    return (
        '<nav class="role-rail embed-navigation leveling-navigation" aria-label="Leveling views">'
        + "".join(
            f'<a class="button" href="?view={key}"'
            f"{' aria-current=page' if key == view else ''}>{label}</a>"
            for key, label in VIEWS.items()
        )
        + "</nav>"
    )


def label(channel):
    return {
        discord.ChannelType.text: "#",
        discord.ChannelType.voice: "Voice · ",
        discord.ChannelType.forum: "Forum · ",
        discord.ChannelType.stage_voice: "Stage · ",
    }.get(channel.type, "") + channel.name


def roles(guild, name, title, selected="", *, rewards=False):
    choices = [("", "Choose a role")]
    for role in sorted(guild.roles, key=lambda role: role.position, reverse=True):
        if role.is_default() or (rewards and role.managed):
            continue
        choices.append((str(role.id), role.name))
    return select(name, title, choices, selected)


def chips(name, selected, catalog):
    return (
        f'<div class="leveling-chips" data-leveling-chips="{name}">'
        + "".join(
            hidden(name, value)
            + f'<span class="leveling-chip">{escape(catalog.get(value, str(value)))}'
            f'<button class="button" type="button" data-remove-exclusion="{name}:{value}" '
            f'aria-label="Remove {escape(catalog.get(value, str(value)), quote=True)}">'
            "×</button></span>"
            for value in selected
        )
        + "</div>"
    )


def numeric(name, title, value, minimum, maximum):
    return (
        f'<label>{title}<input name="{name}" type="number" min="{minimum}" max="{maximum}" '
        + f'value="{value}" required></label>'
    )


def setup(guild, config):
    channel_catalog = {
        channel.id: label(channel) for channel in guild.channels if channel.type in EXCLUSION_TYPES
    }
    role_catalog = {role.id: role.name for role in guild.roles}
    return (
        fold(
            "Leveling Status",
            toggle("enabled", "Enable XP earning in this server", config["enabled"])
            + '<p class="settings-help">Turning this off pauses earning. Existing XP, rankings '
            "and reward roles are kept.</p>",
            opened=True,
            group="leveling-settings",
        )
        + fold(
            "Message XP",
            toggle(
                "message_enabled",
                "Members earn XP from eligible messages",
                config["message_enabled"],
            )
            + numeric("message_min", "Minimum XP per message", config["message_min"], 1, 1000)
            + numeric("message_max", "Maximum XP per message", config["message_max"], 1, 1000)
            + numeric(
                "message_cooldown",
                "Cooldown per member · seconds",
                config["message_cooldown"],
                5,
                86400,
            )
            + '<p class="settings-help">Bots, commands, repeated messages and checklist activity '
            "earn no XP.</p>",
            group="leveling-settings",
        )
        + fold(
            "Voice XP",
            toggle(
                "voice_enabled", "Members earn XP while eligible in voice", config["voice_enabled"]
            )
            + numeric("voice_xp", "XP per interval", config["voice_xp"], 1, 1000)
            + numeric("voice_interval", "Interval · seconds", config["voice_interval"], 30, 86400)
            + '<p class="settings-help">Requires two eligible people, unmuted and undeafened. '
            "AFK channels are excluded.</p>",
            group="leveling-settings",
        )
        + fold(
            "Excluded Channels",
            channel_picker(
                guild,
                "Channel to exclude",
                name="channel_picker",
                channels=[channel for channel in guild.channels if channel.type in EXCLUSION_TYPES],
                placeholder="Choose a channel",
                labeler=label,
            )
            + actions(
                '<button class="button" type="button" data-add-exclusion="excluded_channels">'
                "Add exclusion</button>"
            )
            + chips("excluded_channels", config["excluded_channels"], channel_catalog)
            + '<p class="settings-help">Up to 25 channels. Exclusions cover their threads '
            "and affect future XP only.</p>",
            group="leveling-settings",
        )
        + fold(
            "Excluded Roles",
            roles(guild, "role_picker", "Role to exclude")
            + actions(
                '<button class="button" type="button" data-add-exclusion="excluded_roles">'
                "Add exclusion</button>"
            )
            + chips("excluded_roles", config["excluded_roles"], role_catalog)
            + '<p class="settings-help">Up to 25 roles. Members with an excluded role '
            "do not earn XP.</p>",
            group="leveling-settings",
        )
        + '<p class="settings-help">Level 1: 100 total XP · Level 2: 300 · Level 3: 600.</p>'
    )


def rewards(guild, config):
    catalog = {
        str(role.id): role.name
        for role in guild.roles
        if not role.is_default() and not role.managed
    }
    return (
        hidden(
            "rewards", json.dumps({level: str(role) for level, role in config["rewards"].items()})
        )
        + f'<div data-role-catalog="{escape(json.dumps(catalog), quote=True)}" '
        "data-leveling-rewards></div>"
        + fold(
            "Add or Update Reward",
            numeric("reward_level", "Required level · 1–10,000", "", 1, MAX_LEVEL).replace(
                " required", ""
            )
            + roles(guild, "reward_role", "Reward role", rewards=True)
            + '<p class="settings-help">Rewards accumulate and are checked on the next XP award. '
            "Choose a role below KY BOT; the bot needs Manage Roles. Up to 25 rewards. "
            "Removing a reward keeps roles members already received.</p>"
            + actions(
                '<button class="button" type="button" data-leveling-add-reward>'
                "Add to draft</button>"
            ),
            opened=True,
            group="leveling-settings",
        )
    )


async def messages(controller, guild, config, state):
    repository = controller.center.bot.server_settings.repository
    palettes, (_, colors) = await asyncio.gather(
        repository.get_palettes(guild.id), repository.get_colors(guild.id)
    )
    style = seed(config["card_styling"], palettes, colors)
    return (
        '<p class="settings-help">Member-facing level-up message · sample data</p>'
        "<div data-leveling-preview>"
        + await controller.card_preview(config)
        + "</div>"
        + fold(
            "Announcement Delivery",
            toggle("announcements", "Send level-up messages", state["announcements"])
            + channel_picker(
                guild,
                "Announcement channel",
                [config["announcement_channel"]],
                name="announcement_channel",
                placeholder="Choose a text channel",
            )
            + '<p class="settings-help">Turning off announcements clears their destination '
            "and keeps XP earning on. KY BOT needs permission to send messages and images.</p>",
            opened=True,
            group="leveling-settings",
        )
        + fold(
            "Message &amp; Card Text",
            field("card_title", "Card heading", config["card_title"], maximum=40)
            + '<p class="settings-help">The lotus and LEVEL number are added automatically.</p>'
            + field(
                "announcement_text",
                "Message above the card",
                config["announcement_text"],
                maximum=500,
                multiline=True,
            )
            + '<p class="settings-help">Use {mention}, {name} and {level}. '
            "Role rewards are not announced.</p>",
            group="leveling-settings",
        )
        + fold(
            "Card Layout",
            numeric("card_height", "Card height · pixels", config["card_height"], 300, 420)
            + numeric("title_size", "Heading size", config["title_size"], 40, 80)
            + numeric("name_size", "Member name size", config["name_size"], 60, 110),
            group="leveling-settings",
        )
        + hidden("styling_changed", "0")
        + styling_editor(dict(styling=style), targets=TARGETS)
    )


async def configuration(controller, guild, view, draft, state, source):
    config = state["config"]
    catalog = dict(
        channels={str(c.id): label(c) for c in guild.channels if c.type in EXCLUSION_TYPES},
        roles={str(r.id): r.name for r in guild.roles},
    )
    content = (
        setup(guild, config)
        if view == "setup"
        else rewards(guild, config)
        if view == "rewards"
        else (await messages(controller, guild, config, state))
    )
    return (
        f'<form method="post" data-leveling-config data-leveling-view="{view}" '
        f'data-exclusion-catalog="{escape(json.dumps(catalog), quote=True)}">'
        + hidden("view", view)
        + hidden("source", source)
        + hidden("draft_revision", draft["revision"] if draft else "")
        + content
        + actions(
            (
                button("Discard private draft", "discard", formnovalidate="formnovalidate")
                if draft
                else ""
            )
            + button("Save Draft", "draft")
            + button(
                "Save & Apply Rewards" if view == "rewards" else "Save & Apply",
                "apply",
                primary=True,
            )
        )
        + "</form>"
    )


async def leaderboard(controller, guild, ranking):
    page, total, records = ranking
    _, profiles = await controller.center.bot.server_settings.repository.get_designs(guild.id)
    profile = profile_for(profiles, "settings:leveling") | dict(title="LEADERBOARD")
    header, footer = await asyncio.to_thread(render_menu, profile, "LEADERBOARD")

    def image(raw):
        return "data:image/png;base64," + base64.b64encode(raw).decode()

    rows = (
        "".join(
            '<div class="leveling-rank"><span><img class="leveling-rank-number" '
            f'src="{ROOT}lettering?text={page * 10 + index}" alt="{page * 10 + index}"> '
            + escape(getattr(guild.get_member(ident), "display_name", f"Member {ident}"))
            + f"</span><span>Level {level_for(xp)} · {xp:,} XP</span></div>"
            for index, (ident, xp) in enumerate(records, 1)
        )
        or '<div class="leveling-empty">No XP earned yet.</div>'
    )
    controls = ""
    for label_text, dest, disabled in (
        ("Previous", page - 1, page == 0),
        ("Next", page + 1, (page + 1) * 10 >= total),
    ):
        controls += (
            '<button class="button" disabled>' + label_text + "</button>"
            if disabled
            else (
                '<a class="button" href="?'
                + urlencode(dict(view="leaderboard", page=dest))
                + '">'
                + label_text
                + "</a>"
            )
        )
    return (
        '<div class="role-message-preview leveling-leaderboard">'
        f'<img src="{image(header)}" alt="KY BOT leaderboard header">'
        + rows
        + f'<img src="{image(footer)}" alt="KY BOT leaderboard footer"></div>'
        + f'<p class="settings-help">{total:,} ranked members · '
        f"Page {page + 1} of {max(1, (total + 9) // 10)}</p>"
        + actions(
            controls
            + f'<a class="button" href="?view=leaderboard&amp;page={page}">Refresh rankings</a>'
        )
        + '<p class="settings-help">Rankings show 10 members per page. Total XP = 50 × level × '
        "(level + 1). Level 10: 5,500 total XP.</p>"
    )


def member_editor(guild, member, xp):
    options = [("", "Choose a server member")] + [
        (str(m.id), m.display_name)
        for m in sorted(getattr(guild, "members", []), key=lambda m: m.display_name.casefold())
        if not m.bot
    ]
    if member and str(member.id) not in dict(options):
        options.append((str(member.id), member.display_name))
    load = (
        '<form method="get" data-leveling-member-load>'
        + hidden("view", "members")
        + select("member", "Member", options, member.id if member else "")
        + field("member_id", "Or enter a member ID", "", maximum=20)
        + actions('<button class="button" type="submit">Load / refresh member</button>')
        + "</form>"
    )
    summary = (
        '<p class="leveling-member-summary">'
        + escape(member.display_name)
        + f" · {xp:,} XP · Level {level_for(xp)}</p>"
        if member
        else '<p class="settings-help">Choose a member to view their XP and level.</p>'
    )
    return (
        fold("Select Member", load + summary, opened=True, group="leveling-member")
        + '<form method="post" data-leveling-adjustment>'
        + hidden("member", member.id if member else "")
        + fold(
            "Adjust Member XP",
            select(
                "adjustment",
                "Adjustment",
                [("add", "Add XP"), ("remove", "Remove XP"), ("level", "Set level")],
                "add",
            )
            + numeric("amount", "XP amount · 1–5,000,500,000", "", 1, MAX_XP)
            + '<p class="settings-help">Admin corrections work while earning is paused. '
            "Removing XP stops at zero. Set level uses its exact XP starting point. "
            "Eligible reward "
            "roles can be granted on an increase; existing roles are kept. "
            "No public level-up message is sent.</p>"
            + actions(
                button("Review adjustment", "review-adjustment", disabled="disabled")
                if not member
                else button("Review adjustment", "review-adjustment")
            ),
            opened=True,
            group="leveling-adjustment",
        )
        + "</form><div data-leveling-review></div>"
    )


def adjustment_review(guild, member, token, value):
    return (
        '<form method="post" class="leveling-confirm" data-leveling-confirm>'
        + hidden("action", "confirm-adjustment")
        + hidden("review", token)
        + "<p>"
        + escape(member.display_name)
        + f": {value['before']:,} → <strong>{value['after']:,} XP</strong> · "
        f'Level {level_for(value["after"])}.</p><p class="settings-help">'
        "Eligible reward roles may be granted. Existing roles are kept; no public announcement "
        "is sent. This review expires in ten minutes.</p>"
        + '<label class="check"><input type="checkbox" name="confirm" value="adjust" required>'
        "Confirm this adjustment for this member</label>"
        + actions(
            '<button class="button" type="button" data-leveling-cancel-review>Cancel</button>'
            '<button class="button primary" type="submit">Confirm adjustment</button>'
        )
        + "</form>"
    )
