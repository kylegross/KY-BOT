"""Command Center controls for the same category menus edited in the dashboard."""

import discord

from .panels import category, choice, upgrade, validate


def configure(menu):
    from .views import TextForm

    session = menu.session
    panel = session.panel = upgrade(session.panel)
    groups = panel["categories"]
    selected = min(getattr(session, "category_index", 0), len(groups) - 1)
    group = groups[selected]

    async def refresh(i):
        if not i.response.is_done():
            await i.response.defer()
        await session.show(i, "panel")

    if getattr(session, "role_choice_editor", False):
        return choice_controls(menu, session, panel, group, refresh)

    async def content(i):
        async def save(event, values):
            panel.update(title=values["title"], description=values["description"])
            await refresh(event)

        await i.response.send_modal(
            TextForm(
                menu,
                "Role menu content",
                [
                    ("title", "Public menu title", panel["title"], 80),
                    (
                        "description",
                        "Centered italic KY BOT description",
                        panel["description"],
                        500,
                    ),
                ],
                save,
            )
        )

    menu.row("MENU CONTENT", "Header title and centered KY BOT introduction.", "Edit", content)
    style = discord.ui.Select(
        placeholder="Member interaction",
        options=[
            discord.SelectOption(label=label, value=key, default=panel["style"] == key)
            for key, label in (
                ("buttons", "Emoji buttons"),
                ("reactions", "Reaction emojis"),
                ("explained", "Explained choices"),
            )
        ],
    )

    async def set_style(i):
        panel["style"] = style.values[0]
        await refresh(i)

    style.callback = set_style
    menu.panel.add_item(discord.ui.ActionRow(style))
    picker = discord.ui.Select(
        placeholder="Custom category",
        options=[
            discord.SelectOption(
                label=item["name"] or f"Custom category {index + 1}",
                value=str(index),
                default=index == selected,
            )
            for index, item in enumerate(groups)
        ],
    )

    async def pick(i):
        session.category_index = int(picker.values[0])
        session.choice_index = 0
        await refresh(i)

    picker.callback = pick
    menu.panel.add_item(discord.ui.ActionRow(picker))

    async def add_category(i):
        if len(groups) >= 25:
            raise ValueError("Use up to 25 categories per menu.")
        groups.append(category())
        session.category_index, session.choice_index = len(groups) - 1, 0
        await refresh(i)

    menu.row(
        "CUSTOM CATEGORIES",
        "All categories share this menu’s header, footer and pages.",
        "Add category",
        add_category,
    )

    async def edit_category(i):
        async def save(event, values):
            group["name"] = values["title"]
            await refresh(event)

        await i.response.send_modal(
            TextForm(
                menu,
                "Category title",
                [("title", "Custom category title", group["name"], 80)],
                save,
            )
        )

    menu.row("CATEGORY TITLE", group["name"] or "Not configured", "Edit", edit_category)

    async def single(i):
        group["single"] = not group["single"]
        await refresh(i)

    menu.row(
        "CATEGORY LIMIT",
        "One role at a time" if group["single"] else "Multiple roles",
        "Change",
        single,
    )

    async def open_choices(i):
        session.role_choice_editor = True
        await refresh(i)

    menu.row(
        "EMOJI CHOICES",
        f"{len(group['choices'])} choices in this category.",
        "Manage",
        open_choices,
    )
    menu.picker("PUBLISH CHANNEL", panel, "channel", channels=True)

    async def appearance(i):
        from .appearance_editor import open_editor

        await i.response.defer()
        await open_editor(session, i)

    menu.row(
        "ARTWORK & FORMATTING",
        "Shared header, footer, lettering and color editor.",
        "Customize",
        appearance,
    )

    async def save(i):
        await session.save_entry("panels", validate(panel))
        await refresh(i)

    async def publish(i):
        await i.response.defer()
        await session.cog.publish(session, panel)
        await session.show(i, "self_assign", "Self-assign role menu published.")

    menu.row("SAVE DRAFT", "Save the same configuration used by the dashboard.", "Save", save)
    menu.row("PUBLISH", "Publish or update this member-facing menu.", "Publish", publish)


