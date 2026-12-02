"""Expandable dashboard guides using the same content as Discord help."""

import re
from html import escape

from aiohttp import web

from ky_bot.views.help import GUIDES

from . import ROOT, menu_headings

TOPICS = {
    "member": ("essentials", "confessions", "requests", "checklists", "leveling", "expressions"),
    "admin": ("admin", "server", "embeds", "automation", "moderation", "nsfw"),
}


def guide_key(request):
    return "admin" if request.query.get("guide") == "admin" else "member"


def guide_text(text):
    safe = escape(text)
    safe = re.sub(r"`([^`]+)`", r"<code>\1</code>", safe)
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", safe).replace("\n", "<br>")


def help_center(key, navigation, picker):
    title = "Admin Guide" if key == "admin" else "Member Guide"
    topics = []
    for topic in TOPICS[key]:
        name, sections = GUIDES[topic]
        name = "Command Center" if topic == "admin" else name.title()
        entries = "".join(
            f"<dt>{escape(heading.title())}</dt><dd>{guide_text(text)}</dd>"
            for heading, text in sections
        )
        topics.append(
            f'<details class="guide-card help-topic"><summary>{escape(name)}</summary>'
            f"<dl>{entries}</dl></details>"
        )
    content = menu_headings(f'<h2>{title}</h2><div class="help-topics">{"".join(topics)}</div>')
    return web.Response(
        content_type="text/html",
        text=f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · KY BOT</title><link rel="stylesheet" href="{ROOT}dashboard.css">
<link rel="icon" href="{ROOT}art/ky-bot-icon.png"></head>
<body class="dashboard"><a class="skip-link" href="#help-center">Skip to guide</a>
{navigation}<main id="help-center" tabindex="-1">
<header class="settings-heading">{picker}
<h1><img src="{ROOT}art/heading-help-center.png" alt="Help Center"></h1>
</header>{content}</main></body></html>""",
    )
