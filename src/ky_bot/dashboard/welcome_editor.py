"""Welcome setup forms using the dashboard's shared controls and appearance vocabulary."""

import html
import json
import re

from ky_bot.design.controls import FIELD_STYLES
from ky_bot.design.typography import HEADING_LAYOUTS
from ky_bot.verification.model import PANELS, design

from . import ROOT
from .channel_picker import channel_picker
from .role_editor import artwork, emojis, section
from .roles import role_picker, select
from .welcome import PANEL_KEYS, editable

escape = html.escape
STEPS = (
    ("Channels", "Entry options & channels", "Choose the entry checks and member destinations."),
    (
        "Roles & Rules",
        "Roles, rules & access",
        "Choose access roles, entry checks, and optional server rules.",
    ),
    (
        "Questions & Tickets",
        "Questions & ticket behavior",
        "Add intake questions and configure staff tools and reminders.",
    ),
    ("Panel Design", "Customize your panels", "Edit each panel below its live preview."),
    (
        "Options & Publish",
        "On/off controls & publishing",
        "Choose optional private logging, then publish your setup.",
    ),
)


def field(name, label, value="", *, maximum=250):
    return (
        f'<label>{label}<input name="{name}" '
        f'value="{escape(str(value or ""), quote=True)}" maxlength="{maximum}"></label>'
    )


def area(name, label, value="", *, maximum=3500, rows=4):
    return (
        f'<label>{label}<textarea name="{name}" maxlength="{maximum}" rows="{rows}">'
        f"{escape(str(value or ''))}</textarea></label>"
    )


def toggle(name, label, value):
    return (
        f'<label class="check"><input type="checkbox" name="{name}"'
        f"{' checked' if value else ''}>{label}</label>"
    )


def channel(guild, key, label, value):
    return channel_picker(
        guild, label, [value] if value else (), name="config." + key, placeholder="Not selected"
    )


def roles(guild, key, label, value):
    if isinstance(value, list):
        return role_picker(guild, "config." + key, label, value)
    choices = [("", "Choose a role…")] + [
        (str(role.id), role.name)
        for role in sorted(guild.roles, key=lambda role: role.position, reverse=True)
        if not role.is_default() and not role.managed
    ]
    return select("config." + key, label, choices, str(value) if value else "")


def fold(title, hint, content, *, opened=False):
    return section(title, hint, content, opened=opened, name="welcome-settings")


