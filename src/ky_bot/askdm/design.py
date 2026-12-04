"""Shared configurable member panels; persistent request actions remain server-owned."""

import copy
import io

import discord

from ky_bot.custom_embeds.model import defaults as panel_defaults
from ky_bot.custom_embeds.model import render
from ky_bot.custom_embeds.model import validate as validate_panel
from ky_bot.design.embed_styling import resolve
from ky_bot.views.media import NoAltMediaGalleryItem

TEXT = {
    "description": ("Ask first. Respect the answer.", 250),
    "request_heading": ("MAKE A REQUEST", 80),
    "request_text": ("Choose a member, request type and optional private reason.", 1000),
    "request_label": ("Ask to DM/FR", 80),
    "inbox_heading": ("YOUR REQUESTS", 80),
    "inbox_text": ("Respond, cancel an unanswered request or withdraw permission.", 1000),
    "inbox_label": ("My requests", 80),
    "request_note": (
        "Unanswered requests expire after 48 hours. Reasons stay private. "
        "Requests and outcomes are recorded for staff. If DMs are blocked, KY BOT uses "
        "a private thread; staff with Manage Threads can access it.",
        1000,
    ),
    "form_heading": ("MAKE A REQUEST", 80),
    "form_description": (
        "Choose who you would like to contact and the permission you want to request.",
        1000,
    ),
    "recipient_label": ("Who would you like to ask?", 100),
    "kind_label": ("Choose request type", 100),
    "reason_label": ("PRIVATE REASON", 80),
    "review_label": ("Review request", 80),
    "cancel_label": ("Cancel", 80),
    "inbox_empty": ("You have no pending or accepted requests in this server.", 1000),
    "return_label": ("Return to panel", 80),
}
STYLES = {
    "gray": discord.ButtonStyle.secondary,
    "blue": discord.ButtonStyle.primary,
    "green": discord.ButtonStyle.success,
    "red": discord.ButtonStyle.danger,
}


def defaults():
    return dict(
        panel=panel_defaults()
        | dict(
            name="Ask to DM/FR",
            header_mode="ky",
            footer_mode="ky",
            header_title="ASK TO DM/FR",
            dashboard_artwork=True,
            body="Ask permission before sending a direct message or friend request. "
            "Permission can be withdrawn at any time.",
            header_finish="silver_neon",
            footer_finish="silver_neon",
            text_finish="silver_neon",
        ),
        **{key: value for key, (value, _) in TEXT.items()},
        request_emoji="",
        inbox_emoji="",
        request_button_style="gray",
        inbox_button_style="gray",
    )


def validate(value):
    if not isinstance(value, dict) or set(value) - defaults().keys():
        raise ValueError("Choose valid request panel options.")
    value = defaults() | copy.deepcopy(value)
    value["panel"] = validate_panel(value["panel"])
    for key, (_, limit) in TEXT.items():
        if not isinstance(value[key], str) or len(value[key]) > limit:
            raise ValueError(f"Keep {key.replace('_', ' ')} within {limit} characters.")
        if key.endswith("_label") and not value[key].strip():
            raise ValueError("Request button and field labels cannot be blank.")
    for prefix in ("request", "inbox"):
        if value[prefix + "_button_style"] not in STYLES:
            raise ValueError("Choose a standard Discord button style.")
        emoji = value[prefix + "_emoji"]
        if not isinstance(emoji, str) or len(emoji) > 100:
            raise ValueError("Choose a valid button emoji.")
    return value


def introduction(text, name="community_introduction.png", color=None):
    from PIL import Image

    from ky_bot.design.menu_introductions import introduction_band
    from ky_bot.design.typography import font_file

    band = introduction_band("askdm", 1600, str(font_file("body")), font_size=44, text=text)
    if color:
        ink = Image.new("RGBA", band.size, color)
        ink.putalpha(band.getchannel("A"))
        band = ink
    stream = io.BytesIO()
    band.save(stream, "PNG")
    return discord.File(io.BytesIO(stream.getvalue()), filename=name)


