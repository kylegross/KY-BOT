"""Centered introductions below Command Center banners, without extra components."""

import io
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from ky_bot.design.typography import font_file

INTRODUCTIONS = {
    "settings:general": "Manage server automation, member roles, and menu appearance.",
    "custom_embeds": "Design your embed, customize its content, and publish it to your server.",
    "custom_embeds:library": "Create new embeds or update the ones you’ve already saved.",
    "settings:welcome": "Choose how your server greets new members.",
    "settings:welcome_design": "Customize the artwork and text on your welcome cards.",
    "moderation": "Choose a moderation action, then privately review the member and details.",
    "tickets": "Set up support panels and manage how your server handles tickets.",
    "verification": "Guide new members through rules, private verification, and server access.",
    "logs": "Choose which server activities KY BOT records and where they’re sent.",
    "autodelete": "Set rules for automatically cleaning up messages in selected channels.",
    "autothread": "Automatically create discussion threads for new posts in selected channels.",
    "autoreact": "Choose which reactions KY BOT adds to posts in selected channels.",
    "menu_appearance": (
        "Customize the look of your Command Center menus, then preview your changes."
    ),
    "leveling": "Configure member XP, role rewards, rankings, and level-up announcements.",
    "confessions": (
        "Set up anonymous confessions and manage how submissions are reviewed and shared."
    ),
    "advice": "Configure anonymous advice requests and how your community responds.",
    "askdm": ("Set up how members request permission to send direct messages or friend requests."),
    "media_removal": "Let members request removal of their own images and videos.",
    "invite_contest": "Configure your invite contest, scoring rules, and leaderboard.",
    "checklist_setup": (
        "Create checklists and organize their categories, settings, and activity logs."
    ),
    "known_issues": "Review known KY BOT issues and share updates with your server.",
    "role_management": "Manage member roles, automatic assignments, and self-assign role menus.",
    "assign_roles": "Choose which roles to give and which members should receive them.",
    "remove_roles": "Choose which roles to remove and which members to update.",
    "autoroles": "Choose which roles new members receive and when they’re assigned.",
    "self_assign_roles": "Create menus where members can choose from roles you make available.",
    "role_history": "Review role changes, automatic assignments, and their results.",
}


@lru_cache(maxsize=64)
def introduction_band(key, width, font_path, font_size=None, text=None):
    """Use the existing body font with a gentle italic slant and centered ink bounds."""
    font = ImageFont.truetype(font_path, font_size or max(1, round(width * 36 / 1600)))
    max_width = round(width * 0.92)
    lines = []
    line = ""
    for word in (INTRODUCTIONS[key] if text is None else text).split():
        candidate = (line + " " + word).strip()
        if line and font.getlength(candidate) > max_width:
            lines.append(line)
            line = word
        else:
            line = candidate
    lines.append(line)
    masks = []
    for line in lines:
        left, top, right, bottom = font.getbbox(line)
        mask = Image.new("L", (right - left + 4, bottom - top + 4))
        ImageDraw.Draw(mask).text((2 - left, 2 - top), line, font=font, fill=255)
        slant = 0.18
        mask = mask.transform(
            (mask.width + round(mask.height * slant) + 2, mask.height),
            Image.Transform.AFFINE,
            (1, slant, -mask.height * slant, 0, 1, 0),
            resample=Image.Resampling.BICUBIC,
        )
        masks.append(mask.crop(mask.getbbox()))
    top_gap = round(width * 24 / 1600)
    bottom_gap = round(width * 32 / 1600)
    line_gap = round(width * 12 / 1600)
    height = top_gap + sum(mask.height for mask in masks) + line_gap * (len(masks) - 1)
    band = Image.new("RGBA", (width, height + bottom_gap))
    y = top_gap
    for mask in masks:
        ink = Image.new("RGBA", mask.size, "#D6E2F3")
        ink.putalpha(mask)
        band.alpha_composite(ink, ((width - ink.width) // 2, y))
        y += mask.height + line_gap
    return band


def with_introduction(header: bytes, key: str) -> bytes:
    """Preserve every header pixel and put the description in a transparent band below."""
    if key not in INTRODUCTIONS:
        return header
    with Image.open(io.BytesIO(header)) as source:
        image = source.convert("RGBA")
    band = introduction_band(key, image.width, str(font_file("body")))
    result = Image.new("RGBA", (image.width, image.height + band.height))
    result.paste(image, (0, 0))
    result.paste(band, (0, image.height))
    output = io.BytesIO()
    result.save(output, format="PNG")
    return output.getvalue()


def introduce_files(attachments, key, *, filename=None):
    """Replace only the header attachment, keeping filenames and component counts stable."""
    if key not in INTRODUCTIONS or not attachments:
        return attachments
    import discord

    index = (
        0
        if filename is None
        else next((i for i, item in enumerate(attachments) if item.filename == filename), None)
    )
    if index is None:
        return attachments
    original = attachments[index]
    position = original.fp.tell()
    try:
        original.fp.seek(0)
        data = with_introduction(original.fp.read(), key)
    finally:
        original.fp.seek(position)
    replacement = discord.File(
        io.BytesIO(data),
        filename=original.filename,
        description=original.description,
        spoiler=original.spoiler,
    )
    original.close()
    attachments[index] = replacement
    return attachments
