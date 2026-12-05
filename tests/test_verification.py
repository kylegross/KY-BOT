"""Verification lifecycle, isolation, permissions and real Discord component layouts."""

import asyncio
import copy
import time
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import discord

from ky_bot.tickets.command import Tickets
from ky_bot.tickets.store import Store as TicketsStore
from ky_bot.verification.command import Verification
from ky_bot.verification.editor import Designs
from ky_bot.verification.model import (
    PANELS,
    defaults,
    design,
    live_routes,
    panel_defaults,
    validate,
)
from ky_bot.verification.panels import Intake, button, navigation_controls, render_panel
from ky_bot.verification.permissions import allowed_channels, apply_gate, audit_member, validate_log
from ky_bot.verification.store import Store
from ky_bot.verification.views import PAGES, Admin, category_artwork


def configuration():
    return defaults() | dict(
        enabled=True,
        entry_role=10,
        verified_role=11,
        staff_roles=[7],
        channel=20,
        panel_channel=20,
        panel=100,
        generation="a" * 32,
    )


class VerificationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = await Store.open(":memory:")
        self.tickets_store = await TicketsStore.open(":memory:")
        self.config = configuration()
        self.revision = await self.store.save(1, None, self.config)
        self.guild = SimpleNamespace(id=1, name="Example server")
        self.channel = SimpleNamespace(id=30, guild=self.guild, edit=AsyncMock(), send=AsyncMock())
        self.tickets = SimpleNamespace(
            config_lock=asyncio.Lock(),
            store=self.tickets_store,
            get_channel=AsyncMock(return_value=self.channel),
        )
        self.bot = SimpleNamespace(
            get_cog=lambda name: self.tickets if name == "Tickets" else None,
            get_guild=lambda guild: self.guild,
            fetch_user=AsyncMock(),
        )
        self.cog = Verification(self.bot)
        self.cog.store = self.store
        self.ticket, _ = await self.tickets_store.reserve_verification(
            1, 5, self.config, username="Member"
        )
        self.ticket = await self.tickets_store.update(
            self.ticket, state="waiting_user", channel=30, intro_sent=True
        )

    async def asyncTearDown(self):
        await self.store.close()
        await self.tickets_store.close()

    async def meta(self, **changes):
        meta = copy.deepcopy(self.ticket["verification"]) | changes
        self.ticket = await self.tickets_store.update(self.ticket, verification=meta)
        return self.ticket

    async def test_independent_single_ticket_reservation(self):
        tickets = await asyncio.gather(
            *[self.tickets_store.reserve_verification(1, 5, self.config) for _ in range(5)]
        )
        self.assertEqual({row[0]["id"] for row in tickets}, {self.ticket["id"]})
        other, created = await self.tickets_store.reserve_verification(2, 5, self.config)
        self.assertTrue(created)
        self.assertNotEqual(other["id"], self.ticket["id"])
        await self.tickets_store.update(self.ticket, thread_archived_at=time.time(), state="closed")
        again, created = await self.tickets_store.reserve_verification(1, 5, self.config)
        self.assertTrue(created)
        self.assertNotEqual(again["id"], self.ticket["id"])

    async def test_configuration_cas_and_isolation(self):
        await self.store.save(1, self.revision, self.config | dict(reminder_hours=6))
        with self.assertRaisesRegex(ValueError, "changed"):
            await self.store.save(1, self.revision, self.config)
        _, other = await self.store.config(2)
        self.assertFalse(other["enabled"])
        _, ordinary = await self.tickets_store.config(1)
        self.assertEqual(ordinary["defaults"]["support_roles"], [])

    async def test_welcome_switches_persist_independently_and_labels_remain_visible(self):
        config = self.config | {"require_staff": False, "require_rules": False}
        revision = await self.store.save(1, self.revision, config)
        parent = SimpleNamespace(interaction_check=AsyncMock(return_value=True))
        view = Admin(self.cog, parent, revision, config, "roles", None, [], None)
        labels = [
            item.content
            for item in view.walk_children()
            if isinstance(item, discord.ui.TextDisplay)
        ]
        self.assertTrue(any(text.startswith("-# Entry role") for text in labels))
        self.assertTrue(any(text.startswith("-# Member role") for text in labels))
        control = next(
            item
            for item in view.walk_children()
            if isinstance(item, discord.ui.Select)
            and item.placeholder.startswith("Verification Step")
        )
        control._values = ["on"]
        with (
            patch("ky_bot.verification.views.open_menu", new=AsyncMock()),
            patch.object(self.cog, "refresh_entry_panels", new=AsyncMock()) as refresh,
        ):
            await control.callback(SimpleNamespace(guild_id=1, guild=self.guild))
        refresh.assert_awaited_once_with(self.guild)
        revision, saved = await self.store.config(1)
        self.assertTrue(saved["require_staff"])
        self.assertFalse(saved["require_rules"])
        view.stop()
        review = Admin(self.cog, parent, revision, saved, "review", None, [], None)
        module = next(
            item
            for item in review.walk_children()
            if isinstance(item, discord.ui.Select) and item.placeholder == "Welcome Onboarding"
        )
        module._values = ["off"]
        with patch("ky_bot.verification.views.open_menu", new=AsyncMock()):
            await module.callback(SimpleNamespace(guild_id=1))
        _, saved = await self.store.config(1)
        self.assertFalse(saved["enabled"])
        self.assertTrue(saved["require_staff"])
        self.assertFalse(saved["require_rules"])
        review.stop()

    async def test_private_and_permanent_rules_have_independent_designs(self):
        config = copy.deepcopy(self.config)
        config["require_staff"] = False
        config["panels"]["entry_rules"] = panel_defaults("entry_rules")
        config["panels"]["entry_rules"]["appearance"]["header_title"] = "PRIVATE RULES"
        config["panels"]["rules"] = panel_defaults("rules")
        config["panels"]["rules"]["appearance"]["header_title"] = "PUBLIC RULES"
        self.assertEqual(
            design(config, "entry_rules", published=False)["appearance"]["header_title"],
            "PRIVATE RULES",
        )
        self.assertEqual(
            design(config, "rules", published=False)["appearance"]["header_title"], "PUBLIC RULES"
        )
        card = design(config, "welcome", published=False)
        self.assertEqual(card["button_label"], "Read the rules")
        self.assertNotIn("approval", card["appearance"]["body"])
        self.assertIn("private rules panel", card["appearance"]["body"])
        private = Admin(
            self.cog, SimpleNamespace(), self.revision, config, "private_rules", None, [], None
        )
        self.assertEqual(private.selected, "entry_rules")
        self.assertIn("AGREEMENT BUTTON", str(private.to_components()))
        self.assertNotIn("PUBLISH PERMANENT RULES", str(private.to_components()))
        private.stop()

    async def test_rules_setup_starts_with_controls_then_content_design_and_delivery(self):
        view = Admin(
            self.cog, SimpleNamespace(), self.revision, self.config, "rules", None, [], None
        )
        payload = str(view.to_components())
        order = [
            payload.index(title)
            for title in (
                "RULES CHECK",
                "PERMANENT RULES POST",
                "RULES LIST",
                "PRIVATE ONBOARDING RULES",
            )
        ]
        self.assertEqual(order, sorted(order))
        view.stop()

    async def test_turning_off_reference_reposting_keeps_published_rules_as_an_allowed_destination(
        self,
    ):
        config = self.config | dict(
            public_rules=False, rules_channel=50, rules_message=200, rules_message_channel=50
        )
        self.assertIn(50, allowed_channels(config))

    async def test_rules_editor_uses_shared_numbered_list_and_keeps_it_on_artwork_edits(self):
        config = self.config | {"rules_list": ["Be kind", "Respect privacy"]}
        revision = await self.store.save(1, self.revision, config)
        adapter = Designs(self.cog)
        row = await adapter.get(1, "rules")
        self.assertEqual(row["draft"]["body"], "1. Be kind\n2. Respect privacy")
        self.assertEqual(row["rules_style"], "numbered")
        await adapter.save(1, "rules", revision, header_title="SERVER RULES")
        _, saved = await self.store.config(1)
        self.assertEqual(saved["rules_list"], ["Be kind", "Respect privacy"])
        self.assertEqual((await adapter.get(1, "rules"))["draft"]["body"], row["draft"]["body"])

    async def test_structured_rules_editor_fits_and_has_no_second_message_editor(self):
        from ky_bot.custom_embeds.views import Editor, Session
        from ky_bot.verification.editor import EditorAdapter

        adapter = EditorAdapter(self.cog, None, 5, "rules")
        session = Session(adapter, 5, 1, "rules", return_to=AsyncMock())
        session.appearance_only = True
        session.row = await adapter.store.get(1, "rules")
        session.palettes = {}
        for page in ("main", "content"):
            session.page = page
            view = Editor(session)
            payload = str(view.to_components())
            self.assertIn("Edit rules list", payload)
            self.assertIn("Numbered: 1. 2. 3.", payload)
            self.assertNotIn("Edit message", payload)
            view.stop()

    async def test_publish_permanent_rules_does_not_enable_or_reconfigure_onboarding(self):
        live = self.config | {"enabled": False}
        revision = await self.store.save(1, self.revision, live)
        draft = copy.deepcopy(live) | {
            "rules_channel": 50,
            "rules_list": ["Be kind", "Respect privacy"],
            "require_staff": False,
            "entry_role": 99,
        }
        with (
            patch("ky_bot.confessions.command.destination", return_value=SimpleNamespace(id=50)),
            patch(
                "ky_bot.verification.command.deliver",
                new=AsyncMock(return_value=SimpleNamespace(id=200)),
            ) as deliver,
        ):
            await self.cog.publish_rules(self.guild, SimpleNamespace(id=8), revision, draft)
        _, saved = await self.store.config(1)
        self.assertFalse(saved["enabled"])
        self.assertTrue(saved["require_staff"])
        self.assertEqual(saved["entry_role"], 10)
        self.assertEqual(saved["rules_list"], ["Be kind", "Respect privacy"])
        self.assertEqual(saved["rules_message"], 200)
        self.assertEqual(deliver.call_args.kwargs["controls"], [])

    async def test_republishing_permanent_rules_removes_return_button_when_onboarding_enabled(self):
        config = self.config | dict(
            rules_channel=50,
            rules_list=["Be kind"],
            rules_message=200,
            rules_message_channel=50,
        )
        revision = await self.store.save(1, self.revision, config)
        with (
            patch("ky_bot.confessions.command.destination", return_value=SimpleNamespace(id=50)),
            patch(
                "ky_bot.verification.command.deliver",
                new=AsyncMock(return_value=SimpleNamespace(id=200)),
            ) as deliver,
        ):
            await self.cog.publish_rules(self.guild, SimpleNamespace(id=8), revision)
        self.assertEqual(deliver.call_args.kwargs["controls"], [])
        self.assertEqual(deliver.call_args.kwargs["message"], 200)
        self.assertFalse(self.ticket["settings"]["user_close"])

    async def test_full_newcomer_journey_rules_intake_approval_and_archive(self):
        entry, verified = SimpleNamespace(id=10), SimpleNamespace(id=11)
        member = SimpleNamespace(
            id=6,
            name="NewMember",
            bot=False,
            guild=self.guild,
            roles=[],
            pending=False,
            joined_at=datetime.now(UTC),
            guild_permissions=SimpleNamespace(administrator=False),
        )
        staff = SimpleNamespace(
            id=8,
            roles=[SimpleNamespace(id=7)],
            guild_permissions=SimpleNamespace(administrator=False),
        )

        async def add(role, **kwargs):
            if role not in member.roles:
                member.roles.append(role)

        async def remove(role, **kwargs):
            member.roles.remove(role)

        member.add_roles, member.remove_roles = (
            AsyncMock(side_effect=add),
            AsyncMock(side_effect=remove),
        )
        self.cog.roles.checked_roles = AsyncMock(
            side_effect=lambda guild, actor, ids, **kwargs: [
                {10: entry, 11: verified}[ident] for ident in ids
            ]
        )
        self.guild.fetch_member = AsyncMock(
            side_effect=lambda ident: staff if ident == 8 else member
        )
        self.guild.me = SimpleNamespace(id=999)
        self.guild.active_threads = AsyncMock(return_value=[])
        self.channel.mention = "<#30>"
        self.channel.archived, self.channel.locked = False, False
        self.channel.send.return_value = SimpleNamespace(id=700)
        parent = SimpleNamespace(
            id=20, guild=self.guild, create_thread=AsyncMock(return_value=self.channel)
        )
        landing = SimpleNamespace(id=24, guild=self.guild)
        self.guild.get_channel = lambda ident: {20: parent, 24: landing, 30: self.channel}.get(
            ident
        )
        self.guild.channels = []  # Effective-access conflicts have separate permission tests.
        lock = asyncio.Lock()
        self.tickets.lock = lambda guild: lock
        self.config.update(
            initial_channel=24,
            role_channel=22,
            questions=["What brings you here?", "Have you read the rules?"],
        )
        self.config["journey_routes"] = {
            key: self.config[key]
            for key in ("initial_channel", "role_channel", "channel", "panel", "panel_channel")
        }
        self.revision = await self.store.save(1, self.revision, self.config)
        shown = []

        async def display(channel, key, config, guild, ticket=None, **kwargs):
            shown.append(key)
            view, files = await asyncio.to_thread(
                render_panel, key, config, guild, ticket, controls=kwargs.get("controls", [])
            )
            try:
                self.assertLessEqual(view.total_children_count, 40)
            finally:
                view.stop()
                for file in files:
                    file.close()
            return SimpleNamespace(id=900 + len(shown))

        i = SimpleNamespace(
            guild=self.guild,
            guild_id=1,
            user=member,
            channel_id=20,
            message=SimpleNamespace(id=100),
        )
        with (
            patch("ky_bot.verification.command.deliver", side_effect=display),
            patch(
                "ky_bot.verification.command.validate_parent",
                side_effect=lambda channel, *args: channel,
            ),
            patch("ky_bot.verification.command.sync_access", new=AsyncMock()),
            patch("ky_bot.verification.command.send_private", new=AsyncMock()),
        ):
            await self.cog.on_member_join(member)
            self.assertEqual(member.roles, [entry])
            self.assertIn("journey", shown)
            await self.cog.start(i, self.config["generation"])
            parent.create_thread.assert_awaited_once()
            ticket = next(t for t in await self.tickets_store.listed(1) if t["owner"] == 6)
            self.assertEqual(ticket["verification"]["stage"], "rules")
            # Re-clicking the welcome button must reuse the same private ticket.
            await self.cog.start(i, self.config["generation"])
            parent.create_thread.assert_awaited_once()
            i.channel_id = 30
            with self.assertRaisesRegex(ValueError, "acknowledge"):
                await self.cog.member_action(i, ticket["id"], "review", answers=["Friends", "Yes"])
            await self.cog.member_action(i, ticket["id"], "ack")
            with self.assertRaisesRegex(ValueError, "intake questions"):
                await self.cog.member_action(i, ticket["id"], "review")
            await self.cog.member_action(i, ticket["id"], "review", answers=["Friends", "Yes"])
            ticket = await self.tickets_store.get(ticket["id"])
            self.assertEqual(ticket["verification"]["stage"], "review")
            self.assertEqual(
                ticket["answers"],
                [["What brings you here?", "Friends"], ["Have you read the rules?", "Yes"]],
            )
            self.assertNotIn("approved", shown)
            i.user = staff
            await self.cog.decide(i, ticket["id"], "approved", "Welcome!")
            self.assertEqual(member.roles, [verified])
            ticket = await self.tickets_store.get(ticket["id"])
            self.assertEqual(ticket["verification"]["stage"], "completed")
            self.assertIn("approved", shown)
            self.assertTrue(navigation_controls("approved", self.config, self.guild))
            self.cog.archive = AsyncMock()
            with patch(
                "ky_bot.verification.command.time.time",
                return_value=ticket["verification"]["archive_at"],
            ):
                await self.cog.maintain_ticket(ticket)
            self.cog.archive.assert_awaited_once()

    async def test_join_role_retry_is_durable_and_keeps_original_join_time(self):
        member = SimpleNamespace(
            id=5, guild=self.guild, joined_at=datetime.fromtimestamp(1000, UTC)
        )
        await self.store.enqueue_join(member)
        rows = await self.store.joins()
        self.assertEqual(tuple(rows[0]), (1, 5, 1000))
        await self.store.finish_join(1, 5, error="Missing permission")
        self.assertEqual(await self.store.joins(), [])
        with patch("ky_bot.verification.store.time.time", return_value=time.time() + 61):
            self.assertEqual(len(await self.store.joins()), 1)
        await self.store.finish_join(1, 5)
        self.assertEqual(await self.store.joins(), [])

    async def test_journey_editor_uses_shared_customization_without_changing_live_panel(self):
        editor = Designs(self.cog)
        row = await editor.get(1, "journey")
        self.assertEqual(row["draft"]["sections"][0]["heading"], "GET STARTED")
        await editor.save(
            1,
            "journey",
            row["revision"],
            header_title="START HERE",
            sections=[
                {"heading": "MY STEPS", "body": "A custom journey", "line_layout": "centered"}
            ],
            color="E989BA",
            footer_image_text="Custom footer",
        )
        _, config = await self.store.config(1)
        draft = design(config, "journey", published=False)
        self.assertEqual(draft["appearance"]["header_title"], "START HERE")
        self.assertEqual(draft["appearance"]["sections"][0]["body"], "A custom journey")
        self.assertEqual(draft["appearance"]["footer_image_text"], "Custom footer")
        self.assertEqual(design(config, "journey")["appearance"]["header_title"], "WELCOME")

    async def test_navigation_uses_published_destinations_and_custom_button_labels(self):
        config = self.config | dict(
            initial_channel=21,
            role_channel=22,
            journey_routes={"initial_channel": 31, "role_channel": 32},
        )
        config["published_panels"]["journey"] = panel_defaults("journey") | dict(
            button_label="Start here", button_emoji="✨"
        )
        config["published_panels"]["approved"] = panel_defaults("approved") | dict(
            roles_button_label="Pick your roles", roles_button_emoji="🌿"
        )
        entry = navigation_controls("journey", config, self.guild)[0]
        self.assertEqual(entry.url, "https://discord.com/channels/1/20/100")
        self.assertEqual(entry.label, "Start here")
        role = navigation_controls("approved", config, self.guild)[0]
        self.assertTrue(role.url.endswith("/32"))
        self.assertEqual(role.label, "Pick your roles")
        self.assertEqual(navigation_controls("welcome", config, self.guild), [])
        self.assertEqual(navigation_controls("onboarding", config, self.guild), [])
        self.assertIsNone(role.emoji)
        self.assertTrue(navigation_controls("approved", config, self.guild)[0].url.endswith("/32"))
        self.assertTrue(
            navigation_controls("approved", config, self.guild, preview=True)[0].url.endswith("/22")
        )
        self.assertEqual(live_routes(config)["initial_channel"], 31)
        self.assertEqual(allowed_channels(config), {20, 21})
        self.assertNotIn(22, allowed_channels(config))

    async def test_join_reposts_journey_once_after_role_assignment_and_removes_previous(self):
        config = self.config | dict(
            initial_channel=21,
            role_channel=22,
            journey_routes={"initial_channel": 21, "role_channel": 22},
        )
        await self.store.save(1, self.revision, config)
        member = SimpleNamespace(
            id=6, guild=self.guild, joined_at=datetime.fromtimestamp(1000, UTC)
        )
        self.guild.fetch_member = AsyncMock(return_value=member)
        previous = SimpleNamespace(delete=AsyncMock())
        entry = SimpleNamespace(id=21, get_partial_message=Mock(return_value=previous))
        self.guild.get_channel = Mock(return_value=entry)
        self.cog.entry_role = AsyncMock()
        await self.store.save_journey_post(1, 21, 101)
        await self.store.enqueue_join(member)

        async def send(*args, **kwargs):
            self.cog.entry_role.assert_awaited_once()
            previous.delete.assert_not_awaited()
            return SimpleNamespace(id=102)

        with patch("ky_bot.verification.command.deliver", AsyncMock(side_effect=send)) as deliver:
            await asyncio.gather(
                self.cog.deliver_join(1, 6, 1000), self.cog.deliver_join(1, 6, 1000)
            )
        deliver.assert_awaited_once()
        self.assertEqual(deliver.call_args.args[1], "journey")
        self.assertEqual(deliver.call_args.args[4], {"owner": 6})
        previous.delete.assert_awaited_once()
        self.assertEqual(await self.store.journey_post(1), (21, 102))
        self.assertEqual(await self.store.joins(), [])

    async def test_failed_journey_delivery_is_retried_without_deleting_previous_panel(self):
        config = self.config | dict(initial_channel=21, journey_routes={"initial_channel": 21})
        await self.store.save(1, self.revision, config)
        member = SimpleNamespace(
            id=6, guild=self.guild, joined_at=datetime.fromtimestamp(1000, UTC)
        )
        self.guild.fetch_member = AsyncMock(return_value=member)
        previous = SimpleNamespace(delete=AsyncMock())
        self.guild.get_channel = Mock(
            return_value=SimpleNamespace(id=21, get_partial_message=Mock(return_value=previous))
        )
        self.cog.entry_role = AsyncMock()
        await self.store.save_journey_post(1, 21, 101)
        await self.store.enqueue_join(member)
        with patch(
            "ky_bot.verification.command.deliver", AsyncMock(side_effect=ValueError("Unavailable"))
        ):
            await self.cog.deliver_join(1, 6, 1000)
        previous.delete.assert_not_awaited()
        self.assertEqual(await self.store.journey_post(1), (21, 101))
        self.assertTrue(await self.store.pending_join(1, 6, 1000))
        self.assertFalse(await self.store.pending_join(1, 6, 2000))

    async def test_new_destination_drafts_do_not_enable_join_reposts(self):
        await self.store.save(1, self.revision, self.config | dict(initial_channel=21))
        member = SimpleNamespace(
            id=6, guild=self.guild, joined_at=datetime.fromtimestamp(1000, UTC)
        )
        self.guild.fetch_member = AsyncMock(return_value=member)
        self.cog.entry_role = AsyncMock()
        self.cog.post_journey = AsyncMock()
        await self.store.enqueue_join(member)
        await self.cog.deliver_join(1, 6, 1000)
        self.cog.entry_role.assert_awaited_once()
        self.cog.post_journey.assert_not_awaited()

    async def test_publish_sends_both_panels_and_freezes_new_destination_links(self):
        config = self.config | dict(initial_channel=21, role_channel=22)
        self.guild.get_channel = lambda key: SimpleNamespace(id=key)
        calls = []

        async def send(channel, key, published, guild, *args, **kwargs):
            calls.append(key)
            if key == "welcome":
                self.assertEqual(navigation_controls(key, published, guild), [])
                return SimpleNamespace(id=200)
            self.assertTrue(navigation_controls(key, published, guild)[0].url.endswith("/20/200"))
            return SimpleNamespace(id=201)

        with (
            patch("ky_bot.verification.permissions.validate_setup", AsyncMock()),
            patch("ky_bot.verification.command.deliver", AsyncMock(side_effect=send)),
            patch.object(self.tickets_store, "listed", AsyncMock(return_value=[])),
        ):
            await self.cog.publish(self.guild, SimpleNamespace(id=8), self.revision, config)
        self.assertEqual(calls, ["welcome", "journey"])
        _, saved = await self.store.config(1)
        self.assertEqual(saved["journey_routes"]["role_channel"], 22)
        self.assertEqual(saved["journey_routes"]["panel"], 200)
        self.assertEqual(await self.store.journey_post(1), (21, 201))

    async def test_publish_rules_only_edits_existing_card_with_current_mode(self):
        from ky_bot.verification.panels import deliver as real_deliver

        config = copy.deepcopy(self.config) | dict(require_staff=False, require_rules=True)
        config["panels"]["welcome"] = panel_defaults("welcome")
        config["published_panels"]["welcome"] = panel_defaults("welcome")
        revision = await self.store.save(1, self.revision, config)
        message = SimpleNamespace(id=100, edit=AsyncMock(return_value=SimpleNamespace(id=100)))
        channel = SimpleNamespace(
            id=20, get_partial_message=Mock(return_value=message), send=AsyncMock()
        )
        self.guild.get_channel = lambda _: channel
        with (
            patch("ky_bot.verification.permissions.validate_setup", AsyncMock()),
            patch("ky_bot.verification.command.deliver", side_effect=real_deliver),
            patch.object(self.cog, "post_journey", AsyncMock()),
            patch.object(self.tickets_store, "listed", AsyncMock(return_value=[])),
        ):
            await self.cog.publish(self.guild, SimpleNamespace(id=8), revision, config)
        channel.get_partial_message.assert_called_once_with(100)
        channel.send.assert_not_awaited()
        shown = str(message.edit.call_args.kwargs["view"].to_components())
        self.assertIn("Read the rules", shown)
        self.assertIn("private rules panel", shown)
        self.assertNotIn("Read rules & verify", shown)
        self.assertNotIn("our team verifies", shown)
        self.assertNotIn("after approval", shown)
        self.assertFalse((await self.store.config(1))[1]["require_staff"])

    async def test_changing_mode_refreshes_existing_card_while_paused(self):
        config = self.config | dict(enabled=False)
        revision = await self.store.save(1, self.revision, config)
        parent = SimpleNamespace(interaction_check=AsyncMock(return_value=True))
        view = Admin(self.cog, parent, revision, config, "review", None, [], None)
        interaction = SimpleNamespace(
            guild_id=1, guild=self.guild, response=SimpleNamespace(defer=AsyncMock())
        )
        with (
            patch.object(self.cog, "refresh_entry_panels", AsyncMock()) as refresh,
            patch("ky_bot.verification.views.open_menu", AsyncMock()),
        ):
            await view.commit(interaction, require_staff=False)
        refresh.assert_awaited_once_with(self.guild)
        saved = (await self.store.config(1))[1]
        self.assertFalse(saved["require_staff"])
        self.assertFalse(saved["enabled"])
        view.stop()

    async def test_publishing_updates_can_keep_onboarding_off(self):
        self.guild.get_channel = lambda key: SimpleNamespace(id=key)
        with (
            patch("ky_bot.verification.permissions.validate_setup", AsyncMock()),
            patch(
                "ky_bot.verification.command.deliver",
                AsyncMock(return_value=SimpleNamespace(id=200)),
            ),
            patch.object(self.tickets_store, "listed", AsyncMock(return_value=[])),
        ):
            await self.cog.publish(
                self.guild, SimpleNamespace(id=8), self.revision, self.config, enable=False
            )
        self.assertFalse((await self.store.config(1))[1]["enabled"])

    async def test_switch_refreshes_existing_entry_posts_without_publishing_draft_designs(self):
        config = self.config | dict(require_staff=False, initial_channel=21)
        config["panels"]["journey"] = panel_defaults("journey")
        config["panels"]["journey"]["appearance"]["body"] = "Private unpublished draft"
        await self.store.save(1, self.revision, config)
        await self.store.save_journey_post(1, 21, 200)
        entry, arrival = SimpleNamespace(edit=AsyncMock()), SimpleNamespace(edit=AsyncMock())
        self.guild.get_channel = lambda key: SimpleNamespace(
            get_partial_message=lambda ident: entry if key == 20 else arrival,
        )
        before = await self.store.config(1)
        await self.cog.refresh_entry_panels(self.guild)
        self.assertEqual(await self.store.config(1), before)
        entry.edit.assert_awaited_once()
        arrival.edit.assert_awaited_once()
        shown = str(arrival.edit.call_args.kwargs["view"].to_components())
        self.assertIn("Read the rules", shown)
        self.assertNotIn("Staff approval", shown)
        self.assertNotIn("Private unpublished draft", shown)

    async def test_clearing_initial_channel_removes_tracked_entry_panel(self):
        previous = SimpleNamespace(delete=AsyncMock())
        self.guild.get_channel = Mock(
            return_value=SimpleNamespace(get_partial_message=Mock(return_value=previous))
        )
        await self.store.save_journey_post(1, 21, 201)
        await self.cog.post_journey(self.guild, self.config)
        previous.delete.assert_awaited_once()
        self.assertEqual(await self.store.journey_post(1), (0, 0))

    async def test_transcript_retains_component_panels_and_attachment_links(self):
        channel = SimpleNamespace(guild=SimpleNamespace(filesize_limit=8_000_000))
        message = SimpleNamespace(
            content="Member reply",
            embeds=[],
            id=123,
            created_at=datetime.fromtimestamp(1000, UTC),
            author=SimpleNamespace(id=5),
            attachments=[SimpleNamespace(url="https://cdn.example/file.png", filename="file.png")],
            components=[
                SimpleNamespace(to_dict=lambda: {"content": "Shared rules & verification"})
            ],
        )

        async def history(**kwargs):
            yield message

        channel.history = history
        tickets = Tickets(self.bot)
        tickets.store = self.tickets_store
        tickets.get_channel = AsyncMock(return_value=channel)
        tickets.validate_destination = lambda target: None
        body = await tickets.transcript(self.ticket)
        self.assertIn("Shared rules &amp; verification", body)
        self.assertIn("Member reply", body)
        self.assertIn("https://cdn.example/file.png", body)
        self.assertIn("1970-01-01", body)

    async def test_no_rules_starts_ready_not_staff_review(self):
        row, _ = await self.tickets_store.reserve_verification(
            1, 6, self.config | dict(require_rules=False)
        )
        self.assertEqual(row["verification"]["stage"], "ready")

    async def test_only_owner_activity_prevents_expiry(self):
        for author in (SimpleNamespace(id=7, bot=False), SimpleNamespace(id=5, bot=True)):
            await self.cog.record_member_activity(SimpleNamespace(author=author), self.ticket)
        row = await self.tickets_store.get(self.ticket["id"])
        self.assertEqual(row["verification"]["member_activity"], 0)
        await self.cog.record_member_activity(
            SimpleNamespace(author=SimpleNamespace(id=5, bot=False)), row
        )
        row = await self.tickets_store.get(self.ticket["id"])
        self.assertGreater(row["verification"]["member_activity"], 0)

    async def test_unanswered_expires_24_hours_from_creation(self):
        self.cog.archive = AsyncMock()
        with patch(
            "ky_bot.verification.command.time.time", return_value=self.ticket["created"] + 86400
        ):
            await self.cog.maintain_ticket(self.ticket)
        self.cog.archive.assert_awaited_once()
        await self.meta(member_activity=1, stage="review")
        self.cog.archive.reset_mock()
        with patch(
            "ky_bot.verification.command.time.time", return_value=self.ticket["created"] + 200000
        ):
            await self.cog.maintain_ticket(self.ticket)
        self.cog.archive.assert_not_awaited()

    async def test_completed_archives_at_decision_plus_12_hours(self):
        await self.meta(
            outcome="approved", stage="completed", archive_at=90000, decision_message=123
        )
        self.cog.archive = AsyncMock()
        self.cog.decision_message = AsyncMock()
        with patch("ky_bot.verification.command.time.time", return_value=89999):
            await self.cog.maintain_ticket(self.ticket)
        self.cog.archive.assert_not_awaited()
        with patch("ky_bot.verification.command.time.time", return_value=90000):
            await self.cog.maintain_ticket(self.ticket)
        self.cog.archive.assert_awaited_once()

    async def test_reminder_once_and_only_mentions_newcomer(self):
        with patch(
            "ky_bot.verification.command.deliver", AsyncMock(return_value=SimpleNamespace(id=99))
        ) as deliver:
            with patch(
                "ky_bot.verification.command.time.time", return_value=self.ticket["created"] + 43201
            ):
                await self.cog.maintain_ticket(self.ticket)
                row = await self.tickets_store.get(self.ticket["id"])
                await self.cog.maintain_ticket(row)
            deliver.assert_awaited_once()
            self.assertTrue(deliver.call_args.kwargs["ping"])

    async def test_approval_grants_before_removal_and_retries_partial_failure(self):
        entry, verified = SimpleNamespace(id=10), SimpleNamespace(id=11)
        member = SimpleNamespace(roles=[entry], add_roles=AsyncMock(), remove_roles=AsyncMock())
        calls = []

        async def add(*args, **kwargs):
            calls.append("add")
            member.roles.append(verified)

        async def remove(*args, **kwargs):
            calls.append("remove")
            raise ValueError("temporary failure")

        member.add_roles.side_effect, member.remove_roles.side_effect = add, remove
        self.guild.fetch_member = AsyncMock(return_value=member)
        self.cog.roles.checked_roles = AsyncMock(return_value=[entry, verified])
        self.cog.decision_message = AsyncMock()
        await self.meta(stage="deciding", decision="approved", decision_at=1000)
        with self.assertRaisesRegex(ValueError, "temporary"):
            await self.cog.finish_decision(self.ticket, self.guild)
        self.assertEqual(calls, ["add", "remove"])
        row = await self.tickets_store.get(self.ticket["id"])
        self.assertEqual(row["verification"]["stage"], "deciding")
        member.remove_roles.side_effect = None
        await self.cog.finish_decision(row, self.guild)
        row = await self.tickets_store.get(self.ticket["id"])
        self.assertEqual(row["verification"]["archive_at"], 44200)
        self.assertEqual(member.add_roles.await_count, 1)

    async def test_failed_grant_never_removes_entry_role(self):
        member = SimpleNamespace(
            roles=[SimpleNamespace(id=10)],
            add_roles=AsyncMock(side_effect=ValueError("grant failed")),
            remove_roles=AsyncMock(),
        )
        self.guild.fetch_member = AsyncMock(return_value=member)
        self.cog.roles.checked_roles = AsyncMock(
            return_value=[SimpleNamespace(id=10), SimpleNamespace(id=11)]
        )
        await self.meta(stage="deciding", decision="approved", decision_at=1000)
        with self.assertRaises(ValueError):
            await self.cog.finish_decision(self.ticket, self.guild)
        member.remove_roles.assert_not_awaited()

    async def test_old_membership_cannot_receive_approval_after_rejoining(self):
        member = SimpleNamespace(
            joined_at=SimpleNamespace(timestamp=lambda: 2000),
            roles=[],
            add_roles=AsyncMock(),
            remove_roles=AsyncMock(),
        )
        self.guild.fetch_member = AsyncMock(return_value=member)
        self.cog.roles.checked_roles = AsyncMock(
            return_value=[SimpleNamespace(id=10), SimpleNamespace(id=11)]
        )
        self.cog.archive = AsyncMock()
        await self.meta(stage="deciding", decision="approved", decision_at=3000, joined=1000)
        await self.cog.finish_decision(self.ticket, self.guild)
        member.add_roles.assert_not_awaited()
        member.remove_roles.assert_not_awaited()
        self.cog.archive.assert_awaited_once()

    async def test_screening_must_finish_before_role_approval(self):
        member = SimpleNamespace(
            pending=True, roles=[], add_roles=AsyncMock(), remove_roles=AsyncMock()
        )
        self.guild.fetch_member = AsyncMock(return_value=member)
        self.cog.roles.checked_roles = AsyncMock(
            return_value=[SimpleNamespace(id=10), SimpleNamespace(id=11)]
        )
        await self.meta(stage="deciding", decision="approved", decision_at=1000)
        with self.assertRaisesRegex(ValueError, "screening"):
            await self.cog.finish_decision(self.ticket, self.guild)
        member.add_roles.assert_not_awaited()

    async def test_denial_does_not_change_roles(self):
        self.cog.roles.checked_roles = AsyncMock()
        self.cog.decision_message = AsyncMock()
        await self.meta(stage="deciding", decision="denied", decision_at=1000)
        await self.cog.finish_decision(self.ticket, self.guild)
        self.cog.roles.checked_roles.assert_not_awaited()
        self.assertEqual(
            (await self.tickets_store.get(self.ticket["id"]))["verification"]["outcome"], "denied"
        )

    async def test_log_failure_preserves_thread(self):
        meta = copy.deepcopy(self.ticket["verification"])
        meta["config"].update(log_enabled=True, log_channel=999)
        self.ticket = await self.tickets_store.update(self.ticket, verification=meta)
        self.guild.get_channel = lambda key: None
        with self.assertRaisesRegex(ValueError, "log channel"):
            await self.cog.archive(self.ticket, self.guild, "Expired")
        self.channel.edit.assert_not_awaited()
        row = await self.tickets_store.get(self.ticket["id"])
        self.assertFalse(row.get("thread_archived_at"))

    async def test_logging_off_archives_without_transcript_and_dms_member_only(self):
        self.tickets.transcript = AsyncMock()
        self.cog.expiration_dm = AsyncMock()
        await self.cog.archive(self.ticket, self.guild, "Expired")
        self.tickets.transcript.assert_not_awaited()
        self.channel.send.assert_not_awaited()
        self.channel.edit.assert_awaited_once_with(locked=True, archived=True, reason="Expired")
        self.cog.expiration_dm.assert_awaited_once()
        row = await self.tickets_store.get(self.ticket["id"])
        self.assertEqual(row["state"], "closed")

    async def test_expiration_delivered_to_owner_with_original_panel_link(self):
        recipient = SimpleNamespace()
        self.bot.fetch_user.return_value = recipient
        with patch("ky_bot.verification.command.deliver", AsyncMock()) as deliver:
            await self.cog.expiration_dm(self.ticket, self.guild)
            self.bot.fetch_user.assert_awaited_once_with(5)
            self.assertIs(deliver.call_args.args[0], recipient)
            self.assertEqual(deliver.call_args.args[1], "expired")
            self.assertTrue(deliver.call_args.kwargs["controls"][0].url.endswith("/1/20/100"))
        self.channel.send.assert_not_awaited()

    async def test_blocked_dm_has_no_public_fallback(self):
        response = SimpleNamespace(status=403, reason="Forbidden")
        with patch(
            "ky_bot.verification.command.deliver",
            AsyncMock(side_effect=discord.Forbidden(response, "blocked")),
        ):
            await self.cog.expiration_dm(self.ticket, self.guild)
        row = await self.tickets_store.get(self.ticket["id"])
        self.assertEqual(row["verification"]["dm_status"], "blocked")
        self.channel.send.assert_not_awaited()

    async def test_access_rechecks_staff_and_rejects_self_approval(self):
        actor = SimpleNamespace(
            id=5,
            roles=[SimpleNamespace(id=7)],
            guild_permissions=SimpleNamespace(administrator=True),
        )
        self.guild.fetch_member = AsyncMock(return_value=actor)
        i = SimpleNamespace(guild_id=1, guild=self.guild, user=actor)
        with self.assertRaisesRegex(ValueError, "verification team"):
            await self.cog.access(i, self.ticket["id"], staff=True)
        actor.id = 8
        actor.roles = []
        actor.guild_permissions.administrator = False
        with self.assertRaises(ValueError):
            await self.cog.access(i, self.ticket["id"], staff=True)

    async def test_owner_ack_required_before_staff_review(self):
        self.tickets.lock = lambda guild: asyncio.Lock()
        self.guild.fetch_member = AsyncMock(return_value=SimpleNamespace(id=5))
        self.cog.refresh_intro = AsyncMock()
        i = SimpleNamespace(guild_id=1, guild=self.guild, user=SimpleNamespace(id=5), channel_id=30)
        with self.assertRaisesRegex(ValueError, "acknowledge"):
            await self.cog.member_action(i, self.ticket["id"], "review")
        with patch("ky_bot.verification.command.send_private", AsyncMock()):
            await self.cog.member_action(i, self.ticket["id"], "ack")
            row = await self.tickets_store.get(self.ticket["id"])
            self.assertTrue(row["verification"]["acknowledged"])
            self.assertGreater(row["verification"]["member_activity"], 0)
            await self.cog.member_action(i, self.ticket["id"], "review")
        row = await self.tickets_store.get(self.ticket["id"])
        self.assertEqual(row["verification"]["stage"], "review")

    async def test_embed_editor_updates_drafts_only_with_cas(self):
        editor = Designs(self.cog)
        row = await editor.get(1, "welcome")
        revision = await editor.save(
            1, "welcome", row["revision"], body="Custom welcome", footer=None
        )
        _, config = await self.store.config(1)
        self.assertEqual(
            design(config, "welcome", published=False)["appearance"]["body"], "Custom welcome"
        )
        self.assertFalse(config["panels"]["welcome"]["use_footer"])
        self.assertNotEqual(design(config, "welcome")["appearance"]["body"], "Custom welcome")
        with self.assertRaisesRegex(ValueError, "changed"):
            await editor.save(1, "welcome", row["revision"], body="Lost update")
        self.assertNotEqual(revision, row["revision"])

    async def test_all_real_panels_and_setup_menus_fit_discord(self):
        for key in PANELS:
            self.config["published_panels"][key] = panel_defaults(key) | dict(
                introduction="A centered description."
            )
            view, files = render_panel(
                key, self.config, self.guild, controls=[button("0" * 32, "start")], preview=True
            )
            self.assertLessEqual(view.total_children_count, 40, key)
            self.assertLessEqual(len(files), 10, key)
            self.assertIn("verification_description.png", [f.filename for f in files])
            for file in files:
                file.close()
        from ky_bot.design.menu_design import default_profile

        for page in PAGES:
            view = Admin(
                self.cog, SimpleNamespace(design=None), None, self.config, page, "welcome", [], None
            )
            files = category_artwork(view, default_profile("settings:submenu"))
            self.assertLessEqual(view.total_children_count, 40, page)
            self.assertLessEqual(len(files) + 2, 10, page)
            for file in files:
                file.close()

    async def test_templates_keep_generic_wording_by_default(self):
        self.assertIn("community", design(self.config, "approved")["appearance"]["body"])
        self.config["use_server_name"] = True
        self.assertIn("{server_name}", design(self.config, "approved")["appearance"]["body"])
        self.config["panels"]["approved"] = panel_defaults("approved")
        self.config["panels"]["approved"]["appearance"]["body"] = "My custom wording"
        self.assertEqual(
            design(self.config, "approved", published=False)["appearance"]["body"],
            "My custom wording",
        )

    async def test_invalid_questions_and_same_role_rejected(self):
        for changes in (dict(questions=["x"] * 6), dict(questions=[""]), dict(verified_role=10)):
            with self.assertRaises(ValueError):
                validate(self.config | changes)

    async def test_ticket_maintenance_delegates_and_skips_generic_timers(self):
        bot = SimpleNamespace(get_cog=lambda name: self.cog)
        tickets = Tickets(bot)
        self.cog.maintain_ticket = AsyncMock()
        await tickets.maintain_ticket(self.ticket)
        self.cog.maintain_ticket.assert_awaited_once_with(self.ticket)

    async def test_intake_snapshotted_for_existing_ticket(self):
        config = self.config | dict(questions=["Why join?"], saved_replies={"Hello": "Welcome!"})
        row, _ = await self.tickets_store.reserve_verification(1, 6, config)
        config["questions"][0] = "Changed"
        self.assertEqual(row["verification"]["config"]["questions"], ["Why join?"])
        self.assertEqual(row["settings"]["saved_replies"], {"Hello": "Welcome!"})
        modal = Intake(self.cog, row["id"], ["Why join?"])
        self.assertEqual(len(modal.children), 1)

    async def test_recovered_archive_keeps_recorded_decision_message(self):
        await self.meta(stage="completed", outcome="approved", archive_at=1)

        async def decision(ticket, guild):
            meta = copy.deepcopy(ticket["verification"])
            meta["decision_message"] = 321
            await self.tickets_store.update(ticket, verification=meta)

        self.cog.decision_message = decision
        self.cog.archive = AsyncMock()
        await self.cog.maintain_ticket(self.ticket)
        self.assertEqual(
            self.cog.archive.call_args.args[0]["verification"]["decision_message"], 321
        )

    async def test_active_verification_queue_pages_past_25_tickets(self):
        records = [
            self.ticket | dict(id=f"{index:032x}", owner_username=f"Member {index}")
            for index in range(51)
        ]
        view = Admin(
            self.cog,
            SimpleNamespace(design=None),
            None,
            self.config,
            "active",
            None,
            records,
            None,
            offset=25,
        )
        picker = next(item for item in view.walk_children() if isinstance(item, discord.ui.Select))
        self.assertEqual(len(picker.options), 25)
        self.assertEqual(picker.options[0].label.split(" · ")[0], "Member 25")
        self.assertLessEqual(view.total_children_count, 40)

    async def test_autoarchived_active_thread_is_resumed_without_expiring_a_reply(self):
        await self.meta(member_activity=1, stage="review")
        self.channel.archived = True
        await self.cog.maintain_ticket(self.ticket)
        self.channel.edit.assert_awaited_once_with(
            archived=False, locked=False, reason="Resume active welcome verification"
        )

    async def test_verification_staff_tools_hide_unsupported_lifecycle_actions(self):
        from ky_bot.tickets.views import Manage

        view = Manage(self.tickets, self.ticket, 8, staff=True)
        headings = [
            child.children[0].content.split("\n")[0]
            for child in view.panel.children
            if isinstance(child, discord.ui.Section)
        ]
        self.assertNotIn("**RESOLUTION**", headings)
        self.assertNotIn("**AUTOMATION**", headings)
        self.assertNotIn("**CONFIRM RESOLUTION**", headings)
        self.assertIn("**OWNERSHIP**", headings)
        self.assertIn("**STAFF NOTES**", headings)


