"""Self-assign dashboard forms using shared KY BOT formatting definitions."""

import base64
import copy
import html
import json
import re

from ky_bot.design.controls import FIELD_STYLES
from ky_bot.design.typography import HEADING_LAYOUTS
from ky_bot.roles.panels import upgrade, validate

escape = html.escape


def field(path, label, value="", *, kind="text"):
    if "#RRGGBB" in label:
        from .command_center import color_field

        return color_field("menu." + path, label, str(value or ""), optional=True)
    return (
        f'<label>{escape(label)}<input type="{kind}" name="menu.{escape(path)}" '
        f'value="{escape(str(value or ""), quote=True)}"></label>'
    )


def select(path, label, options, value=""):
    options = options.items() if isinstance(options, dict) else options
    return (
        f'<label>{escape(label)}<select name="menu.{escape(path)}">'
        + "".join(
            f'<option value="{escape(str(key), quote=True)}"'
            f"{' selected' if str(key) == str(value) else ''}>{escape(text)}</option>"
            for key, text in options
        )
        + "</select></label>"
    )


def toggle(path, label, value):
    return (
        f'<input type="hidden" name="menu.{path}" value="false">'
        f'<label class="check"><input type="checkbox" name="menu.{path}" value="true"'
        f"{' checked' if value else ''}>{escape(label)}</label>"
    )


def section(title, hint, body, *, opened=False, name="role-settings"):
    return (
        f'<details name="{name}"{" open" if opened else ""}><summary><span>{title}</span>'
        f'<small>{hint}</small></summary><div class="role-config-body">{body}</div></details>'
    )


def roles(guild, path, label, value=0, *, multiple=False):
    options = [("", "Choose a server role…")] + [
        (str(role.id), role.name)
        for role in sorted(guild.roles, key=lambda r: r.position, reverse=True)
        if not role.is_default() and not role.managed
    ]
    if not multiple:
        return select(path, label, options, value)
    selected = set(value or [])
    return (
        f'<input type="hidden" name="menu.{path}" value=""><label>{label}'
        f'<select name="menu.{path}" multiple size="4">'
        + "".join(
            f'<option value="{key}"{" selected" if int(key) in selected else ""}>'
            f"{escape(text)}</option>"
            for key, text in options
            if key
        )
        + "</select></label>"
    )


def emojis(guild):
    options = [
        ("✨", "✨ | sparkles"),
        ("🌿", "🌿 | herb"),
        ("🌙", "🌙 | crescent_moon"),
        ("💙", "💙 | blue_heart"),
        ("🌍", "🌍 | earth_africa"),
        ("🎮", "🎮 | video_game"),
    ]
    options.extend(
        (str(item), f"{item} | {item.name}")
        for item in getattr(guild, "emojis", [])
        if item.is_usable()
    )
    return options


def categories(guild, panel):
    result = []
    for index, group in enumerate(panel["categories"]):
        prefix = f"categories.{index}"
        fields = '<div class="role-field-grid">' + field(
            prefix + ".name", "Category title", group["name"]
        )
        fields += select(
            prefix + ".line_layout",
            "Category heading layout",
            {"inherit": "Follow default layout", **HEADING_LAYOUTS},
            group.get("line_layout") or "inherit",
        )
        fields += select(
            prefix + ".heading_style",
            "Category text style",
            {"inherit": "Follow default text style", **FIELD_STYLES},
            group.get("heading_style", "inherit"),
        )
        fields += (
            toggle(prefix + ".single", "One role at a time in this category", group["single"])
            + "</div>"
        )
        for number, item in enumerate(group["choices"]):
            path = prefix + f".choices.{number}"
            options = emojis(guild)
            if item["emoji"] not in dict(options):
                options.append((item["emoji"], item["emoji"] + " | selected emoji"))
            fields += (
                '<section class="role-choice"><div class="role-choice-heading">'
                f'<h3>Choice {number + 1}</h3><button class="button" type="button" '
                f'data-role-remove-choice="{index}:{number}">Remove choice</button></div>'
                '<div class="role-choice-fields">'
                + select(path + ".emoji", "Emoji", options, item["emoji"])
                + field(path + ".label", "Text beside emoji", item["label"])
                + roles(guild, path + ".role", "Corresponding role", item["role"])
                + "</div>"
                + field(path + ".description", "Optional explanation", item.get("description", ""))
                + "</section>"
            )
        fields += (
            '<div class="setting-actions"><button class="button" type="button" '
            f'data-role-add-choice="{index}">Add choice</button><button class="button" '
            f'type="button" data-role-remove-category="{index}">Remove category</button></div>'
        )
        result.append(
            section(
                escape(group["name"] or f"Custom category {index + 1}"),
                f"{len(group['choices'])} choices",
                fields,
                opened=index == 0,
                name="role-categories",
            )
        )
    return (
        "".join(result)
        + '<button class="button" type="button" data-role-add-category>Add custom category</button>'
    )


