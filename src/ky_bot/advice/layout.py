"""Advice settings use the Command Center's branded groups and row spacing."""

from ky_bot.views.menu_strips import GROUPS, group_sections, strip_files

LAYOUTS = {
    "channels": (
        ("CHANNEL & DELIVERY", ("SAVED ASK CHANNELS",)),
        ("DESTINATION", ("ASK CHANNEL",)),
    ),
    "main": (
        (
            "CHANNEL & DELIVERY",
            ("CHANNELS & ROLES", "LOGS & APPROVALS", "NOTIFICATIONS & DELIVERY"),
        ),
        ("DESIGN", ("APPEARANCE", "PANEL TEXT & BUTTONS")),
        ("REVIEW & PUBLISH", ("PREVIEW & PUBLISH",)),
        ("ADMINISTRATION", ("PENDING APPROVALS", "ASK FOR ADVICE STATUS")),
    ),
    "roles": (
        ("CHANNEL & DELIVERY", ("ACCESS & RESPONSE CHANNEL",)),
        ("ACCESS & PRIVACY", ("VIEW ADVICE ROLE", "GIVE ADVICE ROLE")),
    ),
    "delivery": (
        ("DELIVERY", ("NEW QUESTION ROLE NOTIFICATIONS", "REPOST SUBMISSION PANEL", "LIMITS")),
    ),
    "destinations": (
        ("ACCESS & PRIVACY", ("APPROVAL CHANNEL", "QUESTION APPROVAL", "ADVICE RESPONSE APPROVAL")),
        ("CHANNELS & LOGGING", ("LOG CHANNEL", "AUTHOR LOGGING")),
    ),
    "style": (
        (
            "DESIGN",
            ("HEADER IMAGE", "FOOTER IMAGE", "TEXT & COLORS"),
        ),
        ("MESSAGE", ("ASK CHANNEL PANEL", "ACCESS PANEL TEXT")),
        ("REVIEW & PUBLISH", ("PRIVATE PREVIEW",)),
    ),
    "lettering": (
        ("DESIGN", ("PANEL TEXT & HIGHLIGHT", "ALL SECTION HEADINGS")),
        ("REVIEW & PUBLISH", ("PRIVATE PREVIEW",)),
    ),
    "artwork": (
        ("DESIGN", ("HEADER IMAGE", "FOOTER IMAGE")),
        ("REVIEW & PUBLISH", ("PRIVATE PREVIEW", "PUBLISH CHANGES")),
    ),
    "header_artwork": (
        ("HEADER IMAGE", ("IMAGE SOURCE", "UPLOAD IMAGE", "IMAGE COLORS")),
        (
            "TITLE",
            ("TITLE TEXT", "TITLE COLOR", "TITLE ON YOUR UPLOADED IMAGE", "SAVED CUSTOM COLORS"),
        ),
        ("REVIEW & PUBLISH", ("RESET IMAGE", "PRIVATE PREVIEW", "PUBLISH CHANGES")),
    ),
    "footer_artwork": (
        ("FOOTER IMAGE", ("IMAGE SOURCE", "UPLOAD IMAGE", "IMAGE COLORS")),
        ("TITLE", ("FOOTER IMAGE TEXT", "SAVED CUSTOM COLORS")),
        ("REVIEW & PUBLISH", ("RESET IMAGE", "PRIVATE PREVIEW", "PUBLISH CHANGES")),
    ),
    "sections": (("MESSAGE", ("PANEL SECTIONS", "ADD SECTION")),),
    "section": (
        (
            "MESSAGE",
            (
                "HEADING",
                "ALL SECTION HEADINGS",
                "DECORATIVE SIDE LINES",
                "TEXT ROWS",
                "ADD TEXT ROW",
            ),
        ),
        ("ADMINISTRATION", ("MOVE UP", "MOVE DOWN", "REMOVE")),
    ),
    "row": (
        ("MESSAGE", ("ROW HEADING, TEXT & BUTTON", "BUTTON ACTION")),
        ("ADMINISTRATION", ("MOVE UP", "MOVE DOWN", "REMOVE")),
    ),
    "publish": (
        ("ACCESS & PRIVACY", ("CONFIGURE CHANNEL VISIBILITY",)),
        (
            "REVIEW & PUBLISH",
            (
                "ACCESS PANEL",
                "PUBLISH ACCESS PANEL",
                "ASK CHANNEL PANEL",
                "PUBLISH ASK CHANNEL PANEL",
            ),
        ),
    ),
    "queue": (("REVIEW & PUBLISH", ("PENDING APPROVALS",)),),
}
GROUPS.update({"advice:" + page: groups for page, groups in LAYOUTS.items()})


def arrange(panel, page):
    group_sections(panel, "advice:" + page)


def attachments(page):
    return strip_files("advice:" + page, "silver_neon")
