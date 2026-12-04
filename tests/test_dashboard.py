import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from urllib.parse import parse_qs, urlsplit

import discord
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestClient, TestServer
from multidict import MultiDict

from ky_bot.admin_functions.autoreact.store import Store as ReactionStore
from ky_bot.admin_functions.settings_repository import GuildSettings
from ky_bot.config import DashboardSettings
from ky_bot.dashboard import CALLBACK, ROOT, SESSION_COOKIE, STATE_COOKIE, Dashboard, create_app
from ky_bot.dashboard.channel_picker import channel_picker
from ky_bot.dashboard.command_center import DashboardCommandCenter
from ky_bot.dashboard.log_destinations import destination_forms

CONFIG = DashboardSettings("https://ky.example", "123456789012345678", "secret", 8080)


class DashboardTests(unittest.IsolatedAsyncioTestCase):
    async def test_submenu_introductions_use_shared_brand_art_below_header(self):
        from ky_bot.dashboard import STATIC, submenu_introduction
        from ky_bot.design.menu_introductions import INTRODUCTIONS

        for key, description in INTRODUCTIONS.items():
            markup = submenu_introduction(key)
            name = "intro-" + key.replace(":", "-").replace("_", "-") + ".png"
            self.assertIn(name, markup)
            self.assertTrue((STATIC / "art" / name).is_file())
            self.assertIn(description, markup)
        center = DashboardCommandCenter(Mock(), Mock())
        center.selector = Mock(return_value="")
        center.server_sidebar = Mock(return_value="")
        response = center.layout(SimpleNamespace(id=1), 7, "welcome", "<h2>Settings</h2>")
        self.assertLess(
            response.text.index("</h1>"), response.text.index('class="submenu-introduction"')
        )
        self.assertLess(
            response.text.index("</header>"), response.text.index('class="submenu-introduction"')
        )
        self.assertEqual(submenu_introduction("not-a-menu"), "")

    async def test_flash_destination_is_not_promoted_to_an_unconfigured_source(self):
        category = SimpleNamespace(id=10, name="After Dark", type=discord.ChannelType.category)
        source = SimpleNamespace(id=11, name="Exposed", category_id=10, is_nsfw=lambda: True)
        destination = SimpleNamespace(
            id=12, name="Exposed-Logs", category_id=10, is_nsfw=lambda: True
        )
        new_source = SimpleNamespace(id=13, name="New-Flash", category_id=10, is_nsfw=lambda: True)
        server_log = SimpleNamespace(
            id=14, name="Server-Events", category_id=10, is_nsfw=lambda: True
        )
        channels = {
            channel.id: channel for channel in (source, destination, new_source, server_log)
        }
        logs = SimpleNamespace(
            flash_config=lambda guild, channel: (
                {"destination": 12, "enabled": True} if channel == source.id else None
            ),
            log_destinations=lambda guild: {"flash": {12}, "automation": set()},
        )
        guild = SimpleNamespace(
            id=1,
            text_channels=list(channels.values()),
            categories=[category],
            get_channel=channels.get,
        )
        bot = SimpleNamespace(
            get_cog=lambda name: (
                SimpleNamespace(service=SimpleNamespace(logs=logs))
                if name == "AutoDelete"
                else None
            )
        )
        html = await destination_forms(
            bot, guild, "flash", "11", saved=GuildSettings(1, log_channel_id=14)
        )
        self.assertIn('data-source-card="11"', html)
        self.assertNotIn('data-source-card="12"', html)
        self.assertNotIn('data-source-card="13"', html)
        self.assertIn('<option value="12" selected>#Exposed-Logs</option>', html)
        source_picker = html.split('<select name="target"', 1)[1].split("</select>", 1)[0]
        self.assertIn("#New-Flash", source_picker)
        self.assertNotIn("#Exposed-Logs", source_picker)
        self.assertNotIn("#Server-Events", source_picker)
        exclusions = channel_picker(
            guild,
            "Exclusions",
            [10, 11],
            channels=[category, source, destination],
            name="excluded",
            multiple=True,
            include_categories=True,
        )
        self.assertIn('<option value="10" selected>After Dark</option>', exclusions)
        self.assertIn('<optgroup label="After Dark" data-category="10">', exclusions)
        self.assertIn('<option value="10" selected>Entire category</option>', exclusions)
        self.assertIn('<option value="11" selected>#Exposed</option>', exclusions)

    def test_autoreact_edits_the_live_rule_store_and_rejects_stale_actions(self):
        store = ReactionStore(":memory:")
        self.addCleanup(store.db.close)
        controller = DashboardCommandCenter(
            None,
            SimpleNamespace(
                get_cog=lambda name: SimpleNamespace(store=store) if name == "AutoReact" else None
            ),
        )
        channel = Mock(spec=discord.TextChannel)
        channel.id = 7
        channel.name = "reactions"
        channel.permissions_for.return_value = discord.Permissions(
            view_channel=True, read_message_history=True, add_reactions=True
        )
        another = Mock(spec=discord.TextChannel)
        another.id, another.name = 8, "more-reactions"
        another.permissions_for = channel.permissions_for
        channels = {7: channel, 8: another}
        guild = SimpleNamespace(
            id=11, text_channels=list(channels.values()), get_channel=channels.get
        )
        channel.guild = guild
        another.guild = guild
        guild.me = object()
        create = MultiDict(channel="7", revision="", emojis="👍", content="image", threads="1")
        create.add("channel", "8")
        create.add("revision", "")
        self.assertEqual(controller.save_reaction_rule(guild, create, "save"), [7, 8])
        rule = store.get(11, 7)
        self.assertEqual(rule["settings"]["emojis"], ["👍"])
        self.assertEqual(rule["settings"]["content"], ["image"])
        self.assertTrue(rule["settings"]["threads"])
        self.assertEqual(store.get(11, 8)["settings"], rule["settings"])
        editor = controller.reaction_forms(guild, ["7", "8"])
        for control in (
            "Configure Reactions",
            "Browse and reorder emojis",
            "Review changes",
            "Show only rules for open channels",
            "Clear destinations",
            "Pause rules",
            "Remove rules",
        ):
            self.assertIn(control, editor)
        guild.text_channels = [channel]
        listing = controller.reaction_forms(guild, [])
        self.assertIn('class="reaction-disabled" disabled', listing)
        self.assertIn("data-reaction-channels", listing)
        self.assertLess(listing.index("Saved Rules"), listing.index("Channel categories"))
        self.assertIn('href="?channel=7">#reactions</a> · Enabled', listing)
        self.assertIn("👍 · Photos · Include Thread Replies", listing)
        self.assertIn("Channel 8 · Enabled", listing)
        guild.text_channels = list(channels.values())
        current = MultiDict(channel="7", revision=rule["revision"])
        controller.save_reaction_rule(guild, current, "off")
        self.assertFalse(store.get(11, 7)["enabled"])
        with self.assertRaisesRegex(ValueError, "rule changed"):
            controller.save_reaction_rule(guild, current, "on")
        current["revision"] = store.get(11, 7)["revision"]
        controller.save_reaction_rule(guild, current, "on")
        current["revision"] = store.get(11, 7)["revision"]
        with self.assertRaisesRegex(ValueError, "Confirm"):
            controller.save_reaction_rule(guild, current, "remove")
        current["confirm"] = "1"
        controller.save_reaction_rule(guild, current, "remove")
        self.assertIsNone(store.get(11, 7))

    async def test_admin_controls_require_a_selected_server_and_live_permissions(self):
        member = SimpleNamespace(
            id=123, bot=False, guild_permissions=discord.Permissions(administrator=True)
        )
        guild = SimpleNamespace(
            id=456,
            name="Test <Server>",
            unavailable=False,
            owner_id=999,
            icon=Mock(),
            text_channels=[],
            get_member=Mock(return_value=member),
            fetch_member=AsyncMock(return_value=member),
        )
        guild.icon.with_size.return_value.with_format.return_value.url = (
            "https://cdn.discordapp.com/icons/456/example.webp?size=64"
        )
        stored = GuildSettings(guild.id)
        repository = SimpleNamespace(
            get=AsyncMock(return_value=stored),
            get_log_exclusions=AsyncMock(return_value=()),
            set_log_exclusions=AsyncMock(),
            set_welcome_channel=AsyncMock(),
            clear_log_channel=AsyncMock(),
            clear_member_log_channel=AsyncMock(),
        )
        service = SimpleNamespace(
            repository=repository,
            set_welcome_channel=AsyncMock(),
            set_log_channel=AsyncMock(),
            set_member_log_channel=AsyncMock(),
            set_welcome_message=AsyncMock(),
        )
        member_only = SimpleNamespace(
            id=789,
            name="Member-only server",
            unavailable=False,
            owner_id=999,
            get_member=Mock(
                return_value=SimpleNamespace(
                    bot=False, guild_permissions=discord.Permissions(manage_guild=True)
                )
            ),
        )
        unavailable = SimpleNamespace(id=999, name="Unavailable server", unavailable=True)
        iconless = SimpleNamespace(
            id=321,
            name="Other Server",
            unavailable=False,
            owner_id=123,
            icon=None,
            get_member=Mock(return_value=None),
        )
        bot = SimpleNamespace(
            guilds=[guild, member_only, unavailable, iconless],
            is_ready=lambda: True,
            get_guild=lambda guild_id: guild if guild_id == guild.id else None,
            server_settings=service,
            get_cog=lambda name: (
                SimpleNamespace(
                    store=SimpleNamespace(
                        channels=AsyncMock(
                            return_value=[
                                (456, 654, {"log_channel": 777}),
                            ]
                        )
                    )
                )
                if name == "Advice"
                else None
            ),
        )
        guild.channels = [SimpleNamespace(id=654, name="advice", type=discord.ChannelType.text)]
        guild.text_channels = [SimpleNamespace(id=777, name="advice-logs")]
        guild.get_channel = lambda cid: next(
            (channel for channel in [*guild.channels, *guild.text_channels] if channel.id == cid),
            None,
        )
        async with TestClient(TestServer(create_app(CONFIG, None, bot))) as client:
            login = await client.get(ROOT + "auth/login", allow_redirects=False)
            state = login.cookies[STATE_COOKIE].value
            with patch.object(Dashboard, "discord_user", new=AsyncMock(return_value="123")):
                response = await client.get(
                    CALLBACK,
                    params={"code": "test", "state": state},
                    cookies={STATE_COOKIE: state},
                    allow_redirects=False,
                )
            cookies = {SESSION_COOKIE: response.cookies[SESSION_COOKIE].value}
            help_response = await client.get(ROOT + "help?guide=admin", cookies=cookies)
            help_page = await help_response.text()
            self.assertEqual(help_response.status, 200)
            self.assertIn('alt="Admin Guide"', help_page)
            self.assertIn("page=help&amp;guide=admin", help_page)
            self.assertLess(
                help_page.index('alt="Help Center"'), help_page.index('alt="Command Guide"')
            )
            selected = await client.get(
                ROOT + "manage/?server=456&page=help&guide=admin",
                cookies=cookies,
                allow_redirects=False,
            )
            server_help = ROOT + "manage/456/help"
            self.assertEqual(selected.headers.get("Location"), server_help + "?guide=admin")
            response = await client.get(server_help, cookies=cookies)
            member_help = await response.text()
            self.assertEqual(response.status, 200)
            self.assertIn('alt="Member Guide"', member_help)
            self.assertIn('href="/dashboard/help?guide=member"', member_help)
            response = await client.get(ROOT, cookies=cookies)
            guide = await response.text()
            self.assertIn("+ Add KY BOT to Server", guide)
            self.assertLess(
                guide.index("Add KY BOT to Server"), guide.index('<nav aria-label="Dashboard">')
            )
            self.assertIn("Select a server", guide)
            self.assertIn('href="/dashboard/#main-menu" aria-current="page"', guide)
            masthead = guide.split('<header class="intro">', 1)[1].split("</header>", 1)[0]
            self.assertIn('class="server-select"', masthead)
            self.assertIn("?server=456&amp;page=guide", masthead)
            self.assertIn("Test &lt;Server&gt;", guide)
            self.assertIn('src="https://cdn.discordapp.com/icons/456/example.webp?size=64"', guide)
            self.assertIn('aria-hidden="true">OS</span><span>Other Server</span>', guide)
            self.assertIn(
                "https://cdn.discordapp.com/icons/", response.headers["Content-Security-Policy"]
            )
            self.assertNotIn(member_only.name, guide)
            self.assertNotIn(unavailable.name, guide)
            self.assertNotIn("Publish to Discord", guide)

            response = await client.get(
                ROOT + "manage/?server=456", cookies=cookies, allow_redirects=False
            )
            self.assertEqual(response.headers["Location"], ROOT + "manage/456/overview")
            overview_path = ROOT + "manage/456/overview"
            overview = await (await client.get(overview_path, cookies=cookies)).text()
            self.assertIn("+ Add to another server", overview)
            self.assertIn('href="/dashboard/manage/456/guide#main-menu">', overview)
            self.assertIn('href="/dashboard/manage/456/overview" aria-current=page', overview)
            self.assertNotIn("View in Server", overview)
            repository.get.return_value = replace(
                stored, command_center_channel_id=888, command_center_message_id=999
            )
            overview = await (await client.get(overview_path, cookies=cookies)).text()
            self.assertIn(
                '<a class="button dark-silver" '
                'href="https://discord.com/channels/456/888/999">View in Server</a>',
                overview,
            )
            self.assertLess(overview.index("Publish to Discord"), overview.index("View in Server"))
            logs_path = ROOT + "manage/456/logs"
            response = await client.get(logs_path, cookies=cookies, allow_redirects=False)
            self.assertEqual(response.headers["Location"], ROOT + "manage/456/log-server")
            logs_path = ROOT + "manage/456/log-advice"
            logs = await (await client.get(logs_path, cookies=cookies)).text()
            self.assertIn("Advice Author Logs", logs)
            self.assertIn("Save destinations", logs)
            self.assertIn('value="777" selected', logs)
            self.assertIn("<summary>Members &amp; Invites</summary>", logs)
            self.assertIn("<summary>Logs</summary>", logs)
            self.assertNotIn("All Logs", logs)
            response = await client.post(
                logs_path,
                cookies=cookies,
                headers={"Origin": CONFIG.origin},
                data={"action": "exclusions", "excluded": "654"},
                allow_redirects=False,
            )
            self.assertEqual(response.headers["Location"], logs_path + "?saved=1")
            repository.set_log_exclusions.assert_awaited_once_with(456, [654], "advice")
            response = await client.post(
                ROOT + "manage/456/log-members",
                cookies=cookies,
                headers={"Origin": CONFIG.origin},
                data={"action": "members", "channel": "777"},
                allow_redirects=False,
            )
            self.assertEqual(response.headers["Location"], ROOT + "manage/456/log-members?saved=1")
            service.set_member_log_channel.assert_awaited_once_with(guild, 777)
            path = ROOT + "manage/456/welcome"
            response = await client.get(path, cookies=cookies)
            selected = await response.text()
            self.assertIn('summary><img class="server-icon"', selected)
            self.assertIn('class="server-picker server-picker-selected"', selected)
            self.assertLess(
                selected.index('class="server-picker server-picker-selected"'),
                selected.index("settings-welcome.png"),
            )
            self.assertIn('settings-welcome.png" alt="Welcome Experience"', selected)
            self.assertIn("data-color-wheel", selected)
            self.assertIn("data-styling-editor", selected)
            self.assertIn("#C9DDF0", selected)
            self.assertNotIn('name="accent"', selected)
            self.assertIn("Save message", selected)
            guide_path = ROOT + "manage/456/guide"
            response = await client.get(
                ROOT + "manage/?server=456&page=guide", cookies=cookies, allow_redirects=False
            )
            self.assertEqual(response.headers["Location"], guide_path)
            guide_sidebar, selected_sidebar = (
                "</details>".join(
                    page.split('<nav aria-label="Dashboard">', 1)[1].split("</details>", 2)[:2]
                )
                for page in (guide, selected)
            )
            self.assertEqual(
                selected_sidebar.replace(guide_path + "#", ROOT + "#").replace(
                    server_help + "?", ROOT + "help?"
                ),
                guide_sidebar.replace(' aria-current="page"', ""),
            )
            self.assertIn('<details class="nav-group">', guide_sidebar)
            self.assertNotIn('<details class="nav-group" open>', guide_sidebar)
            response = await client.get(guide_path, cookies=cookies)
            selected_guide = await response.text()
            self.assertIn("+ Add to another server", selected_guide)
            self.assertIn('class="server-picker server-picker-selected"', selected_guide)
            self.assertIn(f'href="{guide_path}#member-commands"', selected_guide)
            self.assertIn('id="member-commands"', selected_guide)
            self.assertEqual(
                (await client.get(ROOT + "manage/555/welcome", cookies=cookies)).status, 404
            )
            fields = {"action": "message", "message": "Hello {member}!"}
            response = await client.post(path, cookies=cookies, data=fields)
            self.assertEqual(response.status, 403)
            member.guild_permissions = discord.Permissions.none()
            guide = await (await client.get(ROOT, cookies=cookies)).text()
            self.assertNotIn("Test &lt;Server&gt;", guide)
            response = await client.get(ROOT + "manage/?server=456", cookies=cookies)
            self.assertEqual(response.status, 403)
            response = await client.post(
                path, cookies=cookies, data=fields, headers={"Origin": CONFIG.origin}
            )
            self.assertEqual(response.status, 403)
            service.set_welcome_message.assert_not_awaited()
            member.guild_permissions = discord.Permissions(administrator=True)
            response = await client.post(
                path,
                cookies=cookies,
                data=fields,
                headers={"Origin": CONFIG.origin},
                allow_redirects=False,
            )
            self.assertEqual(response.headers["Location"], path + "?saved=1")
            service.set_welcome_message.assert_awaited_once_with(456, "Hello {member}!")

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
            self.assertIn("Log in to manage your server", sign_in)
            masthead = sign_in.split('<header class="intro">', 1)[1].split("</header>", 1)[0]
            self.assertIn('href="/dashboard/auth/login"', masthead)
            self.assertNotIn('class="server-select"', sign_in)
            self.assertNotIn('class="sign-out"', sign_in)
            self.assertIn(
                f'href="https://discord.com/oauth2/authorize?client_id={CONFIG.client_id}" '
                'target="_blank" rel="noopener noreferrer"',
                sign_in,
            )
            self.assertIn('src="/dashboard/art/main-menu.png"', sign_in)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            response = await client.get(ROOT + "art/dashboard-title.png")
            self.assertEqual(response.content_type, "image/png")
            self.assertEqual(response.status, 200)
            self.assertIn("Member Commands", sign_in)
            self.assertIn("Admin Commands", sign_in)
            self.assertIn('alt="Help Center"', sign_in)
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
            self.assertIn("<code>/community</code>", page)
            self.assertEqual(page.count('<details class="guide-card"'), 10)
            self.assertNotIn('<details class="guide-card" open', page)
            self.assertIn("<summary>Getting Started</summary>", page)
            self.assertIn('<details class="guide-card" id="automation">', page)
            response = await client.get(ROOT + "command-guide.js")
            self.assertEqual(response.status, 200)
            for text in ("Member Commands", "Admin Commands", "General Settings", "Ask for Advice"):
                self.assertIn(text, page)
            for topic in ("member-commands", "admin-commands"):
                self.assertIn(f'href="{ROOT}#{topic}"', page)
            for topic in ("member-commands", "admin-commands", "automation", "community-admin"):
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
            self.assertEqual(response.headers["Location"], ROOT)
            self.assertEqual(response.cookies[SESSION_COOKIE]["max-age"], "0")
            response = await client.get(ROOT, cookies=cookies)
            self.assertEqual(response.headers["Referrer-Policy"], "same-origin")
            self.assertIn("Log in to manage your server", await response.text())

    async def test_public_home_and_help_keep_server_management_private(self):
        bot = SimpleNamespace(guilds=[], get_cog=lambda name: None)
        async with TestClient(TestServer(create_app(CONFIG, None, bot))) as client:
            root = await client.get("/", allow_redirects=False)
            self.assertEqual(root.status, 303)
            self.assertEqual(root.headers["Location"], ROOT)
            for path in (ROOT, ROOT + "help?guide=member", ROOT + "help?guide=admin"):
                response = await client.get(path, allow_redirects=False)
                self.assertEqual(response.status, 200)
                page = await response.text()
                self.assertIn("Log in to manage your server", page)
                self.assertNotIn('class="sign-out"', page)
                self.assertNotIn('class="server-select"', page)
                self.assertNotIn("Publish to Discord", page)
                self.assertNotIn('href="/dashboard/developer', page)
            for path in ("overview", "welcome", "custom-embeds", "tickets"):
                response = await client.get(ROOT + "manage/456/" + path, allow_redirects=False)
                self.assertEqual(response.status, 303)
                self.assertEqual(response.headers["Location"], ROOT)
            response = await client.get(ROOT + "?signin=failed")
            page = await response.text()
            self.assertIn('role="alert"', page)
            self.assertIn("Member Commands", page)
            self.assertIn("Please log in again", page)
            response = await client.get(ROOT, cookies={SESSION_COOKIE: "invalid-session"})
            self.assertIn("Log in to manage your server", await response.text())
