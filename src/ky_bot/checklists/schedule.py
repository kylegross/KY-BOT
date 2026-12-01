"""Optional due dates and private checklist reminders."""

import time
from datetime import UTC, datetime

import discord

from ky_bot.checklists.notices import notice
from ky_bot.checklists.permissions import admin

OFFSETS = {"at due": 0, "15m": 900, "1h": 3600, "1d": 86400, "1w": 604800}
DATE_FORMAT = "%Y-%m-%d %H:%M"


def check_access(service, interaction, channel_id):
    board = service.store.board(channel_id)
    guild = interaction.guild
    channel = guild.get_channel(channel_id) if guild else None
    if (
        not board
        or not guild
        or guild.id != board["guild"]
        or not channel
        or not admin(interaction.user, board)
        or not channel.permissions_for(interaction.user).view_channel
    ):
        raise ValueError("You need access to this checklist to schedule a task.")


def utc_time(value):
    try:
        return int(datetime.strptime(value, DATE_FORMAT).replace(tzinfo=UTC).timestamp())
    except (ValueError, OverflowError):
        raise ValueError(
            "Use UTC in YYYY-MM-DD HH:MM format, or leave it blank to clear."
        ) from None


def reminder_value(reminder):
    if not reminder:
        return ""
    if reminder["at_time"] is not None:
        return datetime.fromtimestamp(reminder["at_time"], UTC).strftime(DATE_FORMAT)
    return next(label for label, offset in OFFSETS.items() if offset == reminder["before_due"])


def save_personal_reminder(store, task, member_id, value):
    offset = OFFSETS.get(value)
    if offset is not None and not task.get("due_at"):
        raise ValueError("Set a due date before choosing a reminder offset.")
    at_time = utc_time(value) if value and offset is None else None
    delivery = task["due_at"] - offset if offset is not None else at_time
    if delivery is not None and delivery <= time.time():
        raise ValueError("Choose a reminder time in the future.")
    store.set_reminder(task["id"], member_id, at_time, offset)


class ScheduleEdit(discord.ui.Modal):
    def __init__(self, service, task, member_id, *, personal):
        super().__init__(title="Personal DM reminder" if personal else "Checklist due date")
        self.service, self.task, self.member_id, self.personal = service, task, member_id, personal
        due = task.get("due_at")
        default = datetime.fromtimestamp(due, UTC).strftime(DATE_FORMAT) if due else ""
        if personal:
            default = reminder_value(service.store.reminder(task["id"], member_id))
        self.when = discord.ui.TextInput(
            label="Reminder time or offset" if personal else "Due date and time (UTC)",
            placeholder="UTC date/time, at due, 15m, 1h, 1d, or 1w"
            if personal
            else "YYYY-MM-DD HH:MM · blank clears",
            default=default,
            required=False,
            max_length=22,
        )
        self.add_item(self.when)

    async def on_submit(self, interaction):
        try:
            async with self.service.lock:
                check_access(self.service, interaction, self.task["channel"])
                task = self.service.store.task(self.task["id"])
                if task["done"] or interaction.user.id != self.member_id:
                    raise ValueError("Choose one of your available open task controls.")
                value = self.when.value.strip().lower()
                if self.personal:
                    save_personal_reminder(self.service.store, task, self.member_id, value)
                else:
                    self.service.store.set_due(
                        task["id"], self.task["revision"], utc_time(value) if value else None
                    )
                self.service.wakeup.set()
        except ValueError as error:
            await notice(interaction, str(error))
        else:
            label = "Your DM reminder" if self.personal else "The task due date"
            await notice(interaction, f"{label} {'saved' if value else 'cleared'}.")


async def open_schedule(service, interaction, task):
    try:
        check_access(service, interaction, task["channel"])
        task = service.store.task(task["id"])
        if task["done"]:
            raise ValueError("Scheduling is available for open tasks.")
    except ValueError as error:
        return await notice(interaction, str(error))
    view = discord.ui.View(timeout=300)
    for personal, label in ((False, "Set due date"), (True, "My DM reminder")):
        button = discord.ui.Button(label=label)

        async def edit(event, personal=personal):
            if event.user.id != interaction.user.id:
                return await notice(event, "Open your own scheduling controls.")
            try:
                check_access(service, event, task["channel"])
                fresh = service.store.task(task["id"])
            except ValueError as error:
                return await notice(event, str(error))
            await event.response.send_modal(
                ScheduleEdit(service, fresh, event.user.id, personal=personal)
            )

        button.callback = edit
        view.add_item(button)
    from ky_bot.checklists.board import safe

    due = f"<t:{task['due_at']}:F>" if task.get("due_at") else "No due date"
    mine = reminder_value(service.store.reminder(task["id"], interaction.user.id))
    if task.get("due_at"):
        labels = {
            "off": "No reminder",
            "at due": "At the due time",
            "15m": "15 minutes before",
            "1h": "1 hour before",
            "1d": "1 day before",
            "1w": "1 week before",
        }
        picker = discord.ui.Select(
            placeholder="Choose a reminder before the due date",
            options=[
                discord.SelectOption(label=label, value=key, default=key == (mine or "off"))
                for key, label in labels.items()
            ],
        )

        async def choose_preset(event):
            try:
                async with service.lock:
                    check_access(service, event, task["channel"])
                    fresh = service.store.task(task["id"])
                    if event.user.id != interaction.user.id or fresh["done"]:
                        raise ValueError("Choose one of your available open task controls.")
                    value = picker.values[0]
                    save_personal_reminder(
                        service.store, fresh, event.user.id, "" if value == "off" else value
                    )
                    service.wakeup.set()
            except ValueError as error:
                await notice(event, str(error))
            else:
                await notice(event, "Your DM reminder was updated.")

        picker.callback = choose_preset
        view.add_item(picker)
    await interaction.response.send_message(
        f"**{safe(task['title'])[:500]}**\nDue: {due}\nYour reminder: {mine or 'Off'}",
        view=view,
        ephemeral=True,
    )


class SchedulePicker(discord.ui.View):
    def __init__(self, service, channel, owner, *, page=0):
        super().__init__(timeout=300)
        self.owner = owner
        tasks = [task for task in service.store.tasks(channel) if not task["done"]]
        page = min(page, max(0, (len(tasks) - 1) // 25))
        if not tasks:
            return
        picker = discord.ui.Select(
            placeholder="Choose a task to schedule",
            options=[
                discord.SelectOption(
                    label=task["title"][:95] or "Untitled task", value=str(task["id"])
                )
                for task in tasks[page * 25 : (page + 1) * 25]
            ],
        )

        async def choose(interaction):
            try:
                task = service.store.task(int(picker.values[0]))
                if task["channel"] != channel:
                    raise ValueError("Choose a task from this checklist.")
            except ValueError as error:
                return await notice(interaction, str(error))
            await open_schedule(service, interaction, task)

        picker.callback = choose
        self.add_item(picker)
        for label, target, available in (
            ("Previous tasks", page - 1, page > 0),
            ("Next tasks", page + 1, (page + 1) * 25 < len(tasks)),
        ):
            if available:
                button = discord.ui.Button(label=label)

                async def navigate(interaction, target=target):
                    await interaction.response.edit_message(
                        view=SchedulePicker(service, channel, owner, page=target)
                    )

                button.callback = navigate
                self.add_item(button)

    async def interaction_check(self, interaction):
        return interaction.user.id == self.owner