class PermissionTests(unittest.IsolatedAsyncioTestCase):
    async def test_access_setup_rejects_same_entry_and_verified_role_without_writing(self):
        channels = [
            SimpleNamespace(set_permissions=AsyncMock(), edit=AsyncMock()) for _ in range(3)
        ]
        guild = SimpleNamespace(channels=channels)
        cog = SimpleNamespace(
            roles=SimpleNamespace(
                checked_roles=AsyncMock(
                    return_value=[SimpleNamespace(id=10), SimpleNamespace(id=10)]
                )
            )
        )
        with self.assertRaisesRegex(ValueError, "different entry and verified"):
            await apply_gate(
                cog, guild, SimpleNamespace(id=8), configuration() | {"verified_role": 10}
            )
        for channel in channels:
            channel.set_permissions.assert_not_awaited()
            channel.edit.assert_not_awaited()

    async def test_conflicting_role_allow_detected(self):
        channel = SimpleNamespace(
            id=22, permissions_for=lambda member: SimpleNamespace(view_channel=True)
        )
        member = SimpleNamespace(guild=SimpleNamespace(channels=[channel]))
        with self.assertRaisesRegex(ValueError, "overrides"):
            audit_member(member, configuration())

    async def test_visible_category_does_not_block_restricted_newcomer(self):
        category = SimpleNamespace(
            id=30,
            type=discord.ChannelType.category,
            permissions_for=Mock(return_value=SimpleNamespace(view_channel=True)),
        )
        channel = SimpleNamespace(
            id=22,
            type=discord.ChannelType.text,
            permissions_for=lambda _: SimpleNamespace(view_channel=False),
        )
        member = SimpleNamespace(guild=SimpleNamespace(channels=[category, channel]))
        audit_member(member, configuration())
        category.permissions_for.assert_not_called()
        channel.permissions_for = lambda _: SimpleNamespace(view_channel=True)
        with self.assertRaisesRegex(ValueError, "overrides"):
            audit_member(member, configuration())

    async def test_public_log_channel_rejected(self):
        channel = Mock(spec=discord.TextChannel)
        channel.guild = SimpleNamespace(default_role=SimpleNamespace())
        channel.permissions_for.return_value = SimpleNamespace(view_channel=True)
        with self.assertRaisesRegex(ValueError, "hidden"):
            validate_log(channel, [7])