def choice_controls(menu, session, panel, group, refresh):
    from ky_bot.design.controls import FIELD_STYLES
    from ky_bot.design.typography import HEADING_LAYOUTS

    from .views import TextForm

    groups = panel["categories"]
    for key, label, options in (
        (
            "line_layout",
            "Category heading layout",
            {"inherit": "Follow default layout", **HEADING_LAYOUTS},
        ),
        (
            "heading_style",
            "Category text style",
            {"inherit": "Follow default text style", **FIELD_STYLES},
        ),
    ):
        control = discord.ui.Select(
            placeholder=label,
            options=[
                discord.SelectOption(
                    label=title, value=value, default=value == (group.get(key) or "inherit")
                )
                for value, title in options.items()
            ],
        )

        async def set_format(i, control=control, key=key):
            value = control.values[0]
            group[key] = None if key == "line_layout" and value == "inherit" else value
            await refresh(i)

        control.callback = set_format
        menu.panel.add_item(discord.ui.ActionRow(control))
    if group["choices"]:
        index = min(getattr(session, "choice_index", 0), len(group["choices"]) - 1)
        selected_choice = group["choices"][index]
        selector = discord.ui.Select(
            placeholder="Emoji | choice label",
            options=[
                discord.SelectOption(
                    label=f"{item['emoji']} | {item['label'] or 'New choice'}"[:100],
                    value=str(n),
                    default=n == index,
                )
                for n, item in enumerate(group["choices"])
            ],
        )

        async def pick_choice(i):
            session.choice_index = int(selector.values[0])
            await refresh(i)

        selector.callback = pick_choice
        menu.panel.add_item(discord.ui.ActionRow(selector))

        async def edit_choice(i):
            async def save(event, values):
                from ky_bot.admin_functions.autoreact.service import parse_emojis

                emojis = parse_emojis(values["emoji"], event.guild)
                if len(emojis) != 1:
                    raise ValueError("Choose one emoji for this role choice.")
                selected_choice.update(
                    emoji=emojis[0], label=values["label"], description=values["description"]
                )
                await refresh(event)

            await i.response.send_modal(
                TextForm(
                    menu,
                    "Emoji role choice",
                    [
                        ("emoji", "Emoji or server emoji name", selected_choice["emoji"], 100),
                        ("label", "Text beside emoji", selected_choice["label"], 80),
                        (
                            "description",
                            "Optional explanation",
                            selected_choice["description"],
                            150,
                        ),
                    ],
                    save,
                )
            )

        menu.row(
            "CHOICE TEXT & EMOJI", selected_choice["label"] or "Not configured", "Edit", edit_choice
        )
        role = discord.ui.RoleSelect(placeholder="Role given for this emoji", max_values=1)

        async def linked_role(i):
            await session.cog.service.checked_roles(
                session.guild, session.owner, [role.values[0].id], public=True
            )
            selected_choice["role"] = role.values[0].id
            await refresh(i)

        role.callback = linked_role
        menu.panel.add_item(discord.ui.ActionRow(role))

    async def add_choice(i):
        if sum(len(group["choices"]) for group in groups) >= 25:
            raise ValueError("Use up to 25 role choices per menu.")
        group["choices"].append(choice())
        session.choice_index = len(group["choices"]) - 1
        await refresh(i)

    menu.row(
        "ROLE CHOICES",
        "Emoji, member-facing label and corresponding server role.",
        "Add choice",
        add_choice,
    )

    async def remove_choice(i):
        if not group["choices"]:
            raise ValueError("There are no choices to remove.")
        index = min(getattr(session, "choice_index", 0), len(group["choices"]) - 1)
        group["choices"].pop(index)
        session.choice_index = max(0, index - 1)
        await refresh(i)

    async def remove_category(i):
        if len(groups) <= 1:
            raise ValueError("Keep at least one category in this menu.")
        groups.remove(group)
        session.category_index, session.role_choice_editor = 0, False
        await refresh(i)

    menu.row(
        "REMOVE CHOICE", "Remove this choice from the draft.", "Remove", remove_choice, danger=True
    )
    menu.row(
        "REMOVE CATEGORY",
        "Remove this category from the draft.",
        "Remove",
        remove_category,
        danger=True,
    )
