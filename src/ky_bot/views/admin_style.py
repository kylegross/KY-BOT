"""Shared Command Center presentation without replacing category art or callbacks."""

import io
from importlib.resources import files

import discord

from ky_bot.views.media import NoAltMediaGalleryItem
from ky_bot.views.sections import section_dividers

FOOTER = "ky_admin_footer.png"
HOME_LABELS = {
    "home",
    "return home",
    "return to home",
    "return to main menu",
    "main menu",
    "command center",
    "return to command center",
    "return to the command center",
    "return to main command center",
    "return to the main command center",
}


def normalize_navigation(panel):
    for child in panel.children:
        if isinstance(child, discord.ui.Section):
            controls = [child.accessory]
        elif isinstance(child, discord.ui.ActionRow):
            controls = child.children
        else:
            continue
        for control in controls:
            if not isinstance(control, discord.ui.Button):
                continue
            label = " ".join((control.label or "").casefold().split()).rstrip(".")
            if label in HOME_LABELS:
                control.label = "Home"
                text = "**COMMAND CENTER**\n-# Return to the main Command Center."
            elif label == "back" or label.startswith("back to "):
                control.label = "Back"
                text = "**BACK**\n-# Return to the previous menu."
            elif label in {"previous", "previous page", "next", "next page"}:
                control.label = "Previous page" if label.startswith("previous") else "Next page"
                continue
            else:
                continue
            if isinstance(child, discord.ui.Section):
                child.children[0].content = text


def style_admin_menu(view, attachments):
    """Normalize every admin container and ensure a footer closes the message.

    This runs only on administrator menu delivery paths. Member-facing posts and
    submission content are never restyled by this helper.
    """
    if not isinstance(view, discord.ui.LayoutView):
        return
    from ky_bot.design.submenu_headers import apply_submenu_header

    apply_submenu_header(view, attachments)
    containers = [child for child in view.children if isinstance(child, discord.ui.Container)]
    if not containers:
        return
    for panel in containers:
        normalize_navigation(panel)
        section_dividers(panel)
    names = {item.filename for item in attachments}
    has_footer = any(
        isinstance(child, discord.ui.MediaGallery)
        and any(
            "footer" in item.media.url.casefold() or "dark_silver_icon.png" in item.media.url
            for item in child.items
        )
        for panel in containers
        for child in panel.children
    )
    if (
        not has_footer
        and view.total_children_count < 40
        and (FOOTER in names or len(attachments) < 10)
    ):
        # A single reusable footer also covers setup dialogs that have no artwork yet.
        if FOOTER not in names:
            raw = (
                files("ky_bot.design")
                .joinpath("assets", "footer", "ky_footer_command_center.png")
                .read_bytes()
            )
            attachments.append(discord.File(io.BytesIO(raw), filename=FOOTER))
        containers[-1].add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://" + FOOTER))
        )
