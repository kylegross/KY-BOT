"""Checklist forms composed from the shared dashboard disclosures and color editor."""

from datetime import UTC, datetime
from html import escape
from urllib.parse import urlencode

from ky_bot.checklists.schedule import OFFSETS, reminder_value

from . import ROOT
from .channel_picker import channel_picker
from .custom_embeds import field
from .roles import select
from .styling import editor as styling_editor
from .ticket_editor import fold


def hidden(name, value):
    # Checklist revisions start at zero; the generic role helper treats zero as empty.
    text = "" if value is None else str(value)
    return f'<input type="hidden" name="{name}" value="{escape(text, quote=True)}">'


def actions(body):
    return '<div class="setting-actions">' + body + "</div>"


def button(label, action, *, primary=False, **attrs):
    attributes = " ".join(
        f'{key}="{escape(str(value), quote=True)}"' for key, value in attrs.items()
    )
    return (
        f'<button class="button{" primary" if primary else ""}" type="submit" '
        f'name="action" value="{action}" {attributes}>{escape(label)}</button>'
    )


def form_start(base, board, *, task=None, revision=None):
    return (
        f'<form method="post" action="{base}">'
        + hidden("entry", board["channel"])
        + (hidden("task", task) if task is not None else "")
        + (hidden("revision", revision) if revision is not None else "")
    )


def moves():
    return [
        ("", "Keep current position"),
        ("up", "Move up"),
        ("down", "Move down"),
        ("top", "Move to top"),
        ("bottom", "Move to bottom"),
    ]


def toggle(name, label, checked=False):
    return (
        f'<label class="check"><input type="checkbox" name="{name}"'
        f"{' checked' if checked else ''}>{label}</label>"
    )


def uploads(profile):
    output = ""
    for key, label in (
        ("header_background", "Header background"),
        ("footer_background", "Footer background"),
        ("footer_icon", "Footer icon"),
    ):
        output += (
            f'<label>{label}<input type="file" name="{key}" '
            'accept="image/png,image/jpeg,image/webp"></label>'
            + toggle(
                "clear_" + key,
                "Restore KY BOT artwork" if key != "footer_icon" else "Remove custom icon",
            )
        )
    return output


