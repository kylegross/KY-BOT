"""Authenticated developer-only bug triage and public issue review."""

from asyncio import gather
from html import escape

import discord
from aiohttp import web

from ky_bot.admin_functions.bugs import STATUSES

from . import ROOT, menu_headings, sidebar

BASE = ROOT + "developer/"


def portal_nav(current=""):
    return (
        '<div class="nav-group"><p class="nav-heading">'
        f'<img src="{ROOT}art/developer-portal.png" alt="Developer Portal"></p>'
        f'<a href="{BASE}"{" aria-current=page" if current == "reports" else ""}>Bug reports</a>'
        f'<a href="{BASE}access"{" aria-current=page" if current == "access" else ""}>'
        "Portal access</a></div>"
    )


def action(value, label, *, primary=False):
    css = "button primary" if primary else "button"
    return f'<button class="{css}" name="action" value="{value}">{label}</button>'


def select(name, label, choices, selected):
    options = "".join(
        f'<option value="{escape(str(value))}"{" selected" if value == selected else ""}>'
        f"{escape(text)}</option>"
        for value, text in choices
    )
    return f'<label>{label}<select name="{name}">{options}</select></label>'


def input_text(name, label, value="", *, maximum=180, required=False):
    return (
        f'<label>{label}<input name="{name}" maxlength="{maximum}" value="{escape(value)}"'
        f"{' required' if required else ''}></label>"
    )


def textarea(name, label, value="", maximum=800):
    return (
        f'<label>{label}<textarea name="{name}" maxlength="{maximum}" rows="4">'
        f"{escape(value)}</textarea></label>"
    )


def public_preview(key, issue):
    workaround = (
        f"<p><strong>Workaround:</strong> {escape(issue['workaround'])}</p>"
        if issue["workaround"]
        else ""
    )
    return (
        '<article class="setting developer-public-preview"><h2>Public post preview</h2>'
        f'<img src="{ROOT}art/known-issues-header.png" alt="Known Issues">'
        f"<h3>{escape(issue['title'])}</h3><p><small>{key} · {escape(issue['status'])}</small></p>"
        f"<p>{escape(issue['summary'])}</p>{workaround}"
        f'<img src="{ROOT}art/known-issues-footer.png" alt=""></article>'
    )


class DeveloperPortal:
    def __init__(self, dashboard, bot):
        self.dashboard, self.bot = dashboard, bot

    @property
    def navigation(self):
        return portal_nav()

    def register(self, router):
        router.add_get(BASE, self.page)
        router.add_get(BASE + "{key}", self.page)
        router.add_post(BASE + "{key}", self.save)

    async def available(self, user):
        cog = self.bot.get_cog("BugReports")
        try:
            return cog is not None and await cog.allowed(user)
        except discord.HTTPException:
            return False

    async def access(self, request):
        user = self.dashboard.session_user(request)
        if user is None:
            raise web.HTTPSeeOther(ROOT)
        cog = self.bot.get_cog("BugReports")
        if cog is None or not await cog.allowed(user):
            raise web.HTTPForbidden()
        return cog, user

    def layout(self, title, content, *, error="", current="reports"):
        nav = sidebar(
            server_navigation=portal_nav(current),
            home_current=False,
            invite_button=self.dashboard.install_button(),
        )
        notice = f'<p role="alert">{escape(error)}</p>' if error else ""
        artwork = (
            "publish-known-issues" if title == "Publish to Known Issues" else "developer-portal"
        )
        return web.Response(
            content_type="text/html",
            status=400 if error else 200,
            text=f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title} · KY BOT</title><link rel="stylesheet" href="{ROOT}dashboard.css">
