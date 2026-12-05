"""Category-first selection for dashboard channel fields."""

from collections import defaultdict
from html import escape

import discord


def channel_picker(
    guild,
    label,
    selected=(),
    *,
    name="channel",
    channels=None,
    multiple=False,
    required=False,
    placeholder="Disabled",
    include_categories=False,
    labeler=None,
):
    selected = {value for value in selected if value}
    choices = guild.text_channels if channels is None else channels
    groups = defaultdict(list)
    categories = {category.id: category.name for category in getattr(guild, "categories", ())}
    for channel in choices:
        if getattr(channel, "type", None) is discord.ChannelType.category:
            categories[channel.id] = channel.name
            if include_categories:
                groups[channel.id].append((channel.id, "Entire category"))
            continue
        parent = getattr(channel, "category_id", None)
        parent = parent if isinstance(parent, int) else 0
        groups[parent].append((channel.id, labeler(channel) if labeler else "#" + channel.name))

    def option(value, text, active=False):
        return f'<option value="{value}"{" selected" if active else ""}>{escape(text)}</option>'

    category_options, channel_options = [], []
    for key in [*categories, *(key for key in groups if key not in categories)]:
        if not groups[key]:
            continue
        title = categories.get(key, "Uncategorized")
        entries = groups[key]
        category_options.append(option(key, title, any(cid in selected for cid, _ in entries)))
        channel_options.append(
            f'<optgroup label="{escape(title, quote=True)}" data-category="{key}">'
            + "".join(option(cid, text, cid in selected) for cid, text in entries)
            + "</optgroup>"
        )
    multi = ' multiple size="5"' if multiple else ""
    category_choices = "".join(category_options)
    if not multiple:
        category_choices = option("", "Choose a category") + category_choices
    channel_choices = "".join(channel_options)
    if not multiple:
        channel_choices = option("", placeholder, not selected) + channel_choices
    return (
        '<div class="categorized-picker" data-channel-picker>'
        f"<label data-category-control hidden>Channel categories"
        f"<select data-channel-categories{multi}>{category_choices}</select></label>"
        f'<label>{escape(label)}<select name="{name}" data-category-channels{multi}'
        f"{' required' if required else ''}>{channel_choices}</select></label></div>"
    )