def setup(guild, board, value, draft, design_revision, palettes):
    profile, existing = value["profile"], bool(board)
    channel = value["channel"]
    base = f"{ROOT}manage/{guild.id}/checklists"
    source = draft["source_revision"] if draft else board["revision"] if board else ""
    result = (
        '<form id="checklist-setup-form" method="post" enctype="multipart/form-data" '
        f'action="{base}" '
        "data-checklist-setup>"
        + hidden("entry", channel)
        + hidden("source_revision", "" if source is None else source)
        + hidden("draft_revision", draft["revision"] if draft else "")
        + hidden("design_revision", design_revision or "")
    )
    destination = channel_picker(
        guild,
        "Checklist channel",
        [channel] if channel else (),
        name="channel",
        placeholder="Choose a text channel",
    )
    destination += (
        '<p class="settings-help">One checklist per channel. Authorized messages become '
        "tasks; originals are removed only after saving the task and attachments.</p>"
    )
    result += fold("Channel & delivery", destination, opened=True, group="checklist-settings")
    roles = [("0", "Administrators & Manage Server")] + [
        (str(role.id), role.name)
        for role in sorted(guild.roles, key=lambda r: r.position, reverse=True)
        if not role.is_default() and not role.managed
    ]
    result += fold(
        "Title & access",
        field("name", "Checklist title", value["name"], maximum=64)
        + select("role_id", "Authorized role · optional", roles, str(value["role_id"]))
        + '<p class="settings-help">Administrators and Manage Server members retain access.</p>',
        group="checklist-settings",
    )
    result += fold(
        "Categories to add",
        field(
            "categories_to_add",
            "Category names · comma separated",
            ", ".join(value.get("categories_to_add", [])),
            maximum=500,
        )
        + '<p class="settings-help">Added on publish. Existing categories and tasks are kept.</p>',
        group="checklist-settings",
    )
    logs = toggle("log_enabled", "Enable checklist logs", bool(value["log_channel"]))
    logs += (
        "<div data-checklist-log-channel"
        + ("" if value["log_channel"] else " hidden")
        + ">"
        + channel_picker(
            guild,
            "Separate checklist log channel",
            [value["log_channel"]] if value["log_channel"] else (),
            name="log_channel",
            placeholder="Disabled",
        )
        + "</div>"
        '<p class="settings-help">Standard KY BOT logs. Use a separate channel.</p>'
    )
    result += fold("Checklist logs", logs, group="checklist-settings")
    images = uploads(profile)
    header, remaining = images.split("<label>Footer background", 1)
    footer = "<label>Footer background" + remaining
    header += (
        '<label>Banner height<input type="number" name="height" min="120" max="600" '
        f'value="{profile["height"]}"></label>'
        + toggle("framed", "Frame artwork", profile["framed"])
    )
    result += fold("Header artwork", header, group="checklist-settings")
    kind = profile.get("footer_kind") or (
        "text" if profile["footer_text"] else "icon" if profile["footer_icon"] else "emblem"
    )
    footer += select(
        "footer_kind",
        "Footer center",
        [("emblem", "KY BOT emblem"), ("text", "Custom text"), ("icon", "Custom icon")],
        kind,
    )
    footer += field("footer_text", "Footer text", profile["footer_text"], maximum=200)
    result += fold("Footer artwork", footer, group="checklist-settings")
    colors = dict(
        text_finish=profile["style"],
        styling=profile.get("styling"),
        saved_colors=profile.get("saved_colors", {}),
        text_color=profile.get("text_color"),
        line_color=profile.get("line_color"),
        header_finish=profile.get("header_finish"),
        footer_finish=profile.get("footer_finish"),
        header_palette=profile.get("header_palette"),
        footer_palette=profile.get("footer_palette"),
    )
    result += styling_editor(
        colors,
        palettes=palettes,
        targets={
            "overall": "Overall design",
            "header": "Header artwork",
            "footer": "Footer artwork",
            "headerText": "Header lettering",
            "footerArtworkText": "Footer lettering",
            "title": "Category lettering",
            "lines": "Category lines",
            "accent": "Embed accent",
        },
    )
    result += "</form>"
    if board:
        delete = (
            form_start(base, board, revision=board["revision"])
            + hidden("message", board["message"] or "")
            + "<p>Remove this checklist, tasks, subtasks and categories. The channel, logs and "
            "discussion threads are kept. Deleted source messages cannot be restored.</p>"
            + toggle("confirm", "I understand this cannot be undone.").replace(
                'name="confirm"', 'name="confirm" value="delete"'
            )
            + actions(button("Delete checklist", "delete-board"))
            + "</form>"
        )
        result += fold("Delete checklist", delete, group="checklist-settings")
    result += actions(
        (button("Discard draft", "discard-draft", form="checklist-setup-form") if draft else "")
        + button("Save Draft", "draft", form="checklist-setup-form")
        + button(
            "Update & Publish" if existing else "Create & Publish",
            "publish",
            primary=True,
            form="checklist-setup-form",
        )
    )
    return result


def categories(service, base, board):
    result = (
        form_start(base, board)
        + field("category_name", "New category name", maximum=50)
        + actions(button("Add category", "category-add"))
        + "</form>"
    )
    for category in service.store.categories(board["channel"]):
        result += (
            form_start(base, board, revision=category["revision"])
            + hidden("category", category["id"])
            + field("category_name", "Category name", category["name"], maximum=50)
            + select("move", "Category order", moves()[1:], "up")
            + actions(
                button("Save name", "category-rename") + button("Move category", "category-move")
            )
            + "</form>"
        )
    return fold("Categories", result, opened=True, group="checklist-categories")


