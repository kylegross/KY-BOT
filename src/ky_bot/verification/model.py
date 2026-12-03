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
                "**2 · Choose your roles**\nAfter approval, pick the roles that fit you.\n\n"
                "**3 · Make yourself at home**\nExplore the channels and join the conversation.",
            )
        ]
    return dict(
        appearance=appearance,
        use_header=True,
        use_footer=True,
        introduction="A few simple steps, then make yourself at home." if key == "journey" else "",
        ack_label="I have read and agree to the rules",
        button_label=button,
        button_emoji=None,
        button_color="secondary",
        roles_button_label="Choose your roles",
        roles_button_emoji=None,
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
    )


def design(config, key, *, published=True):
    source = config["published_panels"] if published else config["panels"]
    value = copy.deepcopy(panel_defaults(key))
    saved = source.get(key, {})
    value.update({k: v for k, v in saved.items() if k != "appearance"})
    value["appearance"].update(copy.deepcopy(saved.get("appearance", {})))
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
        validate_embed(embed_defaults() | panel["appearance"], publish=False)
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
