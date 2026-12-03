import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
from multidict import MultiDict
from test_roles import Role, environment

from ky_bot.dashboard.role_editor import parse, preview_html
from ky_bot.roles.panels import category, choice, pages, render, upgrade, validate
from ky_bot.roles.service import Service
from ky_bot.roles.store import Store, defaults
from ky_bot.roles.views import panel_defaults


def menu():
    panel = upgrade(panel_defaults(50))
    panel.update(title="YOUR ROLES", channel=100, message=200)
    panel["categories"] = [
        category()
        | dict(
            name="Any custom category",
            single=True,
            choices=[
                choice() | dict(label="First choice", role=10),
                choice() | dict(label="Other choice", role=11, emoji="🌿"),
            ],
        ),
        category()
        | dict(
            name="Another category",
            choices=[choice() | dict(label="Independent choice", role=12, emoji="🌙")],
        ),
    ]
    return validate(panel, publish=True)


class RoleMenuTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = await Store.open(":memory:")
        self.guild, self.members, self.roles = environment()
        self.roles.extend([Role(11, 11), Role(12, 12)])
        self.service = Service(SimpleNamespace(), self.store)
        self.panel = menu()
        self.panel["published"] = {
            key: copy.deepcopy(value) for key, value in self.panel.items() if key != "published"
        }
        await self.store.save(1, None, defaults() | dict(panels=[self.panel]))
        self.context = SimpleNamespace(
            guild=self.guild, user=self.members[60], channel_id=100, message=SimpleNamespace(id=200)
        )

    async def asyncTearDown(self):
        await self.store.db.close()

    async def test_toggle_assigns_and_second_click_removes_only_that_role(self):
        ident = self.panel["categories"][0]["choices"][0]["id"]
        self.assertTrue(await self.service.role_choice(self.context, self.panel["id"], ident))
        self.members[60].add_roles.assert_awaited_once()
        self.members[60].roles += [self.guild.get_role(10), self.guild.get_role(12)]
        self.assertFalse(await self.service.role_choice(self.context, self.panel["id"], ident))
        self.assertEqual(self.members[60].remove_roles.call_args.args, (self.guild.get_role(10),))

    async def test_single_choice_preserves_roles_from_other_categories(self):
        self.members[60].roles += [self.guild.get_role(10), self.guild.get_role(12)]
        ident = self.panel["categories"][0]["choices"][1]["id"]
        await self.service.role_choice(self.context, self.panel["id"], ident)
        self.assertEqual(self.members[60].add_roles.call_args.args, (self.guild.get_role(11),))
        self.assertEqual(self.members[60].remove_roles.call_args.args, (self.guild.get_role(10),))

    async def test_reaction_add_is_idempotent_and_remove_unassigns(self):
        self.members[60].roles.append(self.guild.get_role(10))
        ident = self.panel["categories"][0]["choices"][0]["id"]
        await self.service.role_choice(self.context, self.panel["id"], ident, desired=True)
        self.members[60].add_roles.assert_not_awaited()
        await self.service.role_choice(self.context, self.panel["id"], ident, desired=False)
        self.members[60].remove_roles.assert_awaited_once()

    async def test_public_choice_rechecks_binding_and_role_permissions(self):
        ident = self.panel["categories"][0]["choices"][0]["id"]
        self.context.channel_id = 101
        with self.assertRaisesRegex(ValueError, "no longer active"):
            await self.service.role_choice(self.context, self.panel["id"], ident)
        self.context.channel_id = 100
        self.roles[1].permissions.manage_roles = True
        with self.assertRaises(ValueError):
            await self.service.role_choice(self.context, self.panel["id"], ident)
        self.members[60].add_roles.assert_not_awaited()

    async def test_published_snapshot_is_independent_of_unsaved_role_changes(self):
        revision, config = await self.store.config(1)
        config["panels"][0]["categories"][0]["choices"][0]["role"] = 12
        await self.store.save(1, revision, config)
        ident = self.panel["categories"][0]["choices"][0]["id"]
        await self.service.role_choice(self.context, self.panel["id"], ident)
        self.assertEqual(self.members[60].add_roles.call_args.args, (self.guild.get_role(10),))

    async def test_all_styles_and_heading_layouts_render_real_pages(self):
        for style in ("buttons", "reactions", "explained"):
            for layout in ("text", "trailing", "centered"):
                panel = menu() | dict(style=style)
                panel["appearance"]["line_layout"] = layout
                for page in range(len(pages(panel))):
                    view, files = render(panel, page, preview=True)
                    try:
                        self.assertLessEqual(view.total_children_count, 40)
                        self.assertLessEqual(len(files), 10)
                        html = preview_html(view, files)
                        self.assertIn("data:image/png;base64,", html)
                        self.assertIn("role_description.png", [file.filename for file in files])
                        if len(pages(panel)) > 1:
                            self.assertIn("Previous page", html)
                            self.assertIn("Next page", html)
                            self.assertIn(f"Page {page + 1} of", html)
                    finally:
                        for file in files:
                            file.close()

    async def test_reaction_emojis_are_unique_across_all_categories(self):
        panel = menu() | dict(style="reactions")
        panel["categories"][1]["choices"][0]["emoji"] = "✨"
        with self.assertRaisesRegex(ValueError, "different emoji"):
            validate(panel)

    async def test_stale_legacy_selector_cannot_replace_category_roles(self):
        with self.assertRaisesRegex(ValueError, "updated"):
            await self.service.self_assign(self.context, self.panel["id"], [])
        self.members[60].remove_roles.assert_not_awaited()

    async def test_category_command_center_menus_fit_discord(self):
        from ky_bot.roles.views import Menu

        for editing in (False, True):
            session = SimpleNamespace(panel=menu(), generation=1, role_choice_editor=editing)
            view = Menu(session, "panel")
            view.finish()
            self.assertLessEqual(view.total_children_count, 40)

    async def test_footer_styles_and_frames_are_supported(self):
        for content in ("emblem", "text", "none"):
            panel = menu() | dict(footer_content=content, header_frame=False, footer_frame=False)
            panel["appearance"].update(footer_text="YOUR FOOTER", footer_style="decorative")
            view, files = render(panel)
            self.assertIn("role_footer_text.png", [file.filename for file in files])
            for file in files:
                file.close()

    async def test_publish_and_page_use_the_saved_snapshot(self):
        from ky_bot.roles.command import RoleManagement
        from ky_bot.roles.views import Session

        message = SimpleNamespace(
            id=200,
            edit=AsyncMock(),
            add_reaction=AsyncMock(),
            clear_reactions=AsyncMock(),
            delete=AsyncMock(),
        )
        channel = Mock(spec=discord.TextChannel)
        channel.id = 100
        channel.fetch_message = AsyncMock(return_value=message)
        channel.permissions_for.return_value = SimpleNamespace(
            **{
                key: True
                for key in (
                    "view_channel",
                    "send_messages",
                    "embed_links",
                    "attach_files",
                    "read_message_history",
                    "add_reactions",
                    "manage_messages",
                )
            }
        )
        self.guild.get_channel = lambda ident: channel
        cog = RoleManagement(SimpleNamespace())
        cog.store, cog.service = self.store, self.service
        session = Session(cog, None, SimpleNamespace(guild=self.guild, user=self.members[50]))
        session.revision, session.config = await self.store.config(1)
        await cog.publish(session, self.panel)
        saved = (await self.store.config(1))[1]["panels"][0]
        self.assertIn("categories", saved["published"])
        self.assertEqual(saved["published"]["roles"], [10, 11, 12])
        message.edit.reset_mock()
        self.context.guild_id = 1
        self.context.message = message
        await cog.role_page(self.context, self.panel["id"], 1)
        message.edit.assert_awaited_once()

    async def test_reaction_publish_seeds_choices_and_preserves_other_panels(self):
        from ky_bot.roles.command import RoleManagement
        from ky_bot.roles.views import Session

        message = SimpleNamespace(
            id=201, edit=AsyncMock(), add_reaction=AsyncMock(), delete=AsyncMock()
        )
        channel = Mock(spec=discord.TextChannel)
        channel.id = 100
        channel.send = AsyncMock(return_value=message)
        channel.permissions_for.return_value = SimpleNamespace(
            **{
                key: True
                for key in (
                    "view_channel",
                    "send_messages",
                    "embed_links",
                    "attach_files",
                    "read_message_history",
                    "add_reactions",
                    "manage_messages",
                )
            }
        )
        self.guild.get_channel = lambda ident: channel
        cog = RoleManagement(SimpleNamespace())
        cog.store, cog.service = self.store, self.service
        session = Session(cog, None, SimpleNamespace(guild=self.guild, user=self.members[50]))
        session.revision, session.config = await self.store.config(1)
        other = menu() | dict(style="reactions", message=0)
        await cog.publish(session, other)
        self.assertEqual(message.add_reaction.await_count, 3)
        self.assertEqual(len((await self.store.config(1))[1]["panels"]), 2)

    async def test_draft_parser_preserves_server_owned_publication_binding(self):
        draft = menu() | dict(actor=123, message=999, published={"roles": [20]})
        form = MultiDict(role_menu=json.dumps(draft))
        parsed = parse(form, self.panel, 50, {})
        self.assertEqual(parsed["message"], 200)
        self.assertEqual(parsed["actor"], 50)
        self.assertEqual(parsed["published"]["roles"], [10, 11, 12])

    async def test_snowflakes_remain_exact_through_browser_json(self):
        draft = menu()
        ident = 123456789012345678
        draft["categories"][0]["choices"][0]["role"] = str(ident)
        parsed = parse(MultiDict(role_menu=json.dumps(draft)), self.panel, 50, {})
        self.assertEqual(parsed["categories"][0]["choices"][0]["role"], ident)

    async def test_malformed_or_duplicate_choices_rejected(self):
        panel = menu()
        panel["categories"][1]["choices"][0]["role"] = 10
        with self.assertRaisesRegex(ValueError, "only once"):
            validate(panel)