def task_editor(service, member, base, board, task):
    store = service.store
    if task and task["channel"] != board["channel"]:
        raise ValueError("Choose a task from this checklist.")
    is_new = task is None
    item = task or dict(
        id="", revision="", title="", category_id=None, priority="medium", due_at=None, done=False
    )
    choices = [("", "Uncategorized")] + [
        (str(c["id"]), c["name"]) for c in store.categories(board["channel"])
    ]
    main = (
        form_start(base, board, task=item["id"], revision=item["revision"]).replace(
            "<form ", "<form data-checklist-task ", 1
        )
        + field("title", "Task text", item["title"], maximum=4000, multiline=True)
        + select("category", "Category", choices, str(item["category_id"] or ""))
        + "<div data-checklist-inline-category><label>New category name<input "
        'name="inline_category_name" maxlength="50"></label><div class="setting-actions">'
        '<button class="button" type="button" data-checklist-add-category>'
        "Add &amp; select category</button>"
        '</div><p class="settings-help">Creating a category selects it here. Save Task applies '
        "the category and priority together.</p></div>"
        + select(
            "priority",
            "Priority",
            [("high", "High"), ("medium", "Medium"), ("low", "Low")],
            item["priority"],
        )
    )
    if not item["done"]:
        due = (
            datetime.fromtimestamp(item["due_at"], UTC).strftime("%Y-%m-%dT%H:%M")
            if item["due_at"]
            else ""
        )
        reminder = reminder_value(store.reminder(item["id"], member.id)) if not is_new else ""
        custom = reminder if reminder and reminder not in OFFSETS else ""
        schedule = (
            '<label>Due date &amp; time · UTC<input type="datetime-local" '
            f'name="due_at" value="{due}"></label>'
            '<div class="setting-actions"><button class="button" type="button" '
            "data-checklist-clear-due>Clear due date</button></div>"
            + select(
                "reminder",
                "My private DM reminder",
                [
                    ("", "No reminder"),
                    ("at due", "At the due time"),
                    ("15m", "15 minutes before"),
                    ("1h", "1 hour before"),
                    ("1d", "1 day before"),
                    ("1w", "1 week before"),
                    ("custom", "Custom UTC time"),
                ],
                "custom" if custom else reminder,
            )
            + field("custom_reminder", "Custom reminder · YYYY-MM-DD HH:MM UTC", custom)
        )
        main += fold("Due date & reminders", schedule, group="checklist-task-settings")
    main += fold(
        "Task order",
        select("move", "Move within this priority", moves(), ""),
        group="checklist-task-settings",
    )
    main += (
        actions(
            f'<a class="button" href="{base}?channel={board["channel"]}&view=tasks">Cancel</a>'
            + button("Save Task", "task-save", primary=True)
        )
        + "</form>"
    )
    result = fold(
        "New task" if is_new else "Manage task", main, opened=True, group="checklist-task"
    )
    if not is_new:
        base_form = form_start(base, board, task=item["id"], revision=item["revision"])
        result += (
            base_form
            + actions(
                button("Reopen" if item["done"] else "Mark complete", "task-toggle")
                + (button("Open discussion thread", "discussion") if not item["done"] else "")
            )
            + "</form>"
        )
        if not item["done"]:
            subs = (
                base_form
                + field("subtask_title", "New subtask", maximum=400)
                + actions(button("Add subtask", "subtask-add"))
                + "</form>"
            )
            for sub in store.subtasks(item["id"]):
                subs += (
                    base_form
                    + hidden("subtask", sub["id"])
                    + hidden("subtask_revision", sub["revision"])
                    + field("subtask_title", "Subtask text", sub["title"], maximum=400)
                    + toggle("done", "Complete", bool(sub["done"]))
                    + select("move", "Subtask order", moves()[:3], "")
                    + actions(button("Save subtask", "subtask-save"))
                    + toggle("confirm", "Confirm subtask deletion").replace(
                        'name="confirm"', 'name="confirm" value="delete"'
                    )
                    + hidden("action", "subtask-save")
                    + actions(
                        '<button class="button" name="delete" value="1">Delete subtask</button>'
                    )
                    + "</form>"
                )
            result += fold("Subtasks & discussion", subs, group="checklist-task")
        result += fold(
            "Delete task",
            base_form
            + "<p>Discussion and completion history are retained.</p>"
            + toggle("confirm", "Confirm task deletion").replace(
                'name="confirm"', 'name="confirm" value="delete"'
            )
            + actions(button("Delete task", "task-delete"))
            + "</form>",
            group="checklist-task",
        )
    return result


