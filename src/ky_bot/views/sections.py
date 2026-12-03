"""Consistent section rules and a separate bottom navigation area."""

import discord

NAVIGATION_LABELS = {
    "back",
    "close",
    "close menu",
    "all guides",
    "back to editing",
    "cancel",
    "home",
    "return",
    "refresh",
    "return home",
    "return to home",
    "return to main menu",
    "main menu",
    "return to editing",
    "cancel setup",
    "all embeds",
    "back to logs",
    "back to welcome",
    "back to general",
    "next page",
    "previous page",
}


def return_button(item):
    if not isinstance(item, discord.ui.Button):
        return False
    label = (item.label or "").casefold()
    return label in {
        "home",
        "return home",
        "return to home",
        "return to main menu",
        "main menu",
    } or (label == "back" or label.startswith("back to "))


def category_heading(item):
    return isinstance(item, discord.ui.MediaGallery) and any(
        "ky_strip_" in entry.media.url.rsplit("/", 1)[-1] for entry in item.items
    )


def preview_action(item):
    controls = (
        [item.accessory]
        if isinstance(item, discord.ui.Section)
        else item.children
        if isinstance(item, discord.ui.ActionRow)
        else []
    )
    return not navigation_item(item) and any(
        isinstance(control, discord.ui.Button)
        and (control.label or "").casefold().startswith("preview")
        for control in controls
    )


def navigation_item(item):
    if isinstance(item, discord.ui.Section):
        # A Refresh accessory on a feature row (e.g. Saved Embeds) reloads that
        # feature; it is not part of the bottom navigation group.
        if (
            isinstance(item.accessory, discord.ui.Button)
            and (item.accessory.label or "").casefold() == "refresh"
            and item.children
            and item.children[0].content.split("\n", 1)[0].strip("* ").casefold()
            not in {"refresh", "refresh menu", "reload settings"}
        ):
            return False
        buttons = [item.accessory]
    elif isinstance(item, discord.ui.ActionRow):
        buttons = item.children
        if any(
            isinstance(button, discord.ui.Button)
            and (button.label or "").casefold().startswith("preview")
            for button in buttons
        ) and all(
            isinstance(button, discord.ui.Button)
            and (
                (button.label or "").casefold().startswith("preview")
                or (button.label or "").casefold() == "refresh"
            )
            for button in buttons
        ):
            return False
    else:
        return False
    return any(
        isinstance(button, discord.ui.Button)
        and ((button.label or "").casefold() in NAVIGATION_LABELS or return_button(button))
        for button in buttons
    )


def navigation_divider(panel, item):
    """Whether this rule separates the general navigation from menu content."""
    if not isinstance(item, discord.ui.Separator):
        return False
    children = list(panel.children)
    index = children.index(item)
    if index + 1 < len(children) and navigation_item(children[index + 1]):
        return True
    return (
        index + 2 < len(children)
        and isinstance(children[index + 1], discord.ui.TextDisplay)
        and navigation_item(children[index + 2])
    )


def menu_description(content):
    """Use the Command Center's small description text, keeping bold labels intact."""
    lines = content.split("\n")
    if not lines[0].startswith("**"):
        return content
    return "\n".join(
        [lines[0]]
        + [line if not line or line.startswith("-# ") else "-# " + line for line in lines[1:]]
    )