def appearance(panel, palettes):
    data = panel["appearance"]
    layout = select(
        "appearance.line_layout",
        "Default lettering layout",
        HEADING_LAYOUTS,
        data["line_layout"] or "trailing",
    )
    for key, label in (
        ("title", "Main title layout"),
        ("body", "Message lettering layout"),
        ("footer", "Footer lettering layout"),
    ):
        layout += select(
            f"appearance.{key}_line_layout",
            label,
            {"inherit": "Follow default layout", **HEADING_LAYOUTS},
            data[f"{key}_line_layout"] or "inherit",
        )
    styles = select("category_style", "Category text style", FIELD_STYLES, panel["category_style"])
    styles += select("choice_style", "Choice label style", FIELD_STYLES, panel["choice_style"])
    for key, label in (
        ("title_style", "Title style"),
        ("body_style", "Additional text style"),
        ("footer_style", "Footer text style"),
    ):
        styles += select("appearance." + key, label, FIELD_STYLES, data[key])
    from .styling import editor as styling_editor

    return (
        section(
            "Lettering layouts",
            "Default, title, message, footer",
            layout,
            opened=True,
            name="role-format",
        )
        + section("Text styles", "All shared KY BOT text styles", styles, name="role-format")
        + styling_editor(data, "menu.appearance.styling", palettes)
    )


def artwork(panel, kind, palettes):
    data = panel["appearance"]
    fields = select(
        kind + "_mode",
        "Artwork",
        {"ky": "KY BOT design", "custom": "Uploaded image", "none": "No image"},
        panel[kind + "_mode"],
    )
    fields += (
        '<label>Upload image<input type="file" accept="image/png,image/jpeg,image/webp" '
        f'data-role-upload="{kind}"></label>'
    )
    fields += field(
        "appearance." + ("header_title" if kind == "header" else "footer_image_text"),
        "Header text · displayed in all caps" if kind == "header" else "Footer image text",
        data["header_title" if kind == "header" else "footer_image_text"],
    )
    if kind == "footer":
        fields += select(
            "footer_content",
            "Footer content",
            {
                "emblem": "KY BOT emblem",
                "text": "Custom text",
                "icon": "Custom icon",
                "none": "No footer content",
            },
            panel["footer_content"],
        )
        fields += (
            '<label>Custom footer icon<input type="file" '
            'accept="image/png,image/jpeg,image/webp" '
            'data-role-upload="footer_icon"></label>'
        )
        fields += field("appearance.footer_text", "Footer text", data["footer_text"])
    fields += toggle(kind + "_frame", "Show frame", panel[kind + "_frame"])
    fields += (
        f'<button type="button" class="button" data-role-remove-image="{kind}">'
        "Remove image</button>"
    )
    return fields


