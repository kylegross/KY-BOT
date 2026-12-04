"""Serve the KY BOT command guide and Discord sign-in on Railway."""

import logging
import re
import secrets
import time
from contextlib import asynccontextmanager
from html import escape, unescape
from pathlib import Path
from urllib.parse import urlencode

from aiohttp import ClientError, ClientSession, ClientTimeout, web

from ky_bot.config import DashboardSettings

log = logging.getLogger(__name__)
STATIC = Path(__file__).with_name("static")
ROOT = "/dashboard/"
CALLBACK = ROOT + "auth/callback"
SESSION_COOKIE = "__Host-ky_dashboard"
STATE_COOKIE = "__Host-ky_dashboard_state"
COOKIE_OPTIONS = dict(path="/", secure=True, httponly=True, samesite="Lax")
SESSION_TTL = 3600
DISCORD_API = "https://discord.com/api/v10"


def sidebar(
    guide_url=ROOT,
    server_navigation="",
    *,
    invite_button="",
    home_current=True,
    help_url=ROOT + "help",
    help_current="",
    signed_in=True,
):
    help_nav = "".join(
        f'<a href="{help_url}?guide={key}"'
        f"{' aria-current=page' if key == help_current else ''}>{label}</a>"
        for key, label in (("member", "Member Guide"), ("admin", "Admin Guide"))
    )
    return (
        (STATIC / "sidebar.html")
        .read_text(encoding="utf-8")
        .replace("{{guide_url}}", guide_url)
        .replace("{{home_current}}", ' aria-current="page"' if home_current else "")
        .replace("{{help_open}}", " open" if help_current else "")
        .replace("<!-- help navigation -->", help_nav)
        .replace("<!-- add bot -->", invite_button)
        .replace("<!-- server navigation -->", server_navigation)
        .replace(
            "<!-- authentication action -->",
            (
                f'<form class="sign-out" method="post" action="{ROOT}auth/logout">'
                '<button class="button" type="submit">Sign out</button></form>'
                if signed_in
                else ""
            ),
        )
    )


def heading_art(label):
    return "heading-" + re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") + ".png"


def submenu_introduction(key):
    """Reuse the Command Center's centered, italic brand lettering below submenu headers."""
    from ky_bot.design.menu_introductions import INTRODUCTIONS

    if key not in INTRODUCTIONS:
        return ""
    name = "intro-" + key.replace(":", "-").replace("_", "-") + ".png"
    return (
        '<p class="submenu-introduction">'
        '<picture><source media="(max-width: 46rem)" '
        f'srcset="{ROOT}art/{name.removesuffix(".png")}-mobile.png">'
        f'<img src="{ROOT}art/{name}" alt="{escape(INTRODUCTIONS[key])}"></picture></p>'
    )


def menu_headings(html):
    def style(match):
        tag, label = match.groups()
        art = heading_art(unescape(label))
        if (STATIC / "art" / art).is_file():
            label = f'<img src="{ROOT}art/{art}" alt="{escape(unescape(label))}">'
        else:
            label = f"<span>{label}</span>"
        return f'<{tag} class="section-title menu-heading">{label}</{tag}>'

    return re.sub(r"<(h[23])>([^<>]+)</\1>", style, html)


def login_button():
    return (
        '<div class="server-picker server-picker-selected guest-login">'
        f'<a class="button" href="{ROOT}auth/login">Log in to manage your server</a></div>'
    )


def command_guide(sidebar_html, server_picker="", *, notice=""):
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    return web.Response(
        text=menu_headings(
            html.replace("<!-- dashboard sidebar -->", sidebar_html)
            .replace("<!-- server selection -->", server_picker)
            .replace("<!-- dashboard notice -->", notice)
        ),
        content_type="text/html",
    )