def section_dividers(
    panel: discord.ui.Container,
    *,
    normalize_descriptions: bool = True,
) -> None:
    """Space introductions, adjacent sections and navigation without doubling rules."""
    from ky_bot.design.controls import normalize_appearance_controls

    normalize_appearance_controls(panel)
    # Nested pages return one level; never stack a root shortcut beside Back.
    has_back = any(
        isinstance(item, discord.ui.Button)
        and (item.label or "").casefold() in NAVIGATION_LABELS
        and (item.label or "").casefold().startswith("back")
        for item in panel.walk_children()
    )
    if has_back:
        for child in list(panel.children):
            if (
                isinstance(child, discord.ui.Section)
                and isinstance(child.accessory, discord.ui.Button)
                and (child.accessory.label or "").casefold() == "home"
            ):
                panel.remove_item(child)
            elif isinstance(child, discord.ui.ActionRow):
                for button in list(child.children):
                    if (
                        isinstance(button, discord.ui.Button)
                        and (button.label or "").casefold() == "home"
                    ):
                        child.remove_item(button)
                if not child.children:
                    panel.remove_item(child)
    # Return controls always belong beside destination text, as right-side accessories.
    home_text = "**COMMAND CENTER**\n-# Return to the main Command Center."
    for child in list(panel.children):
        if (
            isinstance(child, discord.ui.Section)
            and isinstance(child.accessory, discord.ui.Button)
            and (child.accessory.label or "").casefold() == "home"
        ):
            child.children[0].content = home_text
    children = []
    for child in panel.children:
        if isinstance(child, discord.ui.ActionRow):
            returns = [button for button in child.children if return_button(button)]
            for button in returns:
                child.remove_item(button)
                content = (
                    "**BACK**\n-# Return to the previous menu."
                    if (button.label or "").casefold().startswith("back")
                    else home_text
                )
                if (
                    (button.label or "").casefold().startswith("back")
                    and children
                    and isinstance(children[-1], discord.ui.TextDisplay)
                ):
                    previous_text = children[-1].content
                    _, _, description = previous_text.partition("\n")
                    if (
                        description.removeprefix("-# ")
                        .casefold()
                        .startswith(("return ", "go back", "back to "))
                    ):
                        content = children.pop().content
                children.append(discord.ui.Section(content, accessory=button))
            if child.children:
                children.append(child)
        else:
            children.append(child)
    # Keep picker descriptions adjacent to the picker, without spacer components.
    children = [
        child
        for index, child in enumerate(children)
        if not (
            isinstance(child, discord.ui.Separator)
            and index > 0
            and index + 1 < len(children)
            and isinstance(children[index - 1], (discord.ui.TextDisplay, discord.ui.Section))
            and isinstance(children[index + 1], discord.ui.ActionRow)
            and any(
                isinstance(
                    control,
                    (
                        discord.ui.Select,
                        discord.ui.ChannelSelect,
                        discord.ui.RoleSelect,
                        discord.ui.UserSelect,
                        discord.ui.MentionableSelect,
                    ),
                )
                for control in children[index + 1].children
            )
        )
    ]
    # Footer artwork closes the menu after all navigation controls.
    footers = [
        child
        for child in children
        if isinstance(child, discord.ui.MediaGallery)
        and any(
            "footer" in item.media.url.rsplit("/", 1)[-1].lower()
            and not item.media.url.rsplit("/", 1)[-1].startswith("ky_strip_")
            for item in child.items
        )
    ]
    children = [child for child in children if child not in footers] + footers
    # A branded heading supplies its own rule. Preview actions use whitespace;
    # return navigation gets a rule above it, never after it or before the footer.
    cleaned = []
    for index, child in enumerate(children):
        if isinstance(child, discord.ui.Separator):
            following = next(
                (
                    item
                    for item in children[index + 1 :]
                    if not isinstance(item, discord.ui.Separator)
                ),
                None,
            )
            if (
                category_heading(following)
                or preview_action(following)
                or cleaned
                and navigation_item(cleaned[-1])
                or cleaned
                and isinstance(cleaned[-1], discord.ui.Separator)
            ):
                continue
        cleaned.append(child)
    children = cleaned
    for child in panel.children:
        panel.remove_item(child)
    branded_groups = any(
        isinstance(child, discord.ui.MediaGallery)
        and "attachment://ky_strip_" in str(child.to_component_dict())
        for child in children
    )
    previous = None
    for child in children:
        if normalize_descriptions and isinstance(child, discord.ui.Section):
            for text in child.children:
                text.content = menu_description(text.content)
        if (
            branded_groups
            and isinstance(previous, discord.ui.ActionRow)
            and any(not isinstance(control, discord.ui.Button) for control in previous.children)
            and isinstance(child, discord.ui.TextDisplay)
            and child.content.startswith("**")
        ):
            # Keep labels attached to their own picker, with a gap after the previous control.
            child.content = "-# \u200b\n" + child.content
        footer_boundary = (
            not isinstance(previous, discord.ui.Separator)
            and navigation_item(child)
            and not (
                isinstance(previous, discord.ui.TextDisplay)
                and len(panel.children) >= 2
                and isinstance(panel.children[-2], discord.ui.Separator)
            )
            and not navigation_item(previous)
        )
        if (
            isinstance(previous, discord.ui.Section)
            and (
                isinstance(child, discord.ui.Section)
                or isinstance(child, discord.ui.TextDisplay)
                and child.content.startswith("**")
            )
            and not navigation_item(previous)
            and not navigation_item(child)
        ):
            # Give ordinary control rows breathing room without adding components
            # to menus close to Discord's limit. Pickers remain beside their labels.
            text = previous.children[-1]
            gap = "\n-# \u200b"
            if not text.content.endswith(gap):
                text.content += gap
        if navigation_item(child) and isinstance(previous, discord.ui.Separator):
            # A spacer does not visually separate the footer controls. Reuse it as a rule.
            previous.visible = True
            previous.spacing = discord.SeparatorSpacing.small
        if (
            navigation_item(child)
            and isinstance(previous, discord.ui.TextDisplay)
            and len(panel.children) >= 2
            and isinstance(panel.children[-2], discord.ui.Separator)
        ):
            panel.children[-2].visible = True
            panel.children[-2].spacing = discord.SeparatorSpacing.small
        if footer_boundary:
            panel.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.small))
        panel.add_item(child)
        previous = child