<link rel="icon" href="{ROOT}art/ky-bot-icon.png"></head>
<body class="dashboard"><a class="skip-link" href="#configuration">Skip to developer portal</a>
{nav}<main id="configuration" tabindex="-1">
<header class="settings-heading"><h1>
<img src="{ROOT}art/{artwork}.png" alt="{title}"></h1></header>
{notice}{menu_headings(content)}</main></body></html>""",
        )

    async def developer_name(self, user_id):
        account = self.bot.get_user(user_id)
        if account is None:
            try:
                account = await self.bot.fetch_user(user_id)
            except discord.HTTPException:
                return f"Unknown user ({user_id})"
        return f"@{account.name} ({user_id})"

    async def page(self, request):
        cog, user = await self.access(request)
        key = request.match_info.get("key", "")
        if key == "access":
            ids = await cog.developers()
            labels = await gather(*(self.developer_name(value) for value in ids))
            members = "".join(
                f"<li>{escape(label)}{' · Owner' if i == 0 else ''}</li>"
                for i, label in enumerate(labels)
            )
            manage = (
                '<form method="post">'
                + input_text("developer", "Discord user ID", maximum=20, required=True)
                + '<div class="setting-actions">'
                + action("grant", "Grant access", primary=True)
                + action("revoke", "Revoke access")
                + "</div></form>"
                if user == ids[0]
                else ""
            )
            return self.layout(
                "Developer Portal",
                '<article class="setting"><h2>Portal access</h2>'
                f"<ul>{members}</ul>{manage}</article>",
                current="access",
            )
        records = await cog.reports()
        scope = request.query.get("status", "open")
        shown = [
            row
            for row in records
            if scope == "all"
            or row[1]["status"] == scope
            or (scope == "open" and row[1]["status"] not in ("Resolved", "Duplicate"))
        ]
        if key and not any(row[0] == key for row in records):
            raise web.HTTPNotFound()
        current = next((row for row in records if row[0] == key), shown[0] if shown else None)
        if current and request.query.get("edit") == "public":
            return self.publication(*current)
        queue = (
            '<article class="setting developer-queue"><h2>Bug reports</h2><form method="get">'
            + select(
                "status",
                "Filter reports",
                [("open", "Open reports"), ("all", "All reports"), *((s, s) for s in STATUSES)],
                scope,
            )
            + action("filter", "Apply filter")
            + "</form><ul>"
            + "".join(
                f'<li><a href="{BASE}{row[0]}?status={escape(scope)}"'
                f"{' aria-current=page' if current and row[0] == current[0] else ''}>"
                f"<small>{row[0]} · {escape(row[1]['status'])}</small>"
                f"<strong>{escape(row[1]['summary'])}</strong></a></li>"
                for row in shown
            )
            + "</ul>"
            + ("" if shown else '<p class="developer-empty">No reports match this filter.</p>')
            + "</article>"
        )
        detail = await self.detail(cog, *current) if current else ""
        return self.layout("Developer Portal", f'<div class="developer-grid">{queue}{detail}</div>')

    async def detail(self, cog, key, report, public):
        notes = "".join(
            f"<li><small>Discord user {escape(note['by'])}</small>"
            f"<p>{escape(note['body'])}</p></li>"
            for note in report["notes"]
        )
        sections = "".join(
            f"<h3>{label}</h3><p>{escape(report[name])}</p>"
            for label, name in (
                ("What happened", "happened"),
                ("Expected behavior", "expected"),
                ("Steps to reproduce", "steps"),
            )
            if report[name]
        )
        owner, *developers = await cog.developers()
        choices = [
            ("", "Unassigned"),
            (str(owner), "Bot owner"),
            *((str(u), str(u)) for u in developers),
        ]
        duplicate = (
            f'<p>Duplicate of <a href="{BASE}{escape(report["duplicate"])}">'
            f"{escape(report['duplicate'])}</a></p>"
            if report["duplicate"]
            else ""
        )
        return (
            '<article class="setting developer-detail">'
            f"<h2>{key} · {escape(report['summary'])}</h2>"
            f"<p>Private report · Discord user {escape(report['reporter'])}</p>"
            f"{sections}{duplicate}"
            f'<form method="post" action="{BASE}{key}"><div class="developer-fields">'
            + select(
                "status", "Status", [(s, s) for s in STATUSES if s != "Duplicate"], report["status"]
            )
            + select("assignee", "Assigned to", choices, report["assignee"])
            + '</div><div class="setting-actions">'
            + action("triage", "Save triage", primary=True)
            + action("resolve", "Mark resolved")
            + "</div><hr><h3>Internal notes</h3>"
            + (f"<ul>{notes}</ul>" if notes else "<p>No internal notes yet.</p>")
            + textarea("note", "Add a private note", maximum=2000)
            + action("note", "Add note")
            + input_text("duplicate", "Original report ID", maximum=13)
            + action("duplicate", "Link duplicate")
            + "</form><hr>"
            + (
                f'<a class="button primary" href="{BASE}{key}?edit=public">'
                f"{'Edit Known Issue' if public else 'Publish to Known Issues'}</a>"
                if report["status"] not in ("Resolved", "Duplicate")
                else ""
            )
            + "</article>"
        )

    def publication(self, key, private, issue=None, *, preview=False, error=""):
        published = issue is not None and not preview
        issue = issue or dict(title="", status="Investigating", summary="", workaround="")
        content = (
            '<article class="setting"><h2>Public issue details</h2>'
            f'<form method="post" action="{BASE}{key}"><div class="developer-fields">'
            + input_text("title", "Public title", issue["title"], maximum=100, required=True)
            + select(
                "public_status", "Public status", [(s, s) for s in STATUSES[:3]], issue["status"]
            )
            + "</div>"
            + textarea("summary", "Public summary", issue["summary"], 420)
            + textarea("workaround", "Workaround · optional", issue["workaround"], 240)
            + '<div class="setting-actions">'
            + action("preview", "Preview public post")
            + action("publish", "Publish issue", primary=True)
            + (action("unpublish", "Remove from Known Issues") if published else "")
            + f'<a class="button" href="{BASE}{key}">Back to report</a></div></form></article>'
            + (public_preview(key, issue) if preview else "")
        )
        return self.layout("Publish to Known Issues", content, error=error)

    async def save(self, request):
        cog, user = await self.access(request)
        if request.headers.get("Origin") != self.dashboard.settings.origin:
            raise web.HTTPForbidden()
        key = request.match_info["key"]
        fields = await request.post()
        operation = fields.get("action")
        if key == "access":
            if user != await cog.owner_id():
                raise web.HTTPForbidden()
            target = str(fields.get("developer", "")).strip()
            if target.isascii() and target.isdecimal() and 0 < int(target) < 2**64:
                target = str(int(target))
            else:
                raise web.HTTPBadRequest(text="Enter a valid Discord user ID.")
            if target == str(user) or operation not in ("grant", "revoke"):
                raise web.HTTPBadRequest(text="Choose a different Discord account.")
            async with cog.lock:
                if operation == "grant":
                    await cog.db.execute(
                        "INSERT INTO bug_developers VALUES (?) ON CONFLICT(user_id) DO NOTHING",
                        (target,),
                    )
                else:
                    await cog.db.execute("DELETE FROM bug_developers WHERE user_id=?", (target,))
            raise web.HTTPSeeOther(BASE + "access")
        try:
            async with cog.lock:
                if not await cog.allowed(user):
                    raise web.HTTPForbidden()
                report, public = await cog.report(key)
                if operation in ("preview", "publish"):
                    issue = {
                        name: str(fields.get(name, "")).strip()
                        for name in ("title", "summary", "workaround")
                    }
                    issue["status"] = fields.get("public_status")
                    if (
                        report["status"] in ("Resolved", "Duplicate")
                        or issue["status"] not in STATUSES[:3]
                        or not 1 <= len(issue["title"]) <= 100
                        or not 1 <= len(issue["summary"]) <= 420
                        or len(issue["workaround"]) > 240
                    ):
                        raise ValueError(
                            "Choose an active status and enter a valid public title and summary."
                        )
                    if operation == "preview":
                        return self.publication(key, report, issue, preview=True)
                    public = issue
                elif operation == "unpublish":
                    public = None
                elif operation == "note":
                    note = str(fields.get("note", "")).strip()
                    if not 1 <= len(note) <= 2000:
                        raise ValueError("Enter a note up to 2,000 characters.")
                    report["notes"].append({"by": str(user), "body": note})
                elif operation == "duplicate":
                    target = str(fields.get("duplicate", "")).strip().upper()
                    original, _ = await cog.report(target)
                    if target == key or original["status"] == "Duplicate":
                        raise ValueError("Choose a different original report.")
                    report.update(status="Duplicate", duplicate=target)
                elif operation in ("triage", "resolve"):
                    status = "Resolved" if operation == "resolve" else fields.get("status")
                    if status not in STATUSES or status == "Duplicate":
                        raise ValueError("Choose a valid status.")
                    if operation == "triage":
                        assignee = fields.get("assignee", "")
                        if assignee and assignee not in {str(i) for i in await cog.developers()}:
                            raise ValueError("Assign a developer with portal access.")
                        report["assignee"] = assignee
                    report.update(status=status, duplicate="")
                else:
                    raise ValueError("Choose a report action.")
                await cog.update(key, report, public)
        except ValueError as error:
            return self.layout(
                "Developer Portal",
                f'<a class="button" href="{BASE}{escape(key)}">Back to report</a>',
                error=str(error),
            )
        raise web.HTTPSeeOther(BASE + key)