@web.middleware
async def response_headers(request, handler):
    try:
        response = await handler(request)
    except web.HTTPException as error:
        response = error
    response.headers["Cache-Control"] = "no-store"
    # A no-referrer policy can turn a same-origin form POST's Origin into "null".
    response.headers["Referrer-Policy"] = "same-origin"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'self'; script-src 'self'; "
        "img-src 'self' data: https://cdn.discordapp.com/icons/ "
        "https://cdn.discordapp.com/emojis/; "
        "connect-src 'self'; "
        "frame-ancestors 'none'; "
        "base-uri 'none'; form-action 'self'"
    )
    # Ticket body images are administrator-selected HTTPS URLs, rendered only by the browser.
    if request.path.startswith(ROOT + "manage/") and request.path.endswith("/tickets"):
        response.headers["Content-Security-Policy"] = response.headers[
            "Content-Security-Policy"
        ].replace("https://cdn.discordapp.com/icons/ https://cdn.discordapp.com/emojis/", "https:")
    if isinstance(response, web.HTTPException):
        raise response
    return response


class Dashboard:
    def __init__(self, settings: DashboardSettings, http: ClientSession):
        self.settings = settings
        self.http = http
        self.redirect_uri = settings.origin + CALLBACK
        self.sessions: dict[str, tuple[str, float]] = {}
        self.command_center = None
        self.developer_portal = None

    def install_button(self, *, another=False):
        label = "+ Add to another server" if another else "+ Add KY BOT to Server"
        query = urlencode({"client_id": self.settings.client_id})
        return (
            f'<a class="button install-button" href="https://discord.com/oauth2/authorize?{query}" '
            f'target="_blank" rel="noopener noreferrer">{label}</a>'
        )

    def session_user(self, request):
        key = request.cookies.get(SESSION_COOKIE, "")
        session = self.sessions.get(key)
        if session and session[1] > time.monotonic():
            return int(session[0])
        self.sessions.pop(key, None)
        return None

    async def index(self, request):
        user_id = self.session_user(request)
        if user_id is not None:
            picker = (
                self.command_center.selector(user_id, guide=True)
                if self.command_center and self.command_center.has_admin_servers(user_id)
                else ""
            )
            developer = (
                self.developer_portal.navigation
                if self.developer_portal and await self.developer_portal.available(user_id)
                else ""
            )
            return command_guide(
                sidebar(
                    server_navigation=developer,
                    invite_button=self.install_button() if picker or developer else "",
                ),
                picker,
            )
        notice = (
            '<p class="settings-notice" role="alert">'
            "Discord sign-in could not be completed. Please log in again.</p>"
            if request.query.get("signin") == "failed"
            else ""
        )
        return command_guide(
            sidebar(invite_button=self.install_button(), signed_in=False),
            login_button(),
            notice=notice,
        )

    async def login(self, request):
        state = secrets.token_urlsafe(32)
        params = urlencode(
            {
                "client_id": self.settings.client_id,
                "redirect_uri": self.redirect_uri,
                "response_type": "code",
                "scope": "identify",
                "state": state,
            }
        )
        response = web.HTTPSeeOther(f"https://discord.com/oauth2/authorize?{params}")
        response.set_cookie(STATE_COOKIE, state, max_age=600, **COOKIE_OPTIONS)
        raise response

    async def discord_user(self, code: str) -> str:
        async with self.http.post(
            DISCORD_API + "/oauth2/token",
            data={
                "client_id": self.settings.client_id,
                "client_secret": self.settings.client_secret,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
            },
            allow_redirects=False,
        ) as response:
            tokens = await response.json()
        async with self.http.get(
            DISCORD_API + "/users/@me",
            headers={"Authorization": "Bearer " + tokens["access_token"]},
            allow_redirects=False,
        ) as response:
            user = await response.json()
        user_id = user["id"]
        if not isinstance(user_id, str) or not user_id.isascii() or not user_id.isdecimal():
            raise ValueError("Discord returned an invalid user ID.")
        return user_id

    async def callback(self, request):
        state = request.query.get("state", "")
        expected = request.cookies.get(STATE_COOKIE, "")
        code = request.query.get("code", "")
        user_id = None
        if (
            expected
            and secrets.compare_digest(state.encode(), expected.encode())
            and code
            and not request.query.get("error")
            and request.query.get("iss", "https://discord.com") == "https://discord.com"
        ):
            try:
                user_id = await self.discord_user(code)
            except (ClientError, TimeoutError, ValueError, KeyError, TypeError):
                log.warning("KY BOT dashboard Discord sign-in failed.")

        response = web.HTTPSeeOther(ROOT if user_id else ROOT + "?signin=failed")
        response.set_cookie(STATE_COOKIE, "", max_age=0, **COOKIE_OPTIONS)
        if user_id:
            self.sessions.pop(request.cookies.get(SESSION_COOKIE, ""), None)
            now = time.monotonic()
            self.sessions = {key: entry for key, entry in self.sessions.items() if entry[1] > now}
            if len(self.sessions) >= 2048:
                self.sessions.pop(next(iter(self.sessions)))
            key = secrets.token_urlsafe(32)
            self.sessions[key] = (user_id, now + SESSION_TTL)
            response.set_cookie(SESSION_COOKIE, key, max_age=SESSION_TTL, **COOKIE_OPTIONS)
        raise response

    async def logout(self, request):
        if request.headers.get("Origin") != self.settings.origin:
            raise web.HTTPForbidden()
        self.sessions.pop(request.cookies.get(SESSION_COOKIE, ""), None)
        response = web.HTTPSeeOther(ROOT)
        response.set_cookie(SESSION_COOKIE, "", max_age=0, **COOKIE_OPTIONS)
        raise response