def tasks(service, member, base, board, task_id):
    if task_id is not None:
        return task_editor(
            service, member, base, board, service.store.task(task_id) if task_id else None
        )
    result = (
        '<div class="checklist-task-filters">'
        + select(
            "task_filter",
            "Task view",
            [("open", "Open tasks"), ("completed", "Completed tasks")],
            "open",
        )
        + select(
            "category_filter",
            "Category filter",
            [("all", "All categories"), ("", "Uncategorized")]
            + [(str(c["id"]), c["name"]) for c in service.store.categories(board["channel"])],
            "all",
        )
        + "</div>"
    )
    for task in service.store.tasks(board["channel"]):
        result += (
            f'<div class="checklist-task-row" data-task-done="{int(task["done"])}" '
            f'data-task-category="{task["category_id"] or ""}">'
            f'<div><strong>{escape(task["title"])}</strong><p class="settings-help">'
            f'{task["priority"].title()} priority</p></div><a class="button" '
            f'href="{base}?channel={board["channel"]}&view=tasks&task={task["id"]}">Manage</a></div>'
        )
    result += (
        "<p data-checklist-empty>No tasks in this view.</p>"
        '<div class="setting-actions"><button class="button" type="button" '
        'data-checklist-task-page="-1">Previous</button>'
        "<span data-checklist-task-page-status></span>"
        '<button class="button" type="button" data-checklist-task-page="1">Next</button></div>'
    ) + actions(
        f'<a class="button" href="{base}?channel={board["channel"]}&view=tasks&task=0">Add task</a>'
    )
    return fold("Tasks", result, opened=True, group="checklist-tasks")


def editor(
    guild,
    member,
    service,
    board,
    value,
    draft,
    design_revision,
    boards,
    palettes,
    *,
    view="setup",
    task=None,
    notice="",
):
    if view not in {"setup", "categories", "tasks"}:
        raise ValueError("Choose Setup & Design, Categories, or Tasks & Reminders.")
    if view != "setup" and not board:
        raise ValueError("Publish the checklist before managing its tasks or categories.")
    base, channel = f"{ROOT}manage/{guild.id}/checklists", value["channel"]
    choices = [("0", "Create a checklist")] + [
        (str(b["channel"]), b["name"] + " · #" + guild.get_channel(b["channel"]).name)
        for b in boards
    ]
    if channel and str(channel) not in dict(choices):
        choices.append((str(channel), value["name"] + " · draft"))
    result = (
        '<div class="checklist-editor" data-checklist-dashboard '
        f'data-base="{base}" data-channel="{channel}">'
        + select("checklist_entry", "Checklist", choices, str(channel))
    )
    result += (
        '<nav class="embed-navigation role-rail" aria-label="Checklist views">'
        + "".join(
            f'<a class="button" href="{base}?{urlencode(dict(channel=channel, view=key))}"'
            f"{' aria-current=page' if view == key else ''}>{label}</a>"
            for key, label in (
                ("setup", "Setup & Design"),
                ("categories", "Categories"),
                ("tasks", "Tasks & Reminders"),
            )
            if board or key == "setup"
        )
        + "</nav>"
    )
    result += (
        '<p class="settings-help">Live member-facing preview</p>'
        '<div class="role-preview" data-checklist-preview>Loading preview…</div>'
    )
    if view == "setup":
        result += setup(guild, board, value, draft, design_revision, palettes)
    else:
        result += (
            f"<form hidden data-checklist-setup>{hidden('entry', channel)}"
            + hidden("channel", channel)
            + hidden("name", value["name"])
            + hidden("role_id", value["role_id"])
            + hidden("height", value["profile"]["height"])
            + hidden("footer_text", value["profile"]["footer_text"])
            + hidden("footer_kind", value["profile"].get("footer_kind", "emblem"))
            + hidden("framed", "on" if value["profile"]["framed"] else "")
            + "</form>"
        )
        result += (
            categories(service, base, board)
            if view == "categories"
            else tasks(service, member, base, board, task)
        )
    result += (
        f'<p class="settings-notice" data-checklist-status role="status">{escape(notice)}</p></div>'
    )
    return result
