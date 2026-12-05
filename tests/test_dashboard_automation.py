"""Real automation rule stores behind authenticated dashboard requests."""

import copy
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import aiosqlite
import discord
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from multidict import MultiDict

from ky_bot.admin_functions.autodelete.autodelete_service import AutoDeleteService
from ky_bot.admin_functions.autodelete.autodelete_store import RuleStore as DeleteStore
from ky_bot.admin_functions.autothread.store import RuleStore as ThreadStore
from ky_bot.dashboard import ROOT, STATIC
from ky_bot.dashboard.automation import DashboardAutomation, digest
from ky_bot.dashboard.command_center import DashboardCommandCenter

ORIGIN = "https://dashboard.example"
BASE = "/dashboard/manage/1/"


class AutomationDashboardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.connection = await aiosqlite.connect(":memory:", isolation_level=None)
        self.delete_store, self.thread_store = DeleteStore(":memory:"), ThreadStore(":memory:")
        self.actor = SimpleNamespace(
            id=50, display_name="Admin", guild_permissions=discord.Permissions.all()
        )
        self.channels = []
        for ident in (20, 21, 22):
            channel = Mock(spec=discord.TextChannel)
            channel.id, channel.name, channel.category_id = ident, f"channel-{ident}", None
            channel.permissions_for.return_value = discord.Permissions.all()
            self.channels.append(channel)
        self.guild = SimpleNamespace(
            id=1,
            name="Example",
            me=SimpleNamespace(id=99),
            text_channels=self.channels,
            categories=[],
            get_channel=lambda ident: next((c for c in self.channels if c.id == ident), None),
            get_member=lambda ident: self.actor if ident == 50 else None,
        )
        for channel in self.channels:
            channel.guild = self.guild
        self.bot = SimpleNamespace(
            get_guild=lambda _: self.guild,
            server_settings=SimpleNamespace(repository=SimpleNamespace(connection=self.connection)),
        )
        self.delete = SimpleNamespace(
            store=self.delete_store, service=AutoDeleteService(self.bot, self.delete_store)
        )
        self.delete.service.cleanup = AsyncMock(return_value=(10, 2, 0))
        self.thread = SimpleNamespace(store=self.thread_store, service=SimpleNamespace())
        self.bot.get_cog = lambda name: {"AutoDelete": self.delete, "AutoThread": self.thread}.get(
            name
        )
        dashboard = SimpleNamespace(
            settings=SimpleNamespace(origin=ORIGIN), install_button=Mock(return_value="")
        )
        self.center = DashboardCommandCenter(dashboard, self.bot)
        self.center.selector = Mock(return_value="")
        self.center.administrator = AsyncMock(return_value=(self.guild, self.actor))
        self.controller = DashboardAutomation(self.center)
        app = web.Application()
        self.controller.register(app.router)

        async def lettering(request):
            from ky_bot.dashboard.styling import lettering

            return web.Response(body=lettering(request.query["text"]), content_type="image/png")

        app.router.add_get(ROOT + "lettering", lettering)
        app.router.add_static(ROOT, STATIC)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.delete_store.db.close()
        self.thread_store.db.close()
        await self.connection.close()

    def fields(self, feature, **changes):
        store = self.delete_store if feature == "autodelete" else self.thread_store
        result = MultiDict(
            dict(
                entry="0",
                source=digest(store.list(1)),
                draft_revision="",
                channels="20",
                action="apply",
            )
        )
        if feature == "autodelete":
            result.update(
                dict(
                    messages="messages_user",
                    threads="",
                    media="",
                    bot_image="",
                    bot_video="",
                    seconds="300",
                    minutes="5",
                )
            )
        else:
            result.update(
                dict(
                    content="image",
                    archive="1440",
                    starter_message="Hello {display_name}",
                    embed_color="",
                    ignore_webhooks="on",
                )
            )
        result.update(changes)
        return result

    async def post(self, feature, fields, *, preview=False, origin=ORIGIN):
        return await self.client.post(
            BASE + feature + ("/preview" if preview else ""),
            data=fields,
            headers={"Origin": origin, "X-Automation-Request": "json"},
            allow_redirects=False,
        )

    async def test_both_views_and_all_native_sections_are_available(self):
        for feature in ("autodelete", "autothread"):
            response = await self.client.get(BASE + feature)
            self.assertEqual(response.status, 200, await response.text())
            body = await response.text()
            self.assertIn("Save Draft", body)
            self.assertIn("automation.js", body)
            self.assertIn(
                "Thread Starter Message" if feature == "autothread" else "Clean Up Now", body
            )
            self.assertEqual(
                (self.delete_store if feature == "autodelete" else self.thread_store).list(1), []
            )
        self.assertEqual(self.delete.service.cleanup.await_count, 0)

    async def test_partial_previews_and_drafts_do_not_activate_rules(self):
        for feature in ("autodelete", "autothread"):
            fields = self.fields(feature, action="draft")
            fields.popall("channels")
            if feature == "autothread":
                fields.popall("content")
            else:
                fields["messages"] = ""
            response = await self.post(feature, fields, preview=True)
            self.assertEqual(response.status, 200, await response.text())
            response = await self.post(feature, fields)
            self.assertEqual(response.status, 303, await response.text())
            draft = await self.controller.drafts.get(1, 50, feature, 0)
            self.assertEqual(draft["data"]["content"], [])
        self.assertEqual(self.delete_store.list(1), [])
        self.assertEqual(self.thread_store.list(1), [])

    async def test_draft_keeps_selected_message_filter_and_supports_discard(self):
        response = await self.post("autodelete", self.fields("autodelete", action="draft"))
        self.assertEqual(response.status, 303)
        draft = await self.controller.drafts.get(1, 50, "autodelete", 0)
        self.assertEqual(draft["data"]["content"], ["messages_user"])
        response = await self.post(
            "autodelete", dict(entry="0", action="discard", draft_revision=draft["revision"])
        )
        self.assertEqual(response.status, 303)
        self.assertIsNone(await self.controller.drafts.get(1, 50, "autodelete", 0))

    async def test_apply_edit_and_pause_state_preservation_for_both_features(self):
        for feature, store in (
            ("autodelete", self.delete_store),
            ("autothread", self.thread_store),
        ):
            response = await self.post(feature, self.fields(feature))
            self.assertEqual(response.status, 303, await response.text())
            original = store.list(1)[0]
            store.toggle(1, [20], False)
            original = store.list(1)[0]
            fields = self.fields(feature, entry=str(original["id"]), source=digest(original))
            if feature == "autodelete":
                fields["seconds"] = "600"
            else:
                fields["starter_message"] = "Edited starter"
            response = await self.post(feature, fields)
            self.assertEqual(response.status, 303, await response.text())
            self.assertFalse(store.list(1)[0]["enabled"])

    async def test_autothread_media_only_attachment_and_color_validation(self):
        fields = self.fields("autothread", media_only="on", embed_color=str(0x9B59B6))
        response = await self.post("autothread", fields)
        self.assertEqual(response.status, 303, await response.text())
        rule = self.thread_store.list(1)[0]
        self.assertTrue(rule["require_attachment"])
        self.assertEqual(rule["embed_color"], 0x9B59B6)
        for changes in (
            dict(content="gif", media_only="on"),
            dict(embed_color="123"),
            dict(archive="42"),
        ):
            response = await self.post("autothread", self.fields("autothread", **changes))
            self.assertEqual(response.status, 400)
        self.assertEqual(len(self.thread_store.list(1)), 1)

    async def test_specific_content_custom_time_and_conflicting_bot_media(self):
        fields = self.fields("autodelete", threads="specific", seconds="custom", minutes="42")
        fields.add("threads_specific", "threads_image")
        fields.add("threads_specific", "threads_video")
        response = await self.post("autodelete", fields)
        self.assertEqual(response.status, 303, await response.text())
        rule = self.delete_store.list(1)[0]
        self.assertEqual(rule["seconds"], 2520)
        self.assertIn("threads_video", rule["content"])
        response = await self.post(
            "autodelete", self.fields("autodelete", messages="", bot_image="keep")
        )
        self.assertEqual(response.status, 400)

    async def test_origin_foreign_channels_and_permission_checks(self):
        response = await self.post(
            "autodelete", self.fields("autodelete"), origin="https://other.example"
        )
        self.assertEqual(response.status, 403)
        for feature in ("autodelete", "autothread"):
            response = await self.post(feature, self.fields(feature, channels="999"))
            self.assertEqual(response.status, 400)
        self.channels[0].permissions_for.return_value = discord.Permissions.none()
        response = await self.post("autothread", self.fields("autothread"))
        self.assertEqual(response.status, 400)
        self.assertFalse(self.thread_store.list(1))

    async def test_stale_rule_rejects_edit_remove_and_toggle(self):
        await self.post("autodelete", self.fields("autodelete"))
        original = self.delete_store.list(1)[0]
        stale = digest(original)
        self.delete_store.toggle(1, [20], False)
        response = await self.post(
            "autodelete", self.fields("autodelete", entry=str(original["id"]), source=stale)
        )
        self.assertEqual(response.status, 400)
        for action in ("remove", "toggle"):
            fields = dict(
                action=action,
                entry=str(original["id"]),
                source=stale,
                channels="20",
                confirm="remove",
                enabled="on",
            )
            response = await self.post("autodelete", fields)
            self.assertEqual(response.status, 400)
        self.assertEqual(len(self.delete_store.list(1)), 1)

    async def test_cleanup_requires_owner_bound_one_use_review_and_ignores_modified_fields(self):
        fields = self.fields("autodelete", action="review-cleanup", window="within", scan="100")
        response = await self.post("autodelete", fields)
        self.assertEqual(response.status, 200, await response.text())
        token = re.search(
            r'name="review_token" value="([a-f0-9]+)"', (await response.json())["review_html"]
        )[1]
        self.delete.service.cleanup.assert_not_awaited()
        self.actor.id = 51
        response = await self.post(
            "autodelete", dict(action="confirm-cleanup", review_token=token, confirm="cleanup")
        )
        self.assertEqual(response.status, 400)
        self.actor.id = 50
        response = await self.post(
            "autodelete",
            dict(
                action="confirm-cleanup",
                review_token=token,
                confirm="cleanup",
                channels="21",
                seconds="999999",
            ),
        )
        self.assertEqual(response.status, 303, await response.text())
        self.assertEqual(self.delete.service.cleanup.call_args.args[0].id, 20)
        self.assertEqual(self.delete.service.cleanup.call_args.args[2], 300)
        response = await self.post(
            "autodelete", dict(action="confirm-cleanup", review_token=token, confirm="cleanup")
        )
        self.assertEqual(response.status, 400)
        self.delete.service.cleanup.assert_awaited_once()

    async def test_cleanup_rechecks_permissions_and_rejects_unbounded_old_scan(self):
        response = await self.post(
            "autodelete",
            self.fields("autodelete", action="review-cleanup", window="older", scan="0"),
        )
        self.assertEqual(response.status, 400)
        response = await self.post(
            "autodelete",
            self.fields("autodelete", action="review-cleanup", window="within", scan="100"),
        )
        token = re.search(
            r'name="review_token" value="([a-f0-9]+)"', (await response.json())["review_html"]
        )[1]
        self.channels[0].permissions_for.return_value = discord.Permissions.none()
        response = await self.post(
            "autodelete", dict(action="confirm-cleanup", review_token=token, confirm="cleanup")
        )
        self.assertEqual(response.status, 400)
        self.delete.service.cleanup.assert_not_awaited()

    async def test_activity_log_sources_destination_types_and_disable(self):
        await self.post("autodelete", self.fields("autodelete"))
        logs = self.delete.service.logs
        fields = MultiDict(
            dict(
                action="logs-save",
                channels="20",
                source=digest([(20, None)]),
                log_enabled="on",
                destination="22",
                log_title="Activity",
            )
        )
        fields.add("log_types", "messages")
        fields.add("log_types", "media")
        response = await self.post("autodelete", fields)
        self.assertEqual(response.status, 303, await response.text())
        config = logs.config(1, 20)
        self.assertEqual(config["destination"], 22)
        response = await self.post(
            "autodelete", dict(action="logs-disable", channels="20", source=digest([(20, config)]))
        )
        self.assertEqual(response.status, 303)
        self.assertFalse(logs.config(1, 20)["enabled"])
        fields["source"] = digest([(20, logs.config(1, 20))])
        fields["destination"] = "20"
        response = await self.post("autodelete", fields)
        self.assertEqual(response.status, 400)

    async def test_saved_rules_and_logs_views_are_read_only_and_rule_removal_confirmed(self):
        await self.post("autothread", self.fields("autothread"))
        original = copy.deepcopy(self.thread_store.list(1)[0])
        for path in ("autothread?view=rules", "autodelete?view=logs", "autodelete?view=cleanup"):
            response = await self.client.get(BASE + path)
            self.assertEqual(response.status, 200, await response.text())
        self.assertEqual(self.thread_store.list(1)[0], original)
        fields = dict(
            action="remove", entry=str(original["id"]), source=digest(original), channels="20"
        )
        response = await self.post("autothread", fields)
        self.assertEqual(response.status, 400)
        response = await self.post("autothread", fields | dict(confirm="remove"))
        self.assertEqual(response.status, 303)
        self.assertFalse(self.thread_store.list(1))
