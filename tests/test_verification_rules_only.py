"""Rules-only entry changes the selected roles without opening staff tickets."""

import asyncio
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from ky_bot.verification.model import defaults
from ky_bot.verification.rules_only import enter
from ky_bot.verification.store import Store


class RulesOnlyTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = await Store.open(":memory:")
        self.config = defaults() | dict(
            enabled=True,
            require_staff=False,
            entry_role=10,
            verified_role=11,
            generation="a" * 32,
        )
        self.revision = await self.store.save(1, None, self.config)
        self.entry, self.verified, self.other = [SimpleNamespace(id=i) for i in (10, 11, 99)]
        self.member = SimpleNamespace(
            id=5,
            bot=False,
            joined_at=datetime(2026, 12, 1, tzinfo=UTC),
            guild_permissions=SimpleNamespace(administrator=False),
            roles=[self.other],
            add_roles=AsyncMock(),
            remove_roles=AsyncMock(),
        )
        self.guild = SimpleNamespace(id=1, fetch_member=AsyncMock(return_value=self.member))
        self.i = SimpleNamespace(
            guild_id=1,
            guild=self.guild,
            user=self.member,
            followup=SimpleNamespace(send=AsyncMock()),
        )

        async def entry_role(member, config):
            member.roles = [self.other, self.entry]

        self.cog = SimpleNamespace(
            store=self.store,
            join_locks={},
            entry_role=AsyncMock(side_effect=entry_role),
            roles=SimpleNamespace(
                checked_roles=AsyncMock(return_value=(self.entry, self.verified))
            ),
            tickets=SimpleNamespace(create=AsyncMock(), config_lock=asyncio.Lock()),
        )
        self.audit = patch("ky_bot.verification.rules_only.audit_member").start()
        self.view = Mock()
        self.render = patch(
            "ky_bot.verification.rules_only.render_panel", return_value=(self.view, [])
        ).start()
        self.addCleanup(patch.stopall)

    async def asyncTearDown(self):
        await self.store.close()

    async def test_opening_rules_does_not_grant_verified_role_or_create_ticket(self):
        await enter(self.cog, self.i, self.config["generation"])
        self.assertEqual(self.render.call_args.args[0], "entry_rules")
        self.assertTrue(self.i.followup.send.call_args.kwargs["ephemeral"])
        self.assertEqual(
            self.render.call_args.kwargs["controls"][0].item.label,
            "I have read and agree to the rules",
        )
        self.member.add_roles.assert_not_awaited()
        self.member.remove_roles.assert_not_awaited()
        self.cog.tickets.create.assert_not_awaited()
        self.audit.assert_called_once_with(self.member, self.config)

    async def test_acceptance_removes_fresh_entry_role_and_preserves_other_roles(self):
        await enter(self.cog, self.i, self.config["generation"], accepted=True)
        self.member.add_roles.assert_awaited_once_with(
            self.verified, atomic=True, reason="Server rules accepted"
        )
        self.member.remove_roles.assert_awaited_once_with(
            self.entry, atomic=True, reason="Server rules accepted"
        )
        self.assertIn(self.other, self.member.roles)
        self.cog.tickets.create.assert_not_awaited()
        record = await self.store.rules_acceptance(
            1, 5, self.config["generation"], self.member.joined_at.timestamp()
        )
        self.assertEqual(record[1], "completed")
        self.assertEqual(self.render.call_args.args[0], "approved")

    async def test_failed_role_removal_can_be_retried(self):
        self.member.remove_roles.side_effect = RuntimeError("Temporary failure")
        with self.assertRaisesRegex(RuntimeError, "Temporary failure"):
            await enter(self.cog, self.i, self.config["generation"], accepted=True)
        self.member.roles.append(self.verified)
        self.member.remove_roles.side_effect = None
        await enter(self.cog, self.i, self.config["generation"], accepted=True)
        self.assertEqual(self.member.add_roles.await_count, 1)
        self.assertEqual(self.member.remove_roles.await_count, 2)

    async def test_stale_panel_or_changed_mode_cannot_grant_roles(self):
        with self.assertRaisesRegex(ValueError, "changed"):
            await enter(self.cog, self.i, "b" * 32, accepted=True)
        await self.store.save(1, self.revision, self.config | {"require_staff": True})
        with self.assertRaisesRegex(ValueError, "changed"):
            await enter(self.cog, self.i, self.config["generation"], accepted=True)
        self.member.add_roles.assert_not_awaited()

    async def test_no_rules_and_no_staff_enters_without_a_rules_panel_or_ticket(self):
        await self.store.save(1, self.revision, self.config | {"require_rules": False})
        await enter(self.cog, self.i, self.config["generation"])
        self.assertEqual(self.render.call_args.args[0], "approved")
        self.assertEqual(self.render.call_count, 1)
        self.member.add_roles.assert_awaited_once_with(
            self.verified, atomic=True, reason="Welcome entry completed"
        )
        self.member.remove_roles.assert_awaited_once_with(
            self.entry, atomic=True, reason="Welcome entry completed"
        )
        self.cog.tickets.create.assert_not_awaited()