def panel_editor(guild, spec, panel_key, palettes=None):
    from .styling import editor as styling_editor

    appearance = spec["appearance"]
    content = field(
        "panel.appearance.header_title",
        "Header text · displayed in all caps",
        appearance["header_title"],
        maximum=80,
    )
    content += area(
        "panel.introduction",
        "Centered italic KY BOT description below header",
        spec["introduction"],
        maximum=250,
        rows=2,
    )
    content += field(
        "panel.appearance.title", "Message title · optional", appearance["title"], maximum=200
    )
    if panel_key in {"rules", "entry_rules"}:
        content += (
            '<p class="welcome-help">This is the same rules list used in onboarding and '
            "the optional permanent rules post. Numbering is added automatically.</p>"
            "<div data-panel-rules-host></div>"
        )
    else:
        content += area("panel.appearance.body", "Message", appearance["body"])
    content += (
        '<p class="welcome-help">Placeholders: {member}, {server_name}, '
        "{entry_role}, {verified_role}, {welcome_channel}, "
        "{initial_channel}, {roles_channel}.</p>"
    )
    content += (
        '<div data-welcome-sections></div><button class="button" '
        'type="button" data-add-section>Add custom section</button>'
    )
    result = fold(
        "Content & sections", "Message · Description · Custom sections", content, opened=True
    )
    for kind in ("header", "footer"):
        controls = artwork(spec, kind, {})
        controls = (
            controls.replace('name="menu.', 'name="panel.')
            .replace("data-role-upload", "data-welcome-upload")
            .replace("data-role-remove-image", "data-welcome-remove-image")
        )
        controls = re.sub(r"<label>Palette name · optional<input.*?</label>", "", controls)
        controls = re.sub(
            r"<label>Saved metallic palette<select.*?</label>", "", controls, flags=re.S
        )
        result += fold(kind.title(), "Artwork · Lettering · Frame · Custom colors", controls)
    text = ""
    for key, label in (
        ("title_style", "Title style"),
        ("body_style", "Message style"),
        ("footer_style", "Footer text style"),
    ):
        text += select("panel.appearance." + key, label, FIELD_STYLES.items(), appearance[key])
    for key, label in (
        ("line_layout", "Default lettering layout"),
        ("title_line_layout", "Title layout"),
        ("body_line_layout", "Message lettering layout"),
        ("footer_line_layout", "Footer lettering layout"),
    ):
        text += select(
            "panel.appearance." + key,
            label,
            [("", "Follow default"), *HEADING_LAYOUTS.items()],
            appearance[key] or "",
        )
    result += fold("Typography", "Text styles and lettering layouts", text)
    result += styling_editor(appearance, "panel.appearance.styling", palettes)
    choices = [("", "No emoji"), *emojis(guild)]
    button = field("panel.button_label", "Primary button label", spec["button_label"], maximum=80)
    button += select(
        "panel.button_emoji", "Primary button emoji", choices, spec["button_emoji"] or ""
    )
    button += select(
        "panel.button_color",
        "Button style",
        [(key, key.title()) for key in ("secondary", "primary", "success", "danger")],
        spec["button_color"],
    )
    button += field("panel.ack_label", "Rules acknowledgment label", spec["ack_label"], maximum=80)
    if panel_key == "approved":
        button = field(
            "panel.roles_button_label",
            "After approval · role-selection button label (no icon)",
            spec["roles_button_label"],
            maximum=80,
        )
    if panel_key == "rules":
        button = '<p class="welcome-help">This public reference post has no agreement button.</p>'
    elif panel_key == "entry_rules":
        button = field("panel.ack_label", "Agreement button label", spec["ack_label"], maximum=80)
        button += select(
            "panel.button_emoji", "Agreement button emoji", choices, spec["button_emoji"] or ""
        )
        button += select(
            "panel.button_color",
            "Button style",
            [(key, key.title()) for key in ("secondary", "primary", "success", "danger")],
            spec["button_color"],
        )
    result += fold("Buttons", "Labels · Emoji selection · Style", button)
    return result