def customize(view, design):
    """Replace presentation only; retain native callbacks and participant authorization."""
    from .views import Form, Inbox, PublicPanel, safe

    design = validate(design)
    public = isinstance(view, PublicPanel)
    data = copy.deepcopy(design["panel"])
    if not public:
        data.update(title="", body="", sections=[])
    generated, files = render(data)
    panel = generated.children[0]
    old = list(view.panel.children)
    for item in old:
        view.panel.remove_item(item)
    # Place member controls before optional custom sections and the footer.
    position = next(
        (
            i
            for i, item in enumerate(panel.children)
            if isinstance(item, discord.ui.MediaGallery)
            and any(
                "custom_section_" in entry.media.url or "custom_footer" in entry.media.url
                for entry in item.items
            )
        ),
        len(panel.children),
    )
    additions = []

    def heading(text, suffix):
        if not text.strip():
            return
        from ky_bot.checklists.artwork import title_image
        from ky_bot.design.metallic import using_palette

        style = data.get("styling")
        finish, palette, color = (
            resolve(style, "sections") if style else (data["text_finish"], None, data["text_color"])
        )
        with using_palette(palette):
            raw = title_image(
                text,
                finish,
                color,
                resolve(style, "lines")[2] if style else data["line_color"],
                layout=data.get("line_layout"),
            )
        name = "ask_custom_" + suffix + ".png"
        files.append(discord.File(io.BytesIO(raw), filename=name))
        additions.append(discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://" + name)))

    if public:
        controls = {
            item.accessory.custom_id: item.accessory
            for item in old
            if isinstance(item, discord.ui.Section)
        }
        for prefix, ident in (("request", "ky:ask:entry"), ("inbox", "ky:ask:inbox")):
            heading(design[prefix + "_heading"], prefix)
            original = controls[ident]
            control = discord.ui.Button(
                label=design[prefix + "_label"],
                custom_id=ident,
                emoji=design[prefix + "_emoji"] or None,
                style=STYLES[design[prefix + "_button_style"]],
                disabled=original.disabled,
            )
            control.callback = original.callback
            additions.append(
                discord.ui.Section(safe(design[prefix + "_text"]) or "\u200b", accessory=control)
            )
        if design["request_note"].strip():
            additions.append(discord.ui.TextDisplay("-# " + safe(design["request_note"])))
    else:
        for item in old:
            if isinstance(item, discord.ui.MediaGallery):
                continue
            if isinstance(view, Form):
                if isinstance(item, discord.ui.TextDisplay) and item.content.startswith(
                    "**NEW REQUEST**"
                ):
                    item.content = (
                        "**"
                        + safe(design["form_heading"])
                        + "**\n"
                        + safe(design["form_description"])
                    )
                if isinstance(item, discord.ui.ActionRow):
                    for control in item.children:
                        if isinstance(control, discord.ui.UserSelect):
                            control.placeholder = design["recipient_label"]
                        elif isinstance(control, discord.ui.Select):
                            control.placeholder = design["kind_label"]
                if isinstance(item, discord.ui.Section):
                    for text in item.children:
                        if text.content.startswith("**PRIVATE REASON**"):
                            text.content = (
                                "**"
                                + safe(design["reason_label"])
                                + "**\nOptional context for the recipient and staff."
                            )
                    if item.accessory.label == "Continue":
                        item.accessory.label = design["review_label"]
                    elif item.accessory.label == "Cancel":
                        item.accessory.label = design["cancel_label"]
            if isinstance(view, Inbox) and isinstance(item, discord.ui.TextDisplay):
                if item.content.startswith("**YOUR REQUESTS**"):
                    item.content = (
                        "**" + safe(design["inbox_heading"]) + "**\n" + safe(design["inbox_text"])
                    )
                elif item.content == "You have no pending or accepted requests in this server.":
                    item.content = safe(design["inbox_empty"]) or "\u200b"
            additions.append(item)
        if isinstance(view, Form):
            cancel = discord.ui.Button(label=design["cancel_label"])

            async def close(i):
                closed = discord.ui.LayoutView()
                closed.add_item(discord.ui.TextDisplay("Request form closed. No request was sent."))
                await i.response.edit_message(view=closed, attachments=[])
                view.stop()

            cancel.callback = close
            additions.append(discord.ui.ActionRow(cancel))
        channel = data.get("channel")
        if channel and isinstance(view, (Form, Inbox)):
            additions.append(
                discord.ui.ActionRow(
                    discord.ui.Button(
                        label=design["return_label"],
                        url=f"https://discord.com/channels/{view.guild}/{channel}",
                    )
                )
            )
    children = list(panel.children)
    for item in children:
        panel.remove_item(item)
    for item in children[:position] + additions + children[position:]:
        panel.add_item(item)
    if design["description"].strip():
        file = introduction(
            design["description"],
            color=(resolve(data["styling"], "body")[2] if data.get("styling") else None),
        )
        files.append(file)
        gallery = discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://" + file.filename))
        children = list(panel.children)
        children.insert(1 if data["header_mode"] != "none" else 0, gallery)
        for item in list(panel.children):
            panel.remove_item(item)
        for item in children:
            panel.add_item(item)
    if (
        len(list(generated.walk_children())) > 40
        or len(files) > 10
        or generated.content_length() > 4000
    ):
        for file in files:
            file.close()
        generated.stop()
        raise ValueError("This request panel is too long. Shorten its text or remove a section.")
    view.clear_items()
    generated.remove_item(panel)
    view.add_item(panel)
    view.panel = panel
    generated.stop()
    return files