def editor(guild, panel, revision, base, *, palettes=None):
    panel = upgrade(panel)
    palettes = palettes or {}
    raw = {key: value for key, value in panel.items() if key not in {"published"}}

    def exact_ids(value):
        if isinstance(value, int) and not isinstance(value, bool) and value > 2**53 - 1:
            return str(value)
        if isinstance(value, list):
            return [exact_ids(item) for item in value]
        if isinstance(value, dict):
            return {key: exact_ids(item) for key, item in value.items()}
        return value

    data = escape(json.dumps(exact_ids(raw), ensure_ascii=False), quote=True)
    content = field("name", "Saved menu name", panel["name"]) + field(
        "title", "Public menu title", panel["title"]
    )
    content += (
        '<label>Centered italic KY BOT description<textarea name="menu.description">'
        f"{escape(panel['description'])}</textarea></label>"
    )
    content += select(
        "style",
        "Member interaction",
        {
            "buttons": "Emoji buttons",
            "reactions": "Reaction emojis",
            "explained": "Explained choices",
        },
        panel["style"],
    )
    content += select(
        "button_style",
        "Button style",
        {"primary": "Primary", "secondary": "Secondary", "success": "Success", "danger": "Danger"},
        panel["button_style"],
    )
    rules = roles(
        guild, "required_roles", "Required roles · optional", panel["required_roles"], multiple=True
    )
    rules += roles(
        guild, "blocked_roles", "Blocked roles · optional", panel["blocked_roles"], multiple=True
    )
    rules += toggle("exclude_bots", "Exclude bots", panel["exclude_bots"]) + toggle(
        "enabled", "Enable this menu", panel["enabled"]
    )
    channels = [("", "Choose a channel…")] + [
        (str(channel.id), channel.name) for channel in guild.text_channels
    ]
    delivery = select("channel", "Publish channel", channels, panel["channel"])
    delivery += (
        "<p>Publish additional independent menus in the same channel. "
        "Categories page inside each menu.</p>"
    )
    groups = [
        ("Content", "Name · Message · Interaction", content),
        (
            "Categories & choices",
            "Categories · Emojis · Roles",
            "<div data-role-categories>" + categories(guild, panel) + "</div>",
        ),
        ("Header", "Image · Title", artwork(panel, "header", palettes)),
        ("Footer", "Image · Text", artwork(panel, "footer", palettes)),
        ("Typography & styling", "Lettering · Colors · Palettes", appearance(panel, palettes)),
        ("Selection rules", "Eligibility · Limits", rules),
        ("Review & publish", "Channel · Draft · Publish", delivery),
    ]
    role_options = [
        (str(role.id), role.name)
        for role in guild.roles
        if not role.is_default() and not role.managed
    ]
    lookups = escape(
        json.dumps(
            dict(
                roles=role_options,
                emojis=emojis(guild),
                layouts=list(HEADING_LAYOUTS.items()),
                styles=list(FIELD_STYLES.items()),
            )
        ),
        quote=True,
    )
    return (
        '<article class="setting role-menu-editor" data-role-editor '
        f'data-lookups="{lookups}" data-preview-url="{base}/preview" '
        f'data-upload-url="{base}/image"><h2>Self-assign role menu</h2>'
        '<div class="role-editor-actions"><a class="button" href="?">All menus</a></div>'
        '<section class="role-live-preview"><h3>Member-facing message</h3>'
        '<p class="role-preview-explanation">Blank choices demonstrate layout. '
        "Roles will come from the selected server.</p>"
        "<div data-role-preview></div></section><h2>Configure this menu</h2>"
        f'<form method="post"><input name="entry" value="{panel["id"]}" type="hidden">'
        f'<input name="revision" type="hidden" value="{revision or ""}">'
        f'<input name="role_menu" type="hidden" value="{data}">'
        + "".join(
            section(escape(title), hint, body, opened=index == 1)
            for index, (title, hint, body) in enumerate(groups)
        )
        + '<div class="setting-actions"><button class="button" name="action" '
        'value="save">Save draft</button><button class="button primary" name="action" '
        'value="publish">Publish menu</button></div></form>'
        '<p role="status" data-role-editor-status></p></article>'
    )


def parse(form, existing, actor, palettes):
    """Accept only editable fields; publication bindings remain server-owned."""
    raw = json.loads(form.get("role_menu", "{}"))
    if not isinstance(raw, dict):
        raise ValueError("Refresh the role menu editor.")
    value = upgrade(existing)
    allowed = {
        "header_frame",
        "footer_frame",
        "footer_content",
        "footer_icon",
        "name",
        "title",
        "description",
        "style",
        "header_mode",
        "footer_mode",
        "category_style",
        "choice_style",
        "button_style",
        "required_roles",
        "blocked_roles",
        "exclude_bots",
        "appearance",
        "categories",
        "enabled",
        "channel",
    }
    value.update({key: copy.deepcopy(item) for key, item in raw.items() if key in allowed})
    for path, text in form.items():
        if not path.startswith("menu."):
            continue
        parts = path[5:].split(".")
        if parts[0] not in allowed or any(part.startswith("_") for part in parts):
            continue
        cursor = value
        for part in parts[:-1]:
            if isinstance(cursor, list):
                cursor = cursor[int(part)]
            else:
                if cursor.get(part) is None:
                    cursor[part] = {}
                cursor = cursor[part]
        key = parts[-1]
        item = text
        if key in {"role", "channel"}:
            item = int(text) if text else 0
        elif key in {"single", "enabled", "exclude_bots", "header_frame", "footer_frame"}:
            item = text == "true"
        elif key in {"required_roles", "blocked_roles"}:
            item = [int(v) for v in form.getall(path, []) if v]
        elif key.endswith("line_layout") or key in {"line_layout", "line_finish"}:
            item = None if text in {"inherit", "match", ""} else text
        elif key.endswith("color") and key != "color":
            item = text or None
        cursor[key] = item
    for kind in ("header", "footer"):
        data = value["appearance"]
        palette = data.get(kind + "_palette")
        if isinstance(palette, dict) and not any(palette.values()):
            data[kind + "_palette"] = None
        named = form.get("menu.palette." + kind)
        if named:
            if named not in palettes:
                raise ValueError("Choose a saved palette from this server.")
            data[kind + "_palette"] = copy.deepcopy(palettes[named])
    value["channel"] = int(value["channel"] or 0)
    for key in ("required_roles", "blocked_roles"):
        value[key] = [int(ident) for ident in value[key]]
    for group in value["categories"]:
        if not isinstance(group, dict) or not isinstance(group.get("choices"), list):
            raise ValueError("Refresh the custom category editor.")
        for item in group["choices"]:
            if not isinstance(item, dict):
                raise ValueError("Refresh the role choice editor.")
            item["role"] = int(item.get("role") or 0)
    value.update(id=existing["id"], actor=actor, message=existing.get("message", 0))
    return validate(value)