def editor(guild, config, revision, source, palettes=None):
    value = editable(config)
    settings = []
    channels = channel(
        guild, "initial_channel", "Initial welcome channel", config["initial_channel"]
    )
    channels += channel(guild, "channel", "Read rules & verify destination", config["channel"])
    channels += channel(
        guild,
        "role_channel",
        "Role-selection destination · after verification",
        config["role_channel"],
    )
    channels += (
        '<p class="welcome-help">The welcome journey panel reposts on each'
        " join. Its previous copy is removed after the new copy sends "
        "successfully. Members see the role-selection button only after "
        "verification.</p>"
    )
    settings.append(
        fold(
            "Entry options",
            "Rules check · Staff approval · Permanent rules",
            "<div data-initial-entry-options></div>",
            opened=True,
        )
        + fold(
            "Channels & destinations",
            "Initial welcome → Verification → Role selection",
            channels,
            opened=True,
        )
    )

    access = roles(guild, "entry_role", "Entry role on join", config["entry_role"])
    access = (
        toggle("onboarding_enabled", "Welcome onboarding · on/off", config["enabled"])
        + toggle(
            "config.require_staff",
            "Verification step · require staff approval before entry",
            config["require_staff"],
        )
        + toggle(
            "config.require_rules",
            "Rules check · require agreement before entry",
            config["require_rules"],
        )
        + toggle(
            "config.public_rules",
            "Include a permanent rules post when publishing",
            config["public_rules"],
        )
        + access
    )
    access += (
        '<p class="welcome-help">Rules and staff approval are independent options. '
        "With staff approval off, entry is immediate after any enabled rules check. "
        "No ticket or intake questions are required.</p>"
    )
    access += roles(
        guild, "verified_role", "Verified role after verification", config["verified_role"]
    )
    access += roles(guild, "staff_roles", "Verification staff role(s)", config["staff_roles"])
    access += (
        '<div class="setting-actions"><button class="button" type="button"'
        ' data-welcome-action="apply-access">Apply newcomer '
        'access</button><button class="button" type="button" '
        'data-welcome-action="check-access">Check access</button></div><p '
        'class="welcome-help">Apply entry-role access before publishing. '
        "This changes only the selected entry role’s channel "
        "restrictions.</p>"
    )
    rules = "<div data-rules-list-home><div data-rules-list-controls>"
    rules += area(
        "rules_text",
        "Rules · one rule per line",
        "\n".join(value["rules_list"]),
        maximum=3000,
        rows=6,
    )
    rules += select(
        "config.rules_list_style",
        "List format",
        [
            ("bullets", "Bullets"),
            ("numbered", "Numbered list"),
            ("arrows", "Arrows"),
            ("dashes", "Dashes"),
            ("custom", "Custom symbol or emoji"),
            ("plain", "No markers"),
        ],
        config["rules_list_style"],
    )
    rules += field(
        "config.rules_marker",
        "Custom marker · used for custom lists",
        config["rules_marker"],
        maximum=30,
    )
    rules += '</div><p class="welcome-help" data-rules-list-moved hidden>'
    rules += "The same rules list is available in Panel Design → Server Rules.</p></div>"
    rules += (
        '<p class="welcome-help">Private rules open only for the member who clicks '
        "Read the rules in the secondary entry channel. Agreeing grants access when staff review "
        "is off. The permanent post below is an optional public reference.</p>"
        '<div class="setting-actions"><button class="button" type="button" '
        'data-welcome-edit-panel="entry_rules">Customize private rules</button></div>'
    )
    rules += channel(
        guild, "rules_channel", "Optional permanent rules channel", config["rules_channel"]
    )
    rules += (
        '<p class="welcome-help">Keep a permanent rules list members can revisit. '
        "You can publish it without enabling verification.</p>"
        '<div class="setting-actions"><button class="button" type="button" '
        'data-welcome-action="publish-rules">Publish permanent rules</button></div>'
    )
    settings.append(
        fold("Roles & access", "Entry · Verified · Staff", access, opened=True)
        + fold(
            "Server rules", "Multiple rules · List formatting · Optional reference channel", rules
        )
    )

    questions = (
        '<ol class="welcome-question-editor" data-questions></ol><button '
        'class="button" type="button" data-add-question>Add '
        'question</button><p class="welcome-help">Up to five questions, 45'
        " characters each. Blank questions are omitted.</p>"
    )
    ticket = select(
        "config.reminder_hours",
        "Remind untouched newcomers after",
        [(str(n), f"{n} hours") for n in (6, 12, 18, 23)],
        str(config["reminder_hours"]),
    )
    ticket += area(
        "saved_replies",
        "Saved replies · one name | message per line",
        "\n".join(f"{k} | {v}" for k, v in config["saved_replies"].items()),
        maximum=15000,
    )
    ticket += (
        '<p class="welcome-help" data-ticket-mode-note>'
        "These settings apply only when staff verification is on. They stay saved if you "
        "choose rules-only entry.</p>"
        '<p class="welcome-help">Completed tickets archive after 12 hours.'
        " Untouched tickets archive after 24 hours. Expiration notices go "
        "to the member by DM. Staff tools remain available in the private "
        "thread.</p>"
    )
    settings.append(
        '<p class="welcome-help" data-rules-only-note hidden>Rules-only entry is selected. '
        "Members read and accept the rules, then receive the verified role immediately. "
        "No questions, staff review, or verification thread are needed. "
        "Continue to Panel Design to customize their messages.</p>"
        "<div data-staff-ticket-settings>"
        + fold("Intake questions", "Numbered · Up to five", questions, opened=True)
        + fold("Staff tools & timing", "Saved replies · Reminder · Archive behavior", ticket)
        + "</div>"
    )

    labels = {
        "journey": "Arrival welcome post",
        "welcome": "Entry panel",
        "approved": "Entry success message",
        "rules": "Permanent rules post",
        "entry_rules": "Private onboarding rules",
    }
    options = [(key, labels.get(key, PANELS[key][0].title())) for key in PANEL_KEYS]
    panel_picker = select("panel_key", "Panel to customize", options, "journey")
    panel_picker += "<div data-panel-editor></div>"
    panel_picker += toggle(
        "config.use_server_name",
        "Use server-name wording in default member messages",
        config["use_server_name"],
    )
    settings.append(panel_picker)
    logs = toggle(
        "config.log_enabled",
        "Save verification records and ticket transcripts",
        config["log_enabled"],
    )
    logs += channel(guild, "log_channel", "Private verification log channel", config["log_channel"])
    logs += (
        '<p class="welcome-help">Optional. Rules-only entry records acceptance; '
        "staff verification also saves ticket conversations. The log uses KY BOT’s fixed "
        "staff-log styling. Failed transcript delivery keeps the thread "
        'open for retry.</p><div class="setting-actions"><button class="button" type="button" '
        'data-welcome-action="check-log">Check log privacy</button></div>'
    )
    settings.append(
        fold(
            "Entry options",
            "Change the on/off controls before publishing",
            "<div data-final-entry-options></div>",
            opened=True,
        )
        + fold("Transcripts & staff logs", "Optional · Private destination", logs)
        + '<div class="setting-actions"><button class="button" type="button" '
        'data-welcome-action="disable"'
        + ("" if config["enabled"] else " hidden")
        + ">Turn off onboarding now</button></div>"
    )
    steps = "".join(
        f'<button class="button" type="button" data-step="{index}" '
        f'aria-current="{"step" if index == 0 else "false"}">'
        f'<img src="{ROOT}art/welcome-number-{index + 1}.png" alt="{index + 1}">'
        f"<span>{label}</span></button>"
        for index, (label, _, _) in enumerate(STEPS)
    )
    panels = "".join(
        f'<template data-panel-template="{key}">'
        f"{panel_editor(guild, design(config, key, published=False), key, palettes)}</template>"
        for key in PANEL_KEYS
    )
    step_html = "".join(
        f'<section data-step-settings="{index}"{" hidden" if index else ""}>{body}</section>'
        for index, body in enumerate(settings)
    )
    return (
        '<div class="welcome-setup" data-welcome-editor '
        f'data-base="{ROOT}manage/{guild.id}/welcome-setup" '
        f'data-config="{escape(json.dumps(value, ensure_ascii=False), quote=True)}" '
        f'data-revision="{revision or ""}" data-source-revision="{source or ""}">'
        f'<nav class="welcome-steps" aria-label="Welcome setup steps">{steps}</nav>'
        '<div class="welcome-step-context"><p data-step-count>STEP 1 OF '
        "5</p><h2 data-step-title>Entry options &amp; channels</h2><p "
        "data-step-hint>Choose the entry checks and member destinations.</p></div>"
        '<article class="setting role-menu-editor"><section '
        'class="role-live-preview" '
        'data-preview-container aria-label="Member-facing message preview"><div '
        'data-welcome-preview aria-live="polite"></div></section>'
        f'<form data-welcome-form>{step_html}<div class="welcome-footer">'
        '<div class="setting-actions"><button class="button" type="button" '
        'data-previous hidden>← Previous</button><button class="button" '
        'name="action" value="save">Save Draft</button></div>'
        '<button class="button primary" type="button" data-continue>'
        'Continue to Roles &amp; Rules →</button><button class="button primary" '
        'name="action" value="publish" data-publish hidden>Publish updates</button>'
        '<p class="welcome-help">Save Draft keeps changes private. Publish updates '
        "uses your onboarding On/Off choice. Publish permanent rules posts only the rules."
        "</p></div></form>"
        '<button class="button" type="button" data-welcome-action="reset" '
        "data-reset-draft hidden>Discard draft and reload latest settings</button>"
        '<p data-welcome-status role="status"></p></article>'
        f"{panels}</div>"
    )
