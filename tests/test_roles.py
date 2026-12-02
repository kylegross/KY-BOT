import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import discord

from ky_bot.roles.command import RoleManagement
from ky_bot.roles.service import Service, change, selected
from ky_bot.roles.store import Store, defaults
from ky_bot.roles.views import (
    Menu,
    PublicRoles,
    Session,
    artwork,
    bulk_defaults,
    panel_defaults,
    rule_defaults,
)


class Role:
    def __init__(self, role_id, position, **permissions):
        self.id, self.position = role_id, position
        self.permissions = discord.Permissions(**permissions)
        self.managed, self.name = False, str(role_id)

    def is_default(self):
        return self.position == 0

    def __lt__(self, other):
        return self.position < other.position

    def __ge__(self, other):
        return self.position >= other.position


def environment():
    everyone, assignable = Role(1, 0), Role(10, 10)
    admin, bot_role = Role(20, 90, administrator=True), Role(30, 80, manage_roles=True)
    roles = [everyone, assignable, admin, bot_role]
    guild = SimpleNamespace(id=1, owner_id=999, me=SimpleNamespace(id=99))

    def member(member_id, member_roles, **changes):
        return SimpleNamespace(
            id=member_id,
            roles=[everyone] + member_roles,
            pending=False,
            bot=False,
            guild=guild,
            joined_at=None,
            add_roles=AsyncMock(),
            remove_roles=AsyncMock(),
            **changes,
        )

    actor, bot, target = member(50, [admin]), member(99, [bot_role]), member(60, [])
    members = {50: actor, 99: bot, 60: target}

    async def fetch(member_id):
        return members[member_id]

    guild.fetch_member = AsyncMock(side_effect=fetch)
    guild.fetch_roles = AsyncMock(return_value=roles)
    guild.get_role = lambda role_id: next((role for role in roles if role.id == role_id), None)
    return guild, members, roles


class RoleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = await Store.open(":memory:")
        self.guild, self.members, self.roles = environment()
        self.service = Service(SimpleNamespace(get_guild=lambda _: self.guild), self.store)

    async def asyncTearDown(self):
        await self.store.db.close()

    async def test_revision_conflicts_and_guild_isolation(self):
        revision = await self.store.save(1, None, defaults())
        with self.assertRaisesRegex(ValueError, "changed"):
            await self.store.save(1, None, defaults())
        self.assertEqual((await self.store.config(1))[0], revision)
        self.assertEqual(await self.store.config(2), (None, defaults()))

    async def test_only_selected_roles_change_and_noops_are_skipped(self):
        member = self.members[60]
        self.assertTrue(await change(member, [self.roles[1]], "assign", "test"))
        member.add_roles.assert_awaited_once_with(self.roles[1], reason="test", atomic=True)
        member.roles.append(self.roles[1])
        self.assertFalse(await change(member, [self.roles[1]], "assign", "test"))
        self.assertTrue(await change(member, [self.roles[1]], "remove", "test"))
        member.remove_roles.assert_awaited_once_with(self.roles[1], reason="test", atomic=True)

    async def test_fresh_permission_hierarchy_and_public_role_checks(self):
        await self.service.checked_roles(self.guild, 50, [10])
        for ids in ([1], [30], [999]):
            with self.assertRaises(ValueError):
                await self.service.checked_roles(self.guild, 50, ids)
        self.roles[1].permissions.manage_roles = True
        with self.assertRaisesRegex(ValueError, "staff"):
            await self.service.checked_roles(self.guild, 50, [10], public=True)
        self.roles[2].permissions.administrator = False
        with self.assertRaisesRegex(ValueError, "Administrator"):
            await self.service.checked_roles(self.guild, 50, [10])

    async def test_target_filters_and_exclusions(self):
        member = self.members[60]
        data = bulk_defaults("assign") | dict(scope="everyone")
        self.assertTrue(selected(member, data))
        data["exclude_members"] = [60]
        self.assertFalse(selected(member, data))
        data.update(exclude_members=[], scope="roles", filter_roles=[10])
        self.assertFalse(selected(member, data))
        member.roles.append(self.roles[1])
        self.assertTrue(selected(member, data))
        data["exclude_roles"] = [10]
        self.assertFalse(selected(member, data))

    async def test_selected_people_review_does_not_scan_the_entire_server(self):
        self.guild.fetch_members = Mock(side_effect=AssertionError("Unnecessary full member scan"))
        data = bulk_defaults("assign") | dict(roles=[10], members=[60])
        result = await self.service.preview(self.guild, 50, data)
        self.assertEqual(result["targets"], [60])
        self.guild.fetch_members.assert_not_called()

    async def test_bulk_job_resume_lease_progress_and_cancellation(self):
        data = bulk_defaults("assign") | dict(
            roles=[10],
            members=[60],
            targets=[60],
            cursor=0,
            changed=0,
            skipped=0,
            failed=0,
            failures=[],
            error="",
        )
        token = await self.store.create_job(1, 50, data)
        with self.assertRaisesRegex(ValueError, "already running"):
            await self.store.create_job(1, 50, data)
        job = await self.store.claim()
        self.assertIsNone(await self.store.claim())
        await self.service.run_batch(job)
        _, state, result = await self.store.job(1, token)
        self.assertEqual((state, result["cursor"], result["changed"]), ("complete", 1, 1))
        next_token = await self.store.create_job(1, 50, data)
        claimed = await self.store.claim()
        await self.store.cancel(1, next_token)
        await self.store.progress(next_token, claimed[-1], data, done=True)
        self.assertEqual((await self.store.job(1, next_token))[1], "cancelled")

    async def test_autorole_waits_for_screening_then_starts_delay(self):
        rule = rule_defaults(50) | dict(roles=[10], delay=60)
        await self.store.save(1, None, dict(autoroles=[rule], panels=[]))
        member = self.members[60]
        member.pending = True
        await self.service.enqueue_join(member)
        pending = (await self.store.pending())[0]
        await self.service.autorole(pending)
        member.add_roles.assert_not_awaited()
        member.pending = False
        await self.service.autorole(pending)
        member.add_roles.assert_not_awaited()
        self.assertEqual(await self.store.pending(), [])
        await self.service.autorole((1, 60, rule["id"], pending[3], time.time() - 1))
        member.add_roles.assert_awaited_once()

    async def test_deleted_autorule_cancels_pending_work(self):
        await self.store.schedule(1, 60, "obsolete", time.time(), 0)
        await self.service.autorole((await self.store.pending())[0])
        self.members[60].add_roles.assert_not_awaited()
        self.assertEqual(await self.store.pending(), [])

    async def test_completed_screening_does_not_restart_on_join_only_rules(self):
        rule = rule_defaults(50) | dict(roles=[10], screening=False, delay=60)
        await self.store.save(1, None, dict(autoroles=[rule], panels=[]))
        await self.service.enqueue_join(self.members[60], screening_completed=True)
        self.assertEqual(await self.store.pending(), [])

    async def test_lost_lease_cannot_execute_bulk_changes(self):
        data = bulk_defaults("assign") | dict(
            roles=[10],
            members=[60],
            targets=[60],
            cursor=0,
            changed=0,
            skipped=0,
            failed=0,
            failures=[],
            error="",
        )
        await self.store.create_job(1, 50, data)
        job = await self.store.claim()
        await self.service.run_batch((*job[:-1], "obsolete-lease"))
        self.members[60].add_roles.assert_not_awaited()

    async def test_full_history_page_stays_within_component_and_text_limits(self):
        import json

        data = bulk_defaults("assign") | dict(
            changed=10,
            skipped=0,
            failed=0,
            roles=[10],
            targets=[60],
            cursor=1,
            failures=[],
            error="",
        )
        interaction = SimpleNamespace(guild=self.guild, user=SimpleNamespace(id=50))
        store = SimpleNamespace(
            recent=AsyncMock(
                return_value=(
                    [
                        (
                            50,
                            time.time(),
                            "Autoroles",
                            json.dumps(
                                dict(
                                    member=60,
                                    roles=list(range(100000000000000000, 100000000000000025)),
                                    result="Assigned",
                                )
                            ),
                        )
                        for _ in range(4)
                    ],
                    [
                        (str(index), 50, "complete", time.time(), json.dumps(data))
                        for index in range(4)
                    ],
                )
            )
        )
        session = Session(SimpleNamespace(store=store), Mock(), interaction)
        session.config = defaults()
        view = Menu(session, "history")
        await view.history()
        view.finish()
        self.assertLessEqual(view.total_children_count, 40)
        self.assertLessEqual(view.content_length(), 4000)
        view.stop()

    async def test_self_assign_checks_message_and_offered_roles(self):
        panel = panel_defaults(50) | dict(roles=[10], channel=100, message=200)
        await self.store.save(1, None, dict(autoroles=[], panels=[panel]))
        interaction = SimpleNamespace(
            guild=self.guild, user=self.members[60], message=SimpleNamespace(id=200), channel_id=100
        )
        await self.service.self_assign(interaction, panel["id"], [10])
        self.members[60].add_roles.assert_awaited_once()
        for channel, message, values in ((101, 200, [10]), (100, 201, [10]), (100, 200, [20])):
            interaction.channel_id, interaction.message.id = channel, message
            with self.assertRaises(ValueError):
                await self.service.self_assign(interaction, panel["id"], values)

    async def test_self_assign_clear_and_dynamic_controls_survive_restart(self):
        panel = panel_defaults(50) | dict(roles=[10], channel=100, message=200)
        await self.store.save(1, None, dict(autoroles=[], panels=[panel]))
        self.members[60].roles.append(self.roles[1])
        interaction = SimpleNamespace(
            guild=self.guild, user=self.members[60], message=SimpleNamespace(id=200), channel_id=100
        )
        await self.service.self_assign(interaction, panel["id"], [])
        self.members[60].remove_roles.assert_awaited_once()
        item = PublicRoles(panel["id"])
        restored = await PublicRoles.from_custom_id(
            interaction, item.item, item.template.fullmatch(item.custom_id)
        )
        self.assertEqual(restored.panel_id, panel["id"])
        self.assertTrue(restored.is_persistent())

    async def test_publication_saves_offered_roles_and_preserves_paused_status(self):
        channel = Mock(spec=discord.TextChannel)
        channel.id = 100
        channel.permissions_for.return_value = SimpleNamespace(
            **{
                key: True
                for key in (
                    "view_channel",
                    "send_messages",
                    "embed_links",
                    "attach_files",
                    "read_message_history",
                )
            }
        )
        channel.send = AsyncMock(return_value=SimpleNamespace(id=200, delete=AsyncMock()))
        self.guild.get_channel = lambda _: channel
        cog = RoleManagement(SimpleNamespace())
        cog.store, cog.service = self.store, self.service
        session = Session(
            cog, Mock(), SimpleNamespace(guild=self.guild, user=SimpleNamespace(id=50))
        )
        session.config = defaults()
        panel = panel_defaults(50) | dict(roles=[10], channel=100, enabled=False)
        with patch("ky_bot.roles.command.render_menu", return_value=(b"header", b"footer")):
            await cog.publish(session, panel)
        saved = (await self.store.config(1))[1]["panels"][0]
        self.assertEqual(saved["message"], 200)
        self.assertEqual(saved["published"]["roles"], [10])
        self.assertFalse(saved["enabled"])
        channel.send.assert_awaited_once()

    async def test_self_assign_draft_changes_are_not_offered_until_published(self):
        panel = panel_defaults(50) | dict(
            roles=[20], channel=100, message=200, published=dict(roles=[10], actor=50, single=False)
        )
        await self.store.save(1, None, dict(autoroles=[], panels=[panel]))
        interaction = SimpleNamespace(
            guild=self.guild, user=self.members[60], message=SimpleNamespace(id=200), channel_id=100
        )
        await self.service.self_assign(interaction, panel["id"], [10])
        with self.assertRaisesRegex(ValueError, "offered"):
            await self.service.self_assign(interaction, panel["id"], [20])

    async def test_stale_draft_cannot_overwrite_another_administrator(self):
        cog = SimpleNamespace(store=self.store)
        session = Session(
            cog, Mock(), SimpleNamespace(guild=self.guild, user=SimpleNamespace(id=50))
        )
        session.config = defaults()
        session.rule = rule_defaults(50) | dict(roles=[10])
        await self.store.save(1, None, defaults())
        with patch("ky_bot.roles.views.display_menu", new=AsyncMock()):
            await session.show(Mock(), "rule")
        with self.assertRaisesRegex(ValueError, "changed"):
            await session.save_entry("autoroles", session.rule)
        session.view.stop()

    async def test_all_role_menus_fit_discord_component_limits(self):
        interaction = SimpleNamespace(guild=self.guild, user=SimpleNamespace(id=50))
        session = Session(SimpleNamespace(store=self.store), Mock(), interaction)
        session.config = defaults()
        session.bulk = bulk_defaults("assign")
        session.rule, session.panel = rule_defaults(50), panel_defaults(50)
        session.review = session.bulk | dict(targets=[60])
        for page in (
            "home",
            "assign",
            "remove",
            "review",
            "autoroles",
            "rule",
            "self_assign",
            "panel",
            "history",
            "job",
        ):
            for scope in ("selected", "roles", "everyone"):
                session.bulk["scope"] = scope
                view = Menu(session, page)
                view.finish()
                self.assertLessEqual(view.total_children_count, 40, (page, scope))
                self.assertTrue(view.to_components())
                view.stop()
        files = await artwork("home")
        try:
            self.assertEqual(
                [file.filename for file in files], ["roles_header.png", "roles_footer.png"]
            )
        finally:
            for file in files:
                file.close()
