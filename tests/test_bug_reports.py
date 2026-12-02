import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import discord
from aiohttp.test_utils import TestClient, TestServer
from navigation_audit import assert_footer_dividers

from ky_bot.admin_functions.bugs import SCHEMA, BugReports, KnownPanel, ReportForm
from ky_bot.admin_functions.settings_repository import open_settings
from ky_bot.config import DashboardSettings
from ky_bot.dashboard import Dashboard, create_app

CONFIG = DashboardSettings("https://ky.example", "123456789012345678", "example", 8080)


class BugReportTests(unittest.IsolatedAsyncioTestCase):
    async def test_known_issues_refresh_edits_the_saved_server_message(self):
        async with open_settings(Path(":memory:")) as repository:
            cog = BugReports(
                SimpleNamespace(server_settings=SimpleNamespace(repository=repository))
            )
            for statement in SCHEMA:
                await repository.connection.execute(statement)
            channel = Mock(spec=discord.TextChannel)
            channel.id = 31
            channel.send = AsyncMock(return_value=SimpleNamespace(id=41))
            message = SimpleNamespace(edit=AsyncMock())
            channel.get_partial_message.return_value = message
            channel.permissions_for.return_value = discord.Permissions(
                view_channel=True, send_messages=True, attach_files=True
            )
            guild = SimpleNamespace(id=21, me=object(), get_channel=lambda _: channel)
            await cog.publish_panel(guild, channel.id)
            await cog.publish_panel(guild, channel.id, refresh=True)
            channel.send.assert_awaited_once()
            channel.get_partial_message.assert_called_once_with(41)
            message.edit.assert_awaited_once()

    async def test_report_triage_and_publication_keep_private_content_separate(self):
        async with open_settings(Path(":memory:")) as repository:
            bot = SimpleNamespace(server_settings=SimpleNamespace(repository=repository))
            cog = BugReports(bot)
            cog.owner = 12
            bot.get_cog = lambda name: cog if name == "BugReports" else None
            bot.get_user = lambda user_id: SimpleNamespace(name="ky-owner")
            for statement in SCHEMA:
                await repository.connection.execute(statement)

            form = ReportForm(cog)
            form.summary._value = "Private title"
            form.happened._value = "Private reproduction details"
            form.expected._value = "Expected result"
            form.steps._value = ""
            submit = SimpleNamespace(
                id=20,
                user=SimpleNamespace(id=70),
                guild_id=21,
                response=SimpleNamespace(defer=AsyncMock()),
                edit_original_response=AsyncMock(),
            )
            with patch.object(cog, "notify", new=AsyncMock()) as notify:
                await form.on_submit(submit)
                ((key, private, public),) = await cog.reports()
                notify.assert_awaited_once_with(key)
            self.assertEqual(private["reporter"], "70")
            self.assertIsNone(public)
            self.assertIn(key, submit.edit_original_response.await_args.kwargs["content"])

            route = "/dashboard/developer/" + key
            headers = {"Origin": CONFIG.origin}
            async with TestClient(TestServer(create_app(CONFIG, None, bot))) as client:
                with patch.object(Dashboard, "session_user", return_value=70):
                    self.assertEqual((await client.get(route)).status, 403)
                    response = await client.post(route, headers=headers, data={"action": "resolve"})
                    self.assertEqual(response.status, 403)
                with patch.object(Dashboard, "session_user", return_value=12):
                    access = await client.get("/dashboard/developer/access")
                    self.assertIn("@ky-owner (12) · Owner", await access.text())
                    empty = await client.get("/dashboard/developer/?status=Resolved")
                    empty_page = (await empty.text()).split("developer-queue", 1)[1]
                    self.assertIn(
                        '<p class="developer-empty">No reports match this filter.</p>',
                        empty_page.split("</article>", 1)[0],
                    )
                    response = await client.get(route)
                    self.assertIn("Private reproduction details", await response.text())
                    response = await client.post(
                        route,
                        headers=headers,
                        data={"action": "note", "note": "Private note"},
                        allow_redirects=False,
                    )
                    self.assertEqual(response.status, 303)
                    fields = {
                        "title": "Public issue",
                        "summary": "Public summary",
                        "public_status": "Investigating",
                        "workaround": "Retry",
                    }
                    response = await client.post(
                        route,
                        headers=headers,
                        data=fields | {"action": "preview"},
                    )
                    self.assertEqual(response.status, 200)
                    self.assertEqual(await cog.active(), [])
                    response = await client.post(
                        route,
                        headers=headers,
                        data=fields | {"action": "publish"},
                        allow_redirects=False,
                    )
                    self.assertEqual(response.status, 303)
                    issues = await cog.active()
                    self.assertEqual(issues[0][1]["title"], "Public issue")
                    self.assertNotIn("Private", json.dumps(issues))
                    view = KnownPanel(cog, owner=99, guild=21, admin=True)
                    uploads = await view.build(issues)
                    try:
                        payload = str(view.to_components())
                        self.assertIn("Publish to Server", payload)
                        self.assertNotIn("Private", payload)
                        self.assertLessEqual(view.total_children_count, 40)
                        assert_footer_dividers(self, view)
                    finally:
                        view.stop()
                        for upload in uploads:
                            upload.close()
                    response = await client.post(
                        route,
                        headers=headers,
                        data={"action": "resolve"},
                        allow_redirects=False,
                    )
                    self.assertEqual(response.status, 303)
                    self.assertEqual(await cog.active(), [])
                    private, _ = await cog.report(key)
                    self.assertEqual(private["notes"][0]["body"], "Private note")
