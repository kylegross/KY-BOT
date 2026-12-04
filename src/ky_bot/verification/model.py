"""Shared, customizable message designs and server-scoped verification settings."""

import copy
import re

from ky_bot.custom_embeds.model import defaults as embed_defaults
from ky_bot.custom_embeds.model import validate as validate_embed

PANELS = {
    "journey": ("WELCOME", "", "Read rules & verify"),
    "welcome": (
        "WELCOME",
        "Welcome to the server! Let’s get you settled in. You have "
        "{entry_role} while our team verifies your membership. Main server channels "
        "become available after approval.",
        "Read rules & verify",
    ),
    "onboarding": (
        "READ RULES & VERIFY",
        "Welcome, {member}. This is your private onboarding "
        "thread. Introduce yourself here and request staff review when you are ready.",
        "Request staff review",
    ),
    "rules": (
        "SERVER RULES",
        "Be respectful. Protect everyone’s privacy. Follow the server’s content and safety rules.",
        "Return to verification",
    ),
    "ticket": (
        "VERIFICATION TICKET",
        "Thanks, {member}. Your request is ready for the "
        "verification team. Continue the conversation here while staff review it.",
        "Manage ticket",
    ),
    "reminder": (
        "FINISH YOUR VERIFICATION",
        "{member}, please complete your onboarding. "
        "This thread will automatically archive 24 hours after it was opened if you "
        "do not respond. You have {hours_left} hours left. After it archives, click "
        "Read rules & verify in {welcome_channel} to start again.",
        "Continue verification",
    ),
    "approved": (
        "YOU ARE VERIFIED",
        "You’re in. Welcome to the community! {verified_role} "
        "has been assigned and {entry_role} has been removed. You can now enter the "
        "main server. This completed ticket archives 12 hours after this decision.",
        "Go to the server",
    ),
    "denied": (
        "VERIFICATION NOT APPROVED",
        "Your verification was not approved. {reason} "
        "You still have {entry_role}. Main server channels remain unavailable. This "
        "completed ticket archives 12 hours after this decision.",
        "View decision",
    ),
    "expired": (
        "VERIFICATION EXPIRED",
        "{member}, your onboarding thread was archived because "
        "you did not respond within 24 hours of opening it. Select Read rules & verify "
        "to return to your original verification panel and start again.",
        "Read rules & verify",
    ),
    "archived": (
        "VERIFICATION TICKET ARCHIVED",
        "This completed verification ticket was "
        "archived 12 hours after the approval or denial. Your decision and roles are "
        "unchanged.",
        "View decision",
    ),
    "log": (
        "VERIFICATION ARCHIVED",
        "Member: {member}\nOutcome: {outcome}\nArchive reason: {archive_reason}",
        "Open transcript",
    ),
}
NAMED = {
    "welcome": "Welcome to {server_name}! You have {entry_role} while our team verifies your "
    "membership. Select Read rules & verify to get started.",
    "onboarding": "Welcome, {member}. This is your private onboarding thread for {server_name}. "
    "Introduce yourself here and request staff review when you are ready.",
    "ticket": "Thanks, {member}. Your request is ready for the {server_name} verification team.",
    "approved": "You’re verified for {server_name}! {verified_role} has been assigned and "
    "{entry_role} has been removed. This completed ticket archives 12 hours after "
    "this decision.",
    "denied": "Your verification for {server_name} was not approved. {reason} You still have "
    "{entry_role}. This completed ticket archives 12 hours after this decision.",
}
TOKENS = {
    "server_name",
    "server",
    "member",
    "entry_role",
    "verified_role",
    "welcome_channel",
    "initial_channel",
    "roles_channel",
    "reason",
    "hours_left",
    "outcome",
    "archive_reason",
}
PANEL_INTRODUCTIONS = {
    "journey": "A few simple steps, then make yourself at home.",
    "welcome": "Read the rules, meet the team, and get ready to join in.",
    "onboarding": "A private space to complete your welcome and verification.",
    "rules": "Please read and follow these server rules.",
    "ticket": "Your verification team will continue the conversation here.",
    "reminder": "Your next step is waiting whenever you are ready.",
    "approved": "You are ready to choose your roles and make yourself at home.",
    "denied": "Review the team’s decision and any next steps below.",
    "expired": "Start again from your original verification panel.",
}


