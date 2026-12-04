"""One branded, color-matched card for public posts, review and staff logs."""

import io
from datetime import UTC, datetime

import discord

from ky_bot.log_style import style_log
from ky_bot.views.media import NoAltMediaGalleryItem
from ky_bot.views.sections import section_dividers

from .appearance import configured_artwork, standard_artwork
from .headings import DIVIDER, title_image


def safe(text):
    return discord.utils.escape_mentions(str(text))


def large_submission_text(body):
    lines = safe(body).splitlines()
    content = "\n".join("## " + line if line.strip() else "" for line in lines)
    if len(content) > 3000:
        # Keep all words visible for unusually line-heavy submissions.
        return "## " + " ".join(lines)
    return content


def privacy(config):
    parts = ["Your name and avatar will not appear in the public channel."]
    if config["approval"]:
        parts.append(
            "Administrator approval is on. Administrators can see your identity in "
            "the private review queue."
        )
    if config["logging"]:
        parts.append(
            "Author logging is on. Your identity and submission will be saved in "
            "the private staff log."
        )
    elif not config["approval"]:
        parts.append("Author logging is off.")
    else:
        parts.append(
            "Ongoing author logging is off; the private approval queue still identifies you."
        )
    return "\n".join(parts)


def uploads(config, view=None):
    result = []
    for key in ("header", "footer"):
        data = (
            view.header_art
            if key == "header" and view is not None and getattr(view, "header_art", None)
            else configured_artwork(config, key, renderer=standard_artwork)
        )
        result.append(discord.File(io.BytesIO(data), filename="confession_" + key + ".png"))
    if view is not None and getattr(view, "title_art", None):
        result.append(discord.File(io.BytesIO(view.title_art), filename="confession_title.png"))
    if view is not None and getattr(view, "introduction_file", None):
        result.append(view.introduction_file)
    return result


class Card(discord.ui.LayoutView):
    def __init__(
        self,
        config,
        title,
        body,
        *,
        detail=None,
        buttons=(),
        timeout=None,
        show_footer_text=True,
        large_body=False,
        submission_prompt=False,
        numbered_title=False,
    ):
        super().__init__(timeout=timeout)
        panel = discord.ui.Container(accent_colour=int(config["color"], 16))
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://confession_header.png"))
        )
        from ky_bot.design.embed_styling import resolve
        from ky_bot.design.metallic import using_palette

        from .styling import active

        style = active(config)
        if submission_prompt and config.get("introduction"):
            from ky_bot.askdm.design import introduction

            self.introduction_file = introduction(
                config["introduction"], color=(resolve(style, "body")[2] if style else None)
            )
            panel.add_item(
                discord.ui.MediaGallery(
                    NoAltMediaGalleryItem("attachment://" + self.introduction_file.filename)
                )
            )
        with using_palette(resolve(style, "sections")[1] if style else None):
            self.title_art = title_image(
                title,
                config.get("text_finish", "silver_neon"),
                config.get("text_color"),
                line_color=config.get("line_color"),
                centered=submission_prompt,
                numbered=numbered_title,
            )
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://confession_title.png"))
        )
        content = large_submission_text(body) if large_body else safe(body)
        panel.add_item(discord.ui.TextDisplay(content))
        if detail:
            panel.add_item(discord.ui.TextDisplay(detail))
        if buttons:
            panel.add_item(discord.ui.ActionRow(*buttons))
        if show_footer_text and config["footer_text"]:
            panel.add_item(discord.ui.TextDisplay("-# " + safe(config["footer_text"])))
        panel.add_item(
            discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://confession_footer.png"))
        )
        section_dividers(panel)
        self.add_item(panel)


def post_card(config, post, *, staff=False, buttons=()):
    title = config["title"] + DIVIDER + str(post["data"]["number"])
    if post["parent"]:
        title = "ANONYMOUS REPLY" + DIVIDER + str(post["data"]["number"])
    details = []
    if post["parent"]:
        details.append("Reply to confession **" + str(post["data"]["parent_number"]) + "**")
        if post["data"].get("is_original_poster"):
            details.append("**Original Poster**")
    if staff:
        author = (
            f"<@{post['author']}> · User ID: `{post['author']}`"
            if post["author"]
            else "Identity logging was off."
        )
        details.extend(
            (
                f"**Author:** {author}",
                f"**Destination:** <#{post['channel']}>",
                f"**Status:** {post['state']}",
            )
        )
    if post["data"].get("message"):
        url = (
            f"https://discord.com/channels/{post['guild']}/"
            f"{post['data'].get('message_channel', post['channel'])}/"
            f"{post['data']['message']}"
        )
        details.append(f"[View confession]({url})")
    return Card(
        config,
        title,
        post["body"],
        detail="\n".join(details) or None,
        buttons=buttons,
        show_footer_text=staff and config["footer_text"] != "KY BOT · Confessions",
        large_body=not staff,
        numbered_title=True,
    )


def author_log_embed(config, post, display_name=None):
    """Match Server Activity's decorated event title, stacked fields and footer."""
    event = "CONFESSION REPLY POSTED" if post["parent"] else "CONFESSION POSTED"
    author = (
        safe(discord.utils.escape_markdown(display_name))
        if display_name
        else f"<@{post['author']}>"
        if post["author"]
        else "Not logged"
    )
    if post["author"]:
        author += f" · User ID: `{post['author']}`"
    embed = discord.Embed(
        title=f"\\*ੈ𑁍  {event}  𑁍ੈ\\*",
        colour=int(config["color"], 16),
        timestamp=datetime.fromtimestamp(post["created"], UTC),
    )
    embed.add_field(name="Author", value=author, inline=False)
    embed.add_field(name="Channel", value=f"<#{post['channel']}>", inline=False)
    identifier = str(post["data"]["number"])
    if post["data"].get("message"):
        url = (
            f"https://discord.com/channels/{post['guild']}/"
            f"{post['data'].get('message_channel', post['channel'])}/"
            f"{post['data']['message']}"
        )
        identifier = f"[{identifier}]({url})"
    embed.add_field(name="Confession ID", value=identifier, inline=False)
    if post["parent"]:
        embed.add_field(name="Reply to", value=str(post["data"]["parent_number"]), inline=False)
    body = safe(post["body"])
    for offset in range(0, len(body), 1024):
        embed.add_field(
            name="Confession text" if offset == 0 else "Continued",
            value=body[offset : offset + 1024],
            inline=False,
        )
    return style_log(embed)