def create_app(settings: DashboardSettings, http: ClientSession, bot=None) -> web.Application:
    dashboard = Dashboard(settings, http)
    app = web.Application(middlewares=[response_headers], client_max_size=9 * 1024 * 1024)

    async def dashboard_redirect(request):
        raise web.HTTPSeeOther(ROOT)

    async def stylesheet(request):
        return web.FileResponse(STATIC / "dashboard.css")

    async def browser_script(request):
        return web.FileResponse(STATIC / "sign-in.js")

    async def guide_script(request):
        return web.FileResponse(STATIC / "command-guide.js")

    app.router.add_get("/", dashboard_redirect)
    app.router.add_get("/dashboard", dashboard_redirect)
    app.router.add_get(ROOT, dashboard.index)

    async def dashboard_help(request):
        from .help_center import guide_key, help_center

        user = dashboard.session_user(request)
        key = guide_key(request)
        picker = (
            login_button()
            if user is None
            else dashboard.command_center.selector(user, help_guide=key)
            if dashboard.command_center and dashboard.command_center.has_admin_servers(user)
            else ""
        )
        developer = (
            dashboard.developer_portal.navigation
            if user is not None
            and dashboard.developer_portal
            and await dashboard.developer_portal.available(user)
            else ""
        )
        navigation = sidebar(
            server_navigation=developer,
            invite_button=dashboard.install_button() if picker or developer else "",
            home_current=False,
            help_current=key,
            signed_in=user is not None,
        )
        return help_center(key, navigation, picker)

    app.router.add_get(ROOT + "help", dashboard_help)
    app.router.add_get(ROOT + "dashboard.css", stylesheet)
    app.router.add_get(ROOT + "sign-in.js", browser_script)
    app.router.add_get(ROOT + "command-guide.js", guide_script)
    app.router.add_static(ROOT + "art/", STATIC / "art")
    app.router.add_get(ROOT + "auth/login", dashboard.login)
    app.router.add_get(CALLBACK, dashboard.callback)
    app.router.add_post(ROOT + "auth/logout", dashboard.logout)
    if bot is not None:
        from .command_center import DashboardCommandCenter
        from .developer import DeveloperPortal

        dashboard.command_center = DashboardCommandCenter(dashboard, bot)
        dashboard.command_center.register(app.router)
        dashboard.developer_portal = DeveloperPortal(dashboard, bot)
        dashboard.developer_portal.register(app.router)
    return app


@asynccontextmanager
async def serve_dashboard(settings: DashboardSettings, bot):
    async with ClientSession(timeout=ClientTimeout(total=10), raise_for_status=True) as http:
        runner = web.AppRunner(create_app(settings, http, bot), access_log=None)
        await runner.setup()
        try:
            await web.TCPSite(runner, "0.0.0.0", settings.port).start()
            log.info("KY BOT dashboard listening on port %s", settings.port)
            yield
        finally:
            await runner.cleanup()