def panel_defaults(key):
    title, body, button = PANELS[key]
    appearance = embed_defaults() | dict(
        name=title,
        title="",
        header_title=title,
        body=body,
        color="D6E2F3",
        header_finish="silver_neon",
        footer_finish="silver_neon",
        text_finish="silver_neon",
        title_style="decorative",
        line_layout="trailing",
    )
    if key == "rules":
        appearance["title"] = "OUR COMMUNITY GUIDELINES"
    if key == "journey":
        appearance["sections"] = [
            dict(
                heading="GET STARTED",
                body="**1 · Read the rules & verify**\n"
                "Open your private verification ticket and meet the team.\n\n"
                "**2 · Staff approval**\nThe verification team will review your request.\n\n"
                "**3 · Make yourself at home**\nExplore the channels and join the conversation.",
            )
        ]
    return dict(
        appearance=appearance,
        use_header=True,
        use_footer=True,
        introduction=PANEL_INTRODUCTIONS.get(key, ""),
        ack_label="I have read and agree to the rules",
        button_label=button,
        button_emoji=None,
        button_color="secondary",
        roles_button_label="Choose your roles",
        roles_button_emoji=None,
        header_mode="ky",
        footer_mode="ky",
        header_frame=True,
        footer_frame=True,
        footer_content="emblem",
        footer_icon=None,
    )


def defaults():
    return dict(
        enabled=False,
        channel=0,
        initial_channel=0,
        role_channel=0,
        journey_routes={},
        entry_role=0,
        verified_role=0,
        staff_roles=[],
        require_rules=True,
        require_staff=True,
        public_rules=False,
        rules_channel=0,
        log_enabled=False,
        log_channel=0,
        reminder_hours=12,
        use_server_name=False,
        landing_channel=0,
        panel=0,
        panel_channel=0,
        rules_message=0,
        rules_message_channel=0,
        generation="",
        panels={},
        published_panels={},
        questions=[],
        saved_replies={},
        rules_list=None,
        rules_list_style="numbered",
        rules_marker="→",
    )


