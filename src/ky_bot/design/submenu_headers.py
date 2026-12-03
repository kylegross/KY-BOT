"""Shared parent/submenu banners for administrator Command Center screens."""

import io
import json
import sys
from functools import lru_cache

import discord
from PIL import Image

from .menu_design import default_profile, render_menu

MENUS = {
    "confessions.logs": "LOGS",
    "confessions.checklist_logs": "CHECKLIST LOGS",
    "custom_embeds": "MANAGE EMBEDS",
    "roles": "ROLE MANAGEMENT",
    "advice": "ASK FOR ADVICE",
    "confessions": "CONFESSIONS",
    "tickets": "TICKETS",
    "askdm": "ASK TO DM/FR",
    "leveling": "LEVELING",
    "moderation": "MODERATION",
    "nsfw": "MEDIA SETTINGS",
    "media_removal": "MEDIA REMOVAL",
    "checklists": "CHECKLIST SETUP",
    "admin_functions.autodelete": "AUTODELETE",
    "admin_functions.autothread": "AUTOTHREAD",
    "admin_functions.autoreact": "AUTOREACT",
    "admin_functions.bugs": "KNOWN ISSUES",
    "admin_functions.invite_contest": "SERVER INVITE CONTEST",
    "design.editor": "MENU APPEARANCE",
}
LABELS = {
    "header_artwork": "HEADER IMAGE",
    "footer_artwork": "FOOTER IMAGE",
    "header_image": "HEADER IMAGE",
    "footer_image": "FOOTER IMAGE",
    "style": "APPEARANCE",
    "appearance": "APPEARANCE",
    "lettering": "TEXT & COLORS",
    "selected": "SAVED EMBED",
    "rule": "AUTOROLE RULE",
    "panel": "ROLE MENU",
    "publish": "PREVIEW & PUBLISH",
    "destinations": "CHANNELS",
    "image_text": "IMAGE TEXT",
    "channel": "CHANNEL SETUP",
    "row": "EDIT ROW",
    "section": "EDIT SECTION",
    "finish": "IMAGE COLORS",
    "text_colors": "TEXT & COLORS",
}


def breadcrumb(view):
    explicit = getattr(view, "menu_path", None)
    if isinstance(explicit, tuple) and len(explicit) == 2:
        return explicit
    module = type(view).__module__.removeprefix("ky_bot.")
    if module == "admin_functions.settings_view":
        section = getattr(view, "section", "overview")
        if section in {"overview", "community"}:
            return None
        from ky_bot.admin_functions.settings_service import SETTINGS_TITLES

        title = SETTINGS_TITLES.get(section, (section.replace("_", " ").upper(),))[0]
        return ("WELCOME EXPERIENCE" if section == "welcome_design" else "COMMAND CENTER", title)
    key = next((key for key in MENUS if module == key or module.startswith(key + ".")), None)
    if key is None:
        return None
    root = MENUS[key]
    session = getattr(view, "session", None)
    page = getattr(view, "page", getattr(session, "page", None))
    strip = getattr(view, "strip_menu", "")
    if isinstance(strip, str) and ":" in strip:
        page = strip.split(":", 1)[1]
    if not isinstance(page, str) or page in {"main", "home", "channels", "library", "overview"}:
        parent = (
            "GENERAL SETTINGS"
            if key == "roles" or key.startswith("admin_functions.auto")
            else "COMMAND CENTER"
        )
        return parent, root
    label = LABELS.get(page, page.replace("_", " ").upper())
    definitions = sys.modules.get(type(view).__module__)
    for name in ("PAGE_TITLES", "TITLES"):
        titles = getattr(definitions, name, {})
        if isinstance(titles, dict) and isinstance(titles.get(page), str):
            label = titles[page]
    if key == "custom_embeds" and page not in {"selected", "delete"}:
        root = "CREATE CUSTOM EMBED" if getattr(session, "creating", False) else "EDIT EMBED"
    elif key == "roles" and page in {"rule", "panel"}:
        root = "AUTOROLES" if page == "rule" else "SELF-ASSIGN ROLES"
    elif page in {"header_artwork", "footer_artwork", "header_image", "footer_image", "image_text"}:
        root = "APPEARANCE"
    elif page in {"row", "section"}:
        root = "SECTIONS"
    return root, label


@lru_cache(maxsize=128)
def header_bytes(profile_json, parent, child):
    profile = json.loads(profile_json)
    profile.update(title=parent.upper() + " 𖥸 " + child.upper(), _rotated_divider=True)
    return render_menu(profile, profile["title"])[0]


def apply_submenu_header(view, attachments):
    path = breadcrumb(view)
    if path is None:
        return
    index = next(
        (
            i
            for i, item in enumerate(attachments)
            if "header" in item.filename.lower() and "_title" not in item.filename.lower()
        ),
        None,
    )
    if index is None:
        return
    session = getattr(view, "session", None)
    parent = getattr(view, "parent", None) or getattr(session, "parent", None)
    profile = default_profile("settings:submenu")
    for owner in (parent, session, view):
        design = getattr(owner, "design", None)
        if isinstance(design, dict) and "height" in design:
            profile.update(design)
    original = attachments[index]
    position = original.fp.tell()
    try:
        original.fp.seek(0)
        with Image.open(original.fp) as image:
            source = image.convert("RGBA")
        raw = header_bytes(json.dumps(profile, sort_keys=True), *path)
        # Keep the existing centered introduction outside and below the banner.
        if source.height > profile["height"]:
            with Image.open(io.BytesIO(raw)) as image:
                banner = image.convert("RGBA")
            tail = source.crop((0, profile["height"], source.width, source.height))
            if tail.width != banner.width:
                tail = tail.resize((banner.width, round(tail.height * banner.width / tail.width)))
            combined = Image.new("RGBA", (banner.width, banner.height + tail.height))
            combined.alpha_composite(banner)
            combined.alpha_composite(tail, (0, banner.height))
            output = io.BytesIO()
            combined.save(output, "PNG")
            raw = output.getvalue()
    finally:
        original.fp.seek(position)
    attachments[index] = discord.File(
        io.BytesIO(raw),
        filename=original.filename,
        description=original.description,
        spoiler=original.spoiler,
    )
    original.close()
