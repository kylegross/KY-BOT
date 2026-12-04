"""Shared self-assign menu schema and real member-facing Discord rendering."""

import base64
import copy
import io
import uuid

import discord

from ky_bot.custom_embeds.model import defaults as embed_defaults
from ky_bot.custom_embeds.model import render as render_embed
from ky_bot.custom_embeds.model import styled
from ky_bot.custom_embeds.model import validate as validate_embed
from ky_bot.design.controls import FIELD_STYLES
from ky_bot.design.typography import HEADING_LAYOUTS
from ky_bot.errors import report_error, send_private
from ky_bot.views.media import NoAltMediaGalleryItem


def category():
    return dict(
        id=uuid.uuid4().hex,
        name="",
        single=False,
        heading_style="inherit",
        line_layout=None,
        choices=[],
    )


def choice():
    return dict(id=uuid.uuid4().hex, emoji="✨", label="", role=0, description="")


def upgrade(panel):
    result = copy.deepcopy(panel)
    appearance = embed_defaults() | dict(
        header_finish="silver_neon",
        footer_finish="silver_neon",
        text_finish="silver_neon",
        line_layout="trailing",
        title_style="decorative",
    )
    appearance.update(result.get("appearance", {}))
    result.setdefault("version", 2)
    result.setdefault("name", result.get("title", "New role menu"))
    result.setdefault("description", "Choose a role below. Click it again to remove it.")
    result.setdefault("style", "buttons")
    result.setdefault("header_mode", "ky")
    result.setdefault("footer_mode", "ky")
    result.setdefault("category_style", "decorative")
    result.setdefault("choice_style", "plain")
    result.setdefault("button_style", "secondary")
    result.setdefault("required_roles", [])
    result.setdefault("blocked_roles", [])
    result.setdefault("exclude_bots", True)
    result.setdefault("header_frame", True)
    result.setdefault("footer_frame", True)
    result.setdefault("footer_content", "emblem")
    result.setdefault("footer_icon", None)
    result["appearance"] = appearance
    if "categories" not in result:
        group = category() | dict(name="Choose your roles", single=result.get("single", False))
        group["choices"] = [
            choice() | dict(role=key, label="Role", emoji=emoji)
            for key, emoji in zip(
                result.get("roles", []), ["✨", "🌿", "🌙", "💙", "🎮"] * 5, strict=False
            )
        ]
        result["categories"] = [group]
    return result


def validate(panel, *, publish=False):
    from ky_bot.admin_functions.autoreact.service import emoji_key

    value = upgrade(panel)
    if value["footer_content"] not in {"emblem", "text", "icon", "none"}:
        raise ValueError("Choose a supported footer content style.")
    if value["footer_icon"]:
        validate_embed(embed_defaults() | dict(header=value["footer_icon"]))
    if value["style"] not in {"buttons", "reactions", "explained"}:
        raise ValueError("Choose emoji buttons, reaction emojis, or explained choices.")
    for key in ("header_mode", "footer_mode"):
        if value[key] not in {"ky", "custom", "none"}:
            raise ValueError("Choose KY BOT artwork, an uploaded image, or no image.")
        if (
            publish
            and value[key] == "custom"
            and not value["appearance"].get(key.removesuffix("_mode"))
        ):
            raise ValueError("Upload the custom image before publishing.")
    if publish and value["footer_content"] == "icon" and not value["footer_icon"]:
        raise ValueError("Upload the custom footer icon before publishing.")
    for key, maximum in (("name", 64), ("title", 80), ("description", 500)):
        if not isinstance(value[key], str) or len(value[key]) > maximum:
            raise ValueError(f"Keep {key} within {maximum} characters.")
    if publish and not value["title"].strip():
        raise ValueError("Give the public role menu a title.")
    if value["category_style"] not in FIELD_STYLES or value["choice_style"] not in FIELD_STYLES:
        raise ValueError("Choose a supported text style.")
    if value["button_style"] not in {"primary", "secondary", "success", "danger"}:
        raise ValueError("Choose a supported button style.")
    value["appearance"] = validate_embed(value["appearance"], publish=False)
    groups = value["categories"]
    if not isinstance(groups, list) or not 1 <= len(groups) <= 25:
        raise ValueError("Use between 1 and 25 custom categories.")
    all_ids, roles, emojis = set(), [], set()
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("Use valid custom category settings.")
        if not isinstance(group.get("name"), str) or len(group["name"]) > 80:
            raise ValueError("Keep category titles within 80 characters.")
        if publish and not group["name"].strip():
            raise ValueError("Name every category before publishing.")
        if group.get("line_layout") not in (None, *HEADING_LAYOUTS):
            raise ValueError("Choose a supported category heading layout.")
        if group.get("heading_style", "inherit") not in ("inherit", *FIELD_STYLES):
            raise ValueError("Choose a supported category text style.")
        items = group.get("choices")
        if not isinstance(items, list) or len(items) > 25 or publish and not items:
            raise ValueError("Add choices to every category before publishing, up to 25 total.")
        for item in [group, *items]:
            if not isinstance(item, dict):
                raise ValueError("Use valid role choices.")
            ident = item.get("id", "")
            if (
                not isinstance(ident, str)
                or len(ident) != 32
                or any(c not in "0123456789abcdef" for c in ident)
            ):
                raise ValueError(
                    "This category or choice identifier is invalid. Refresh the editor."
                )
            if ident in all_ids:
                raise ValueError("Category and choice identifiers must be unique.")
            all_ids.add(ident)
        for item in items:
            if not isinstance(item.get("label"), str) or len(item["label"]) > 80:
                raise ValueError("Keep choice labels within 80 characters.")
            if (
                not isinstance(item.get("description", ""), str)
                or len(item.get("description", "")) > 150
            ):
                raise ValueError("Keep choice explanations within 150 characters.")
            if (
                not isinstance(item.get("emoji"), str)
                or not item["emoji"]
                or len(item["emoji"]) > 100
            ):
                raise ValueError("Choose an emoji for each choice.")
            if publish and (not item["label"].strip() or not item.get("role")):
                raise ValueError("Give every choice a label and a corresponding server role.")
            role = item.get("role", 0)
            if not isinstance(role, int) or role < 0 or role >= 2**64:
                raise ValueError("Choose a valid role from this server.")
            if role:
                if role in roles:
                    raise ValueError("Offer each role only once within a menu.")
                roles.append(role)
            key = emoji_key(item["emoji"])
            if value["style"] == "reactions" and key in emojis:
                raise ValueError(
                    "Reaction menus need a different emoji for every choice across all pages."
                )
            emojis.add(key)
    total = sum(len(group["choices"]) for group in groups)
    if total > (20 if value["style"] == "reactions" else 25):
        raise ValueError("Use up to 20 reaction choices or 25 button choices in one menu.")
    for key in ("required_roles", "blocked_roles"):
        if not isinstance(value[key], list) or len(value[key]) > 25:
            raise ValueError("Choose up to 25 eligibility roles.")
    value["roles"] = roles
    return value