def design(config, key, *, published=True):
    source = config["published_panels"] if published else config["panels"]
    value = copy.deepcopy(panel_defaults(key))
    saved = source.get(key, {})
    value.update({k: v for k, v in saved.items() if k != "appearance"})
    value["appearance"].update(copy.deepcopy(saved.get("appearance", {})))
    if key == "journey":
        staff_steps = panel_defaults("journey")["appearance"]["sections"][0]["body"]
        staff_without_rules = staff_steps.replace("Read the rules & verify", "Request entry")
        read_steps = (
            "**1 · Read the rules**\nReview the server rules before joining in.\n\n"
            "**2 · Make yourself at home**\nExplore the channels and join the conversation."
        )
        direct_steps = "**1 · Make yourself at home**\nSelect Enter the server to get started."
        previous_rules_only = staff_steps.replace(
            "Open your private verification ticket and meet the team.",
            "Read the server rules before entering.",
        ).replace(
            "**2 · Staff approval**\nThe verification team will review your request.",
            "**2 · Accept the rules**\nYour member role is assigned automatically.",
        )
        legacy_steps = staff_steps.replace(
            "**2 · Staff approval**\nThe verification team will review your request.",
            "**2 · Choose your roles**\nAfter approval, pick the roles that fit you.",
        )
        for section in value["appearance"]["sections"]:
            if section.get("body") in {
                staff_steps,
                read_steps,
                previous_rules_only,
                legacy_steps,
                direct_steps,
                staff_without_rules,
            }:
                section["body"] = (
                    (staff_steps if config["require_rules"] else staff_without_rules)
                    if config.get("require_staff", True)
                    else read_steps
                    if config["require_rules"]
                    else direct_steps
                )
        if value["button_label"] in {
            PANELS[key][2],
            "Read rules & enter",
            "Read the rules",
            "Enter the server",
            "Request entry",
        }:
            value["button_label"] = (
                (PANELS[key][2] if config["require_rules"] else "Request entry")
                if config.get("require_staff", True)
                else "Read the rules"
                if config["require_rules"]
                else "Enter the server"
            )
    if key == "rules" and value["introduction"] == (
        "Read these guidelines before requesting staff review."
    ):
        value["introduction"] = PANEL_INTRODUCTIONS["rules"]
    if key == "welcome":
        rules_body_default = (
            "Welcome! Read and accept the server rules to receive {verified_role}. "
            "No staff review or verification ticket is required."
        )
        direct_body_default = (
            "Welcome! Select Enter the server to receive {verified_role} and get started."
        )
        if value["appearance"]["body"] in {
            PANELS[key][1],
            NAMED[key],
            rules_body_default,
            direct_body_default,
        }:
            value["appearance"]["body"] = (
                PANELS[key][1]
                if config.get("require_staff", True)
                else rules_body_default
                if config["require_rules"]
                else direct_body_default
            )
        if value["introduction"] in {
            PANEL_INTRODUCTIONS[key],
            "Read the rules and get ready to join in.",
            "Make yourself at home.",
            "Meet the team and get ready to join in.",
        }:
            value["introduction"] = (
                (
                    PANEL_INTRODUCTIONS[key]
                    if config["require_rules"]
                    else "Meet the team and get ready to join in."
                )
                if config.get("require_staff", True)
                else "Read the rules and get ready to join in."
                if config["require_rules"]
                else "Make yourself at home."
            )
        if value["button_label"] in {
            PANELS[key][2],
            "Read rules & enter",
            "Enter the server",
            "Request entry",
        }:
            value["button_label"] = (
                (PANELS[key][2] if config["require_rules"] else "Request entry")
                if config.get("require_staff", True)
                else "Read rules & enter"
                if config["require_rules"]
                else "Enter the server"
            )
    if key == "approved" and value["appearance"]["header_title"] in {PANELS[key][0], "WELCOME IN"}:
        value["appearance"]["header_title"] = (
            PANELS[key][0] if config.get("require_staff", True) else "WELCOME IN"
        )
    if key == "onboarding" and value["appearance"]["header_title"] in {
        PANELS[key][0],
        "WELCOME TICKET",
    }:
        value["appearance"]["header_title"] = (
            PANELS[key][0] if config["require_rules"] else "WELCOME TICKET"
        )
    if not config.get("require_staff", True):
        if key == "welcome" and value["introduction"] == PANEL_INTRODUCTIONS["welcome"]:
            value["introduction"] = (
                "Read the rules and get ready to join in."
                if config["require_rules"]
                else "Make yourself at home."
            )
        if key == "welcome" and value["button_label"] in {
            PANELS[key][2],
            "Read rules & enter",
            "Enter the server",
        }:
            value["button_label"] = (
                "Read rules & enter" if config["require_rules"] else "Enter the server"
            )
        if key == "welcome" and value["appearance"]["body"] in {PANELS[key][1], NAMED.get(key)}:
            value["appearance"]["body"] = (
                "Welcome! Read and accept the server rules to receive {verified_role}. "
                "No staff review or verification ticket is required."
                if config["require_rules"]
                else "Welcome! Select Enter the server to receive {verified_role} and get started."
            )
        if key == "approved" and value["appearance"]["body"] in {PANELS[key][1], NAMED.get(key)}:
            value["appearance"]["body"] = (
                "You’re in! {verified_role} has been assigned and {entry_role} has been removed. "
                "You can now enter the server."
            )
    for kind in ("header", "footer"):
        if kind + "_mode" not in saved:
            value[kind + "_mode"] = (
                "none"
                if not value["use_" + kind]
                else "custom"
                if value["appearance"][kind]
                else "ky"
            )
    if config["use_server_name"] and key in NAMED:
        if value["appearance"]["body"] == PANELS[key][1]:
            value["appearance"]["body"] = NAMED[key]
    return value