def preview_html(view, files):
    images = {}
    for file in files:
        file.fp.seek(0)
        images["attachment://" + file.filename] = (
            "data:image/png;base64," + base64.b64encode(file.fp.read()).decode()
        )

    def item(node):
        import discord

        if isinstance(node, discord.ui.MediaGallery):
            return "".join(
                f'<img src="{escape(images.get(image.media.url, image.media.url), quote=True)}" '
                f'alt="{escape(image.description or "KY BOT message artwork", quote=True)}" '
                'referrerpolicy="no-referrer">'
                for image in node.items
                if image.media.url in images or image.media.url.startswith("https://")
            )
        if isinstance(node, discord.ui.TextDisplay):
            text = escape(node.content)
            for marker, tag in (
                ("***", "strong"),
                ("**", "strong"),
                ("*", "em"),
                ("__", "u"),
                ("~~", "s"),
                ("`", "code"),
            ):
                pattern = re.escape(marker) + r"(.+?)" + re.escape(marker)
                text = re.sub(
                    pattern,
                    lambda match, tag=tag, marker=marker: (
                        f"<strong><em>{match[1]}</em></strong>"
                        if marker == "***"
                        else f"<{tag}>{match[1]}</{tag}>"
                    ),
                    text,
                )
            text = re.sub(
                r"\|\|(.+?)\|\|",
                r'<button type="button" class="role-preview-spoiler" '
                r'data-role-spoiler aria-expanded="false">\1</button>',
                text,
            )
            lines = []
            for line in text.split("\n"):
                if line.startswith("-# "):
                    lines.append("<small>" + line[3:] + "</small>")
                elif line.startswith("# ") or line.startswith("## "):
                    lines.append("<h3>" + line.lstrip("# ") + "</h3>")
                elif line.startswith("&gt; "):
                    lines.append("<blockquote>" + line[5:] + "</blockquote>")
                else:
                    lines.append(line)
            return '<div class="role-preview-text">' + "<br>".join(lines) + "</div>"
        if isinstance(
            node,
            (
                discord.ui.Select,
                discord.ui.UserSelect,
                discord.ui.RoleSelect,
                discord.ui.ChannelSelect,
            ),
        ):
            label = escape(node.placeholder or "Choose an option")
            return (
                '<label class="community-preview-select">'
                + label
                + "<select disabled><option>"
                + label
                + "</option></select></label>"
            )
        if isinstance(node, discord.ui.Button) or hasattr(node, "item"):
            button = node.item if hasattr(node, "item") else node
            emoji = escape(str(button.emoji or ""))
            if button.emoji and button.emoji.id:
                emoji = (
                    f'<img class="role-preview-emoji" src="{escape(str(button.emoji.url))}" '
                    f'alt="{escape(button.emoji.name or "emoji")}">'
                )
            return (
                f'<button type="button" class="button discord-button-{button.style.name}" disabled>'
                f"{emoji} {escape(button.label or '')}</button>"
            )
        if isinstance(node, discord.ui.Separator):
            return '<hr class="role-preview-divider">' if node.visible else ""
        if isinstance(node, discord.ui.Section):
            return (
                '<div class="role-preview-section">'
                + "".join(item(child) for child in node.children)
                + item(node.accessory)
                + "</div>"
            )
        if isinstance(node, discord.ui.ActionRow):
            controls = []
            for child in node.children:
                button = child.item if hasattr(child, "item") else child
                ident = getattr(button, "custom_id", "") or ""
                if ":page:" in ident:
                    controls.append(
                        '<button class="button" type="button" '
                        f'data-role-preview-page="{ident.rsplit(":", 1)[1]}"'
                        f"{' disabled' if button.disabled else ''}>{escape(button.label)}</button>"
                    )
                elif getattr(button, "disabled", False) and (
                    getattr(button, "label", "") or ""
                ).startswith("Page "):
                    controls.append(f"<span>{escape(button.label)}</span>")
                else:
                    controls.append(item(child))
            return '<div class="role-preview-buttons">' + "".join(controls) + "</div>"
        return "".join(item(child) for child in getattr(node, "children", []))

    return '<div class="role-message-preview">' + item(view) + "</div>"