def pages(panel):
    blocks = [
        (group, group["choices"][index : index + 5])
        for group in panel["categories"]
        for index in range(0, max(1, len(group["choices"])), 5)
    ]
    size = 1 if panel["style"] == "explained" else 2
    return [blocks[index : index + size] for index in range(0, len(blocks), size)]


def prepare_artwork(panel, data):
    from ky_bot.design.embed_styling import appearance

    data.update(appearance(data))
    from PIL import Image, ImageOps

    from ky_bot.design.collection import floral_background
    from ky_bot.design.footers import centered_overlay, rectangular_frame
    from ky_bot.design.headers import design_file
    from ky_bot.design.metallic import using_palette

    for kind in ("header", "footer"):
        mode, finish = panel[kind + "_mode"], data[kind + "_finish"]
        if mode == "none":
            data[kind] = None
            continue
        palette = data.get(kind + "_palette")
        with using_palette(palette):
            if mode == "custom" and data[kind]:
                image = Image.open(io.BytesIO(base64.b64decode(data[kind]))).convert("RGBA")
                if palette and data.get(kind + "_tint"):
                    from ky_bot.design.metallic import tint

                    image = tint(image)
                if kind == "header" and panel["header_frame"]:
                    image.alpha_composite(rectangular_frame(finish, image.size, matte=True))
            elif kind == "header":
                image = Image.open(
                    io.BytesIO(design_file(finish, framed=panel["header_frame"], compact=True))
                ).convert("RGBA")
            else:
                image = floral_background(finish, (1600, 150))
            if kind == "footer":
                if panel["footer_content"] == "emblem":
                    image.alpha_composite(centered_overlay(finish, image.size))
                elif panel["footer_content"] == "icon" and panel["footer_icon"]:
                    icon = Image.open(io.BytesIO(base64.b64decode(panel["footer_icon"]))).convert(
                        "RGBA"
                    )
                    icon = ImageOps.contain(icon, (image.height * 2 // 3, image.height * 2 // 3))
                    image.alpha_composite(
                        icon, ((image.width - icon.width) // 2, (image.height - icon.height) // 2)
                    )
                if panel["footer_frame"]:
                    image.alpha_composite(rectangular_frame(finish, image.size, matte=True))
                if panel["footer_content"] in {"emblem", "icon", "none"}:
                    data["footer_image_text"] = ""
            output = io.BytesIO()
            image.save(output, "PNG")
            data[kind] = base64.b64encode(output.getvalue()).decode()
            data[kind + "_palette"] = None
            if palette and not data[kind + "_text_color"]:
                data[kind + "_text_color"] = palette["base"]


def render(panel, page=0, *, preview=False):
    from ky_bot.checklists.artwork import title_image
    from ky_bot.design.collection import COLOURS
    from ky_bot.design.menu_introductions import introduction_band
    from ky_bot.design.typography import font_file

    panel = validate(panel)
    choices = pages(panel)
    page = max(0, min(page, len(choices) - 1))
    from ky_bot.design.embed_styling import appearance, resolve
    from ky_bot.design.metallic import using_palette

    data = appearance(copy.deepcopy(panel["appearance"]))
    line_color = data["line_color"] or COLOURS.get(data["line_finish"])
    footer_text = data["footer_text"]
    data.update(name=panel["name"] or "Role menu", body="", footer_text="", sections=[])
    data["header_title"] = (data["header_title"] or panel["title"]).upper()
    prepare_artwork(panel, data)
    view, files = render_embed(data, prepared=True)
    container = view.children[0]
    footer = container.children[-1] if data["footer"] else None
    if footer:
        container.remove_item(footer)

    def image(raw, name):
        files.append(discord.File(io.BytesIO(raw), filename=name))
        container.add_item(discord.ui.MediaGallery(NoAltMediaGalleryItem("attachment://" + name)))

    def styled_title(text, target, layout):
        finish, palette, color = (
            resolve(data["styling"], target)
            if data["styling"]
            else (data["text_finish"], None, data["text_color"])
        )
        with using_palette(palette):
            return title_image(text, finish, color, line_color, layout=layout)

    if panel["description"].strip():
        band = introduction_band(
            "self_assign_roles", 1600, str(font_file("body")), text=panel["description"]
        )
        buffer = io.BytesIO()
        band.save(buffer, "PNG")
        image(buffer.getvalue(), "role_description.png")
    for index, (group, items) in enumerate(choices[page]):
        style = group.get("heading_style", "inherit")
        style = panel["category_style"] if style == "inherit" else style
        if style == "decorative":
            image(
                styled_title(
                    group["name"] or "Your custom category",
                    "sections",
                    layout=group.get("line_layout") or data["line_layout"] or "trailing",
                ),
                f"role_category_{index}.png",
            )
        else:
            container.add_item(discord.ui.TextDisplay(styled(group["name"] or "Category", style)))
        buttons = []
        for item in items:
            label = item["label"] or "Choice label"
            if panel["style"] == "reactions":
                container.add_item(
                    discord.ui.TextDisplay(
                        styled(
                            f"{item['emoji']} | {label}",
                            "special"
                            if panel["choice_style"] == "decorative"
                            else panel["choice_style"],
                        )
                    )
                )
            else:
                control = RoleButton(
                    panel["id"],
                    "toggle",
                    item["id"],
                    label=label,
                    emoji=item["emoji"],
                    style=panel["button_style"],
                    disabled=preview or not item["role"],
                )
                if panel["style"] == "explained":
                    text = styled(
                        f"{item['emoji']} {label}",
                        "special"
                        if panel["choice_style"] == "decorative"
                        else panel["choice_style"],
                    )
                    if item.get("description"):
                        text += "\n" + item["description"]
                    container.add_item(discord.ui.Section(text, accessory=control))
                else:
                    buttons.append(control)
        if buttons:
            container.add_item(discord.ui.ActionRow(*buttons))
    if len(choices) > 1:
        container.add_item(
            discord.ui.ActionRow(
                RoleButton(
                    panel["id"],
                    "page",
                    str(max(0, page - 1)),
                    label="Previous page",
                    disabled=page == 0,
                ),
                discord.ui.Button(label=f"Page {page + 1} of {len(choices)}", disabled=True),
                RoleButton(
                    panel["id"],
                    "page",
                    str(min(len(choices) - 1, page + 1)),
                    label="Next page",
                    disabled=page == len(choices) - 1,
                ),
            )
        )
    if footer_text:
        if data["footer_style"] == "decorative":
            image(
                styled_title(
                    footer_text,
                    "footerText",
                    layout=data["footer_line_layout"] or data["line_layout"] or "trailing",
                ),
                "role_footer_text.png",
            )
        else:
            container.add_item(discord.ui.TextDisplay(styled(footer_text, data["footer_style"])))
    if footer:
        container.add_item(footer)
    if view.total_children_count > 40 or view.content_length() > 4000 or len(files) > 10:
        for file in files:
            file.close()
        raise ValueError("Shorten this menu’s text so its controls fit within Discord’s limits.")
    return view, files


class RoleButton(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"kyrole2:(?P<panel>[a-f0-9]{32}):(?P<action>toggle|page):(?P<value>[a-f0-9]{1,32})",
):
    def __init__(
        self, panel, action, value, *, label="Select", emoji=None, style="secondary", disabled=False
    ):
        self.panel, self.action, self.value = panel, action, value
        super().__init__(
            discord.ui.Button(
                label=label,
                emoji=emoji,
                style=getattr(discord.ButtonStyle, style),
                disabled=disabled,
                custom_id=f"kyrole2:{panel}:{action}:{value}",
            )
        )

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        result = cls(match["panel"], match["action"], match["value"])
        result.item = item
        return result

    async def callback(self, i):
        try:
            cog = i.client.get_cog("RoleManagement")
            if cog is None:
                raise ValueError("Role menus are temporarily unavailable.")
            if self.action == "page":
                await i.response.defer()
                await cog.role_page(i, self.panel, int(self.value))
            else:
                await i.response.defer(ephemeral=True, thinking=True)
                assigned = await cog.service.role_choice(i, self.panel, self.value)
                await send_private(i, "Role assigned." if assigned else "Role removed.")
        except ValueError as error:
            await send_private(i, str(error))
        except Exception as error:
            await report_error(i, error)