def live_routes(config):
    """Destination drafts take effect together when the administrator publishes."""
    return config | {"initial_channel": 0, "role_channel": 0} | config.get("journey_routes", {})


def expand(text, values):
    return re.sub(r"\{([a-z_]+)\}", lambda m: str(values.get(m[1], m[0])), str(text))


def validate(config):
    if type(config.get("require_staff", True)) is not bool:
        raise ValueError("Choose whether staff verification is required.")
    rules = config.get("rules_list")
    if rules is not None and (
        not isinstance(rules, list)
        or len(rules) > 50
        or any(not isinstance(rule, str) or not 1 <= len(rule.strip()) <= 1000 for rule in rules)
        or sum(len(rule) + 10 for rule in rules) > 3000
    ):
        raise ValueError("Use up to 50 rules, with fewer than 3,000 characters total.")
    if config.get("rules_list_style", "bullets") not in {
        "bullets",
        "numbered",
        "arrows",
        "dashes",
        "custom",
        "plain",
    }:
        raise ValueError("Choose a supported rules list style.")
    if (
        not isinstance(config.get("rules_marker", "→"), str)
        or len(config.get("rules_marker", "→")) > 30
    ):
        raise ValueError("Keep the custom rules marker within 30 characters.")
    if len(config.get("questions", [])) > 5 or any(
        not isinstance(q, str) or not 1 <= len(q) <= 45 for q in config.get("questions", [])
    ):
        raise ValueError("Add up to five intake questions, each 1–45 characters.")
    if config["entry_role"] and config["entry_role"] == config["verified_role"]:
        raise ValueError("Entry and verified roles must be different.")
    if config["reminder_hours"] not in {6, 12, 18, 23}:
        raise ValueError("Choose a reminder after 6, 12, 18, or 23 hours.")
    if len(config["staff_roles"]) > 25:
        raise ValueError("Choose up to 25 verification staff roles.")
    for key, panel in config["panels"].items():
        if key not in PANELS:
            raise ValueError("Choose a supported verification panel.")
        for kind in ("header", "footer"):
            if panel.get(kind + "_mode", "ky") not in {"ky", "custom", "none"}:
                raise ValueError("Choose KY BOT artwork, an upload, or no image.")
        if panel.get("footer_content", "emblem") not in {"emblem", "text", "icon", "none"}:
            raise ValueError("Choose a supported footer style.")
        if panel.get("footer_icon"):
            validate_embed(embed_defaults() | dict(header=panel["footer_icon"]), publish=False)
        panel["appearance"] = validate_embed(embed_defaults() | panel["appearance"], publish=False)
        if not 1 <= len(panel["button_label"]) <= 80:
            raise ValueError("Button labels must contain 1–80 characters.")
        if not 1 <= len(panel.get("roles_button_label", "Choose your roles")) <= 80:
            raise ValueError("Role navigation button labels must contain 1–80 characters.")
        if panel["button_color"] not in {"primary", "secondary", "success", "danger"}:
            raise ValueError("Choose a supported button color.")
        if len(panel.get("introduction", "")) > 250:
            raise ValueError("Keep panel descriptions within 250 characters.")
        if not 1 <= len(panel.get("ack_label", "")) <= 80:
            raise ValueError("Rules acknowledgment labels must contain 1–80 characters.")
    return config


def rules_body(config):
    rules = config.get("rules_list")
    if rules is None:
        return None
    style = config.get("rules_list_style", "bullets")
    marker = {
        "bullets": "•",
        "arrows": "→",
        "dashes": "—",
        "custom": config.get("rules_marker", "→"),
    }.get(style, "")
    return "\n".join(
        f"{index}. {rule}" if style == "numbered" else f"{marker} {rule}".strip()
        for index, rule in enumerate(rules, 1)
    )
