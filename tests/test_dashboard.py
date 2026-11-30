import unittest
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from aiohttp import ClientSession, web
from aiohttp.test_utils import TestClient, TestServer

from ky_bot.config import DashboardSettings
from ky_bot.dashboard import CALLBACK, ROOT, SESSION_COOKIE, STATE_COOKIE, Dashboard, create_app

CONFIG = DashboardSettings("https://ky.example", "123456789012345678", "secret", 8080)


class DashboardTests(unittest.IsolatedAsyncioTestCase):
    async def test_exchanges_code_for_discord_identity(self):
        async def token(request):
            self.assertEqual(
                dict(await request.post()),
                {
                    "client_id": CONFIG.client_id,
                    "client_secret": CONFIG.client_secret,
                    "grant_type": "authorization_code",
                    "code": "test",
                    "redirect_uri": CONFIG.origin + CALLBACK,
                },
            )
            return web.json_response({"access_token": "mock-discord-token"})

        async def user(request):
            self.assertEqual(request.headers["Authorization"], "Bearer mock-discord-token")
            return web.json_response({"id": "123"})

        discord = web.Application()
        discord.router.add_post("/oauth2/token", token)
        discord.router.add_get("/users/@me", user)
        async with TestServer(discord) as server, ClientSession(raise_for_status=True) as http:
            with patch("ky_bot.dashboard.DISCORD_API", str(server.make_url("")).rstrip("/")):
                self.assertEqual(await Dashboard(CONFIG, http).discord_user("test"), "123")

    async def test_discord_redirect_session_and_sign_out(self):
        async with TestClient(TestServer(create_app(CONFIG, None))) as client:
            response = await client.get(ROOT)
            sign_in = await response.text()
            self.assertIn("Sign in with Discord", sign_in)
            self.assertIn('value="' + CONFIG.origin + ROOT + '"', sign_in)
            self.assertNotIn("Member Commands", sign_in)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            response = await client.get(ROOT + "sign-in.js")
            self.assertEqual(response.status, 200)

            response = await client.get(ROOT + "auth/login", allow_redirects=False)
            location = urlsplit(response.headers["Location"])
            params = parse_qs(location.query)
            cookie = response.cookies[STATE_COOKIE]
            self.assertEqual(location.netloc, "discord.com")
            self.assertEqual(params["redirect_uri"], [CONFIG.origin + CALLBACK])
            self.assertEqual(params["scope"], ["identify"])
            self.assertEqual(params["state"], [cookie.value])
            self.assertTrue(cookie["secure"] and cookie["httponly"])
            self.assertEqual(cookie["samesite"], "Lax")

            with patch.object(Dashboard, "discord_user", new=AsyncMock(return_value="123")) as user:
                response = await client.get(
                    CALLBACK,
                    params={"code": "test", "state": "different"},
                    cookies={STATE_COOKIE: cookie.value},
                    allow_redirects=False,
                )
                self.assertEqual(response.headers["Location"], ROOT + "?signin=failed")
                self.assertNotIn(SESSION_COOKIE, response.cookies)
                user.assert_not_awaited()
                response = await client.get(
                    CALLBACK,
                    params={"code": "test", "state": cookie.value, "iss": "https://discord.com"},
                    cookies={STATE_COOKIE: cookie.value},
                    allow_redirects=False,
                )
                user.assert_awaited_once_with("test")
                self.assertEqual(response.headers["Location"], ROOT)
                session = response.cookies[SESSION_COOKIE]
                self.assertTrue(session["secure"] and session["httponly"])

            cookies = {SESSION_COOKIE: session.value}
            response = await client.get(ROOT, cookies=cookies)
            page = await response.text()
            self.assertIn("<code>/community settings</code>", page)
            for text in ("Member Commands", "Admin Commands", "General Settings", "Ask for Advice"):
                self.assertIn(text, page)
            for topic in ("member-commands", "admin-commands", "automation", "community-admin"):
                self.assertIn(f'href="#{topic}"', page)
                self.assertIn(f'id="{topic}"', page)
            response = await client.get(ROOT + "dashboard.css")
            self.assertEqual(response.status, 200)
            self.assertLess(page.index('class="brand-icon"'), page.index('class="brand-wordmark"'))
            for asset in (
                "ky-bot-icon",
                "ky-bot-banner",
                "ky-bot-wordmark",
                "command-guide",
                "command-center",
            ):
                response = await client.get(ROOT + f"art/{asset}.png")
                self.assertEqual(response.status, 200)
                self.assertEqual(response.content_type, "image/png")

            response = await client.post(
                ROOT + "auth/logout", cookies=cookies, headers={"Origin": "https://other.example"}
            )
            self.assertEqual(response.status, 403)
            response = await client.post(
                ROOT + "auth/logout",
                cookies=cookies,
                headers={"Origin": CONFIG.origin},
                allow_redirects=False,
            )
            self.assertEqual(response.status, 303)
            self.assertEqual(response.cookies[SESSION_COOKIE]["max-age"], "0")
            response = await client.get(ROOT, cookies=cookies)
            self.assertIn("Sign in with Discord", await response.text())
