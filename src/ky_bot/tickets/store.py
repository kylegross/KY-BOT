"""Guild-scoped settings, ticket reservations and retryable delivery records."""

import copy
import json
import time
import uuid

from ky_bot.askdm.store import Store as Connection

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS verification_active (guild BIGINT NOT NULL, owner BIGINT "
    "NOT NULL, ticket TEXT NOT NULL, PRIMARY KEY(guild,owner))",
    (
        "CREATE TABLE IF NOT EXISTS ticket_member_numbers "
        "(guild BIGINT NOT NULL, owner BIGINT NOT NULL, last_number BIGINT NOT NULL, "
        "PRIMARY KEY(guild,owner))"
    ),
    (
        "CREATE TABLE IF NOT EXISTS ticket_numbers "
        "(guild BIGINT PRIMARY KEY, last_number BIGINT NOT NULL)"
    ),
    (
        "CREATE TABLE IF NOT EXISTS ticket_settings (guild BIGINT PRIMARY "
        "KEY, revision TEXT NOT NULL, data TEXT NOT NULL)"
    ),
    (
        "CREATE TABLE IF NOT EXISTS tickets (id TEXT PRIMARY KEY, guild "
        "BIGINT NOT NULL, owner BIGINT NOT NULL, channel BIGINT NOT NULL "
        "DEFAULT 0, state TEXT NOT NULL, created DOUBLE PRECISION NOT "
        "NULL, data TEXT NOT NULL)"
    ),
    "CREATE INDEX IF NOT EXISTS tickets_guild_owner ON tickets(guild,owner,state)",
    "CREATE INDEX IF NOT EXISTS tickets_channel ON tickets(guild,channel)",
    (
        "CREATE TABLE IF NOT EXISTS ticket_events (id TEXT PRIMARY KEY, "
        "ticket TEXT NOT NULL, destination BIGINT NOT NULL, delivered "
        "BIGINT NOT NULL DEFAULT 0, created DOUBLE PRECISION NOT NULL, "
        "data TEXT NOT NULL, retry_at DOUBLE PRECISION NOT NULL DEFAULT 0)"
    ),
    "CREATE INDEX IF NOT EXISTS ticket_events_pending ON ticket_events(delivered,created)",
    (
        "CREATE TABLE IF NOT EXISTS ticket_archives (id TEXT PRIMARY KEY, "
        "guild BIGINT NOT NULL, created DOUBLE PRECISION NOT NULL, body "
        "TEXT NOT NULL)"
    ),
)


def defaults():
    return dict(
        enabled=False,
        panels={},
        types={},
        defaults=dict(
            support_roles=[],
            manager_roles=[],
            approver_roles=[],
            log_viewer_roles=None,
            require_approval=False,
            log_channels=[],
            transcript_channels=[],
            category=0,
            allowed_roles=[],
            blocked_roles=[],
            cooldown=60,
            max_open=2,
            user_close=True,
            dm_transcript=False,
            feedback=True,
            ping_staff=False,
            auto_close_hours=0,
            reminder_hours=0,
            escalation_hours=0,
            support_start=0,
            support_end=24,
            timezone="America/New_York",
            retention_days=30,
            saved_replies={},
            welcome="Thanks for contacting staff. Please explain your issue below.",
            close_message="Your ticket has been closed. Thank you for contacting staff.",
        ),
    )


def new_panel(name, channel=0):
    return dict(
        saved_colors={},
        name=name,
        channel=channel,
        published_channel=0,
        message=0,
        enabled=True,
        title="Contact Staff",
        description="Choose a topic below to open a private ticket.",
        introduction=None,
        color="BDC3CA",
        image="",
        footer="KY BOT • Private support",
        types=[],
        overrides={},
        header_palette=None,
        footer_palette=None,
        header_mode="ky",
        header_finish="dark_silver",
        header_custom=None,
        footer_mode="ky",
        footer_finish="dark_silver",
        footer_custom=None,
        header_title=None,
        header_text_color=None,
        footer_text_color=None,
        footer_content="emblem",
        footer_banner_text="",
        footer_icon=None,
        before_text=None,
        before_heading="",
        before_heading_style="bold",
        before_sections=[],
        before_style="plain",
        before_finish=None,
        before_color=None,
        after_text="",
        after_heading="",
        after_heading_style="bold",
        after_sections=[],
        after_style="plain",
        after_finish=None,
        after_color=None,
    )


def new_type(name):
    return dict(
        name=name,
        description="Contact the support team",
        emoji="🎫",
        enabled=True,
        questions=["How can we help?"],
        overrides={},
        section_title=None,
        button_label=None,
        heading_style="bold",
        description_style="subtext",
        heading_finish=None,
        heading_color=None,
        heading_line_color=None,
        saved_colors={},
    )


def effective(config, type_id, panel_id=None):
    kind = config["types"].get(type_id)
    if not kind or not kind["enabled"]:
        raise ValueError("This ticket type is disabled or no longer exists.")
    panel = config["panels"].get(panel_id, {})
    result = copy.deepcopy(
        defaults()["defaults"] | config["defaults"] | panel.get("overrides", {}) | kind["overrides"]
    )
    from .opening import opening_design

    result["opening_panel"] = opening_design(panel, welcome=result["welcome"])
    result["thread_parent"] = panel.get("published_channel") or panel.get("channel", 0)
    return result


def validate(config):
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    from ky_bot.design.saved_colors import validate_colors
    from ky_bot.design.text_colour import text_colour

    from .presentation import BODY_STYLES, HEADING_STYLES, PANEL_TEXT_STYLES, panel_text

    if len(config["types"]) > 100 or len(config["panels"]) > 100:
        raise ValueError("A server can configure up to 100 panels and 100 ticket types.")
    for panel in config["panels"].values():
        introduction = panel.get("introduction")
        if introduction is not None and (
            not isinstance(introduction, str) or len(introduction) > 250
        ):
            raise ValueError("Keep the centered panel description under 250 characters.")
        from .sections import validate_sections

        validate_sections(panel)
        from ky_bot.design.metallic import parse_palette

        parse_palette(panel.get("header_palette"))
        parse_palette(panel.get("footer_palette"))
        panel["saved_colors"] = validate_colors(panel.get("saved_colors", {}))
        for key in ("header_text_color", "footer_text_color"):
            panel[key] = text_colour(panel.get(key))
        for position, limit in (("before", 1500), ("after", 1000)):
            text = panel_text(panel, position)
            style = panel.get(position + "_style", "plain")
            if len(text) > limit or style not in PANEL_TEXT_STYLES:
                raise ValueError(
                    f"Use a supported text style and up to {limit} characters "
                    f"{position} the buttons."
                )
            if style == "decorative" and text and (len(text) > 80 or "\n" in text):
                raise ValueError("KY BOT special text uses one line of up to 80 characters.")
            if panel.get(position + "_finish") not in {
                None,
                "gold",
                "dark_silver",
                "silver_neon",
                "red_iridescent",
            }:
                raise ValueError("Choose a supported panel text finish.")
            panel[position + "_line_color"] = text_colour(panel.get(position + "_line_color"))
            color = panel.get(position + "_color")
            if color is not None:
                color = text_colour(color).removeprefix("#")
                panel[position + "_color"] = color
            if color is not None:
                try:
                    if len(color) != 6:
                        raise ValueError
                    int(color, 16)
                except ValueError:
                    raise ValueError("Use a six-digit panel text color.") from None
        title = panel.get("header_title")
        if title is not None and (not isinstance(title, str) or len(title) > 80 or "\n" in title):
            raise ValueError("Use a single-line header title of up to 80 characters.")
        if panel.get("footer_content", "emblem") not in {"emblem", "text", "icon"}:
            raise ValueError("Choose the footer emblem, text or a custom icon.")
        if len(panel.get("footer_banner_text", "")) > 80 or "\n" in panel.get(
            "footer_banner_text", ""
        ):
            raise ValueError("Footer image text must contain at most 80 characters.")
        if panel.get("footer_content") == "icon" and not panel.get("footer_icon"):
            raise ValueError("Upload a footer icon first.")
        if panel.get("footer_icon") and len(panel["footer_icon"]) > 2_000_000:
            raise ValueError("Upload a smaller footer icon.")
        for kind in ("header", "footer"):
            if panel.get(kind + "_mode", "ky") not in {"ky", "custom", "none"}:
                raise ValueError("Choose a KY BOT design, a custom upload, or no artwork.")
            if panel.get(kind + "_finish", "dark_silver") not in {
                "dark_silver",
                "silver_neon",
                "gold",
                "red_iridescent",
            }:
                raise ValueError("Choose a supported KY BOT finish.")
            image = panel.get(kind + "_custom")
            if image is not None and (not isinstance(image, str) or len(image) > 2_000_000):
                raise ValueError("Upload a smaller panel image.")
            if panel.get(kind + "_mode") == "custom" and not image:
                raise ValueError(f"Upload your custom {kind} first.")
        if set(panel.get("overrides", {})) - config["defaults"].keys():
            raise ValueError("Unknown panel override.")
        if len(panel["types"]) > 25 or set(panel["types"]) - config["types"].keys():
            raise ValueError("Choose up to 25 existing ticket types for a panel.")
        if len(panel["title"]) > 120 or len(panel["description"]) > 1500:
            raise ValueError(
                "Keep the panel title under 120 and description under 1500 characters."
            )
        panel["color"] = str(panel["color"]).strip().removeprefix("#")
        try:
            if len(panel["color"]) != 6:
                raise ValueError
            int(panel["color"], 16)
        except ValueError:
            raise ValueError("Use a six-digit hex color.") from None
        if panel["image"] and not panel["image"].startswith("https://"):
            raise ValueError("Use an HTTPS image URL.")
    for panel in config["panels"].values():
        if panel.get("opening_panel") is not None:
            from .opening import validate_opening

            validate_opening(panel["opening_panel"])
    for kind in config["types"].values():
        for key in ("section_title", "button_label"):
            value = kind.get(key)
            if value is not None and (not value.strip() or len(value) > 80 or "\n" in value):
                raise ValueError("Section headings and button labels must contain 1–80 characters.")
        if (
            kind.get("heading_style", "bold") not in HEADING_STYLES
            or kind.get("description_style", "subtext") not in BODY_STYLES
        ):
            raise ValueError("Choose a supported section text style.")
        if len(kind["description"]) > 300:
            raise ValueError("Keep the topic description under 300 characters.")
        if kind.get("heading_finish") not in {
            None,
            "dark_silver",
            "silver_neon",
            "gold",
            "red_iridescent",
        }:
            raise ValueError("Choose a supported heading finish.")
        kind["heading_line_color"] = text_colour(kind.get("heading_line_color"))
        from ky_bot.design.typography import HEADING_LAYOUTS

        layout = kind.get("heading_line_layout")
        if layout is not None and layout not in HEADING_LAYOUTS:
            raise ValueError("Choose a valid topic lettering layout.")
        kind["saved_colors"] = validate_colors(kind.get("saved_colors", {}))
        color = kind.get("heading_color")
        if color is not None:
            color = text_colour(color).removeprefix("#")
            kind["heading_color"] = color
        if color is not None:
            try:
                if len(color) != 6:
                    raise ValueError
                int(color, 16)
            except ValueError:
                raise ValueError("Use a six-digit decorative text color.") from None
        if not kind["name"].strip() or len(kind["name"]) > 80:
            raise ValueError("Ticket type names must contain 1–80 characters.")
        if len(kind["questions"]) > 5 or any(
            not q.strip() or len(q) > 45 for q in kind["questions"]
        ):
            raise ValueError("Use up to five questions, each containing 1–45 characters.")
        if set(kind["overrides"]) - config["defaults"].keys():
            raise ValueError("Unknown ticket override.")
    settings = [config["defaults"]] + [
        config["defaults"] | kind["overrides"] for kind in config["types"].values()
    ]
    settings += [config["defaults"] | p.get("overrides", {}) for p in config["panels"].values()]
    settings += [
        config["defaults"] | panel.get("overrides", {}) | config["types"][key]["overrides"]
        for panel in config["panels"].values()
        for key in panel["types"]
    ]
    for item in settings:
        for key, low, high in (
            ("cooldown", 0, 86400),
            ("max_open", 1, 20),
            ("retention_days", 1, 3650),
            ("auto_close_hours", 0, 8760),
            ("reminder_hours", 0, 8760),
            ("escalation_hours", 0, 8760),
            ("support_start", 0, 23),
            ("support_end", 1, 24),
        ):
            if not isinstance(item[key], int) or not low <= item[key] <= high:
                raise ValueError(f"{key.replace('_', ' ').title()} must be {low}–{high}.")
        if item["support_start"] >= item["support_end"]:
            raise ValueError("Support hours must start before they end; 0–24 allows all day.")
        try:
            ZoneInfo(item["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Use a valid timezone such as America/New_York.") from None
        for key in (
            "log_channels",
            "transcript_channels",
            "support_roles",
            "manager_roles",
            "approver_roles",
            "log_viewer_roles",
            "allowed_roles",
            "blocked_roles",
        ):
            if key == "log_viewer_roles" and item[key] is None:
                continue
            if len(item[key]) > 10:
                raise ValueError("Select at most ten destinations or roles per setting.")
        if item["auto_close_hours"] and item["reminder_hours"] >= item["auto_close_hours"]:
            raise ValueError("The reminder must occur before automatic closure.")
        if len(item["saved_replies"]) > 25 or any(
            len(k) > 80 or not k or len(v) > 1500 or not v for k, v in item["saved_replies"].items()
        ):
            raise ValueError(
                "Use up to 25 saved replies, each with a short name and 1–1500 characters."
            )


class Store(Connection):
    @classmethod
    async def open(cls, path, database_url=None):
        # Reuse the established SQLite/Postgres connection and transaction adapter.
        store = await super().open(path, database_url)
        try:
            async with store.transaction(0):
                for sql in SCHEMA:
                    await store.execute(sql)
        except BaseException:
            await store.close()
            raise
        return store

    async def _config(self, guild):
        row = await self.execute(
            "SELECT revision,data FROM ticket_settings WHERE guild=?", (guild,)
        )
        if not row:
            return None, defaults()
        config = json.loads(row[1])
        config["defaults"] = defaults()["defaults"] | config["defaults"]
        return row[0], config

    async def configure(self, guild, expected, config):
        validate(config)
        async with self.transaction(guild):
            revision, _ = await self._config(guild)
            if revision != expected:
                raise ValueError("Settings changed. Refresh this menu before saving again.")
            revision = uuid.uuid4().hex
            await self.execute(
                "INSERT INTO ticket_settings(guild,revision,data) VALUES (?,?,?) "
                "ON CONFLICT(guild) DO UPDATE SET revision=excluded.revision,data=excluded.data",
                (guild, revision, json.dumps(config)),
            )
        return revision

    async def all_configs(self):
        async with self.lock:
            rows = await self.execute("SELECT guild,data FROM ticket_settings", many=True)
        return [(guild, json.loads(data)) for guild, data in rows]

    def decode(self, row):
        return (
            dict(
                id=row[0],
                guild=row[1],
                owner=row[2],
                channel=row[3],
                state=row[4],
                created=row[5],
                **json.loads(row[6]),
            )
            if row
            else None
        )

    async def get(self, token):
        async with self.lock:
            return self.decode(await self.execute("SELECT * FROM tickets WHERE id=?", (token,)))

    async def listed(self, guild=None):
        async with self.lock:
            rows = await self.execute(
                "SELECT * FROM tickets" + (" WHERE guild=?" if guild else ""),
                (guild,) if guild else (),
                many=True,
            )
        return [self.decode(row) for row in rows]

    async def by_channel(self, guild, channel):
        async with self.lock:
            row = await self.execute(
                "SELECT * FROM tickets WHERE guild=? AND channel=?", (guild, channel)
            )
        return self.decode(row)

    async def reserve(
        self,
        guild,
        owner,
        panel_id,
        type_id,
        answers,
        *,
        now=None,
        expected_config=None,
        owner_username=None,
    ):
        now = time.time() if now is None else now
        async with self.transaction(guild):
            _, config = await self._config(guild)
            if expected_config is not None and config != expected_config:
                raise ValueError("Ticket settings changed. Reopen the panel and try again.")
            settings = effective(config, type_id, panel_id)
            panel = config["panels"].get(panel_id)
            if (
                not config["enabled"]
                or not panel
                or not panel["enabled"]
                or type_id not in panel["types"]
            ):
                raise ValueError("This ticket panel is disabled. Please use a current panel.")
            rows = await self.execute(
                "SELECT state,created FROM tickets WHERE guild=? AND owner=?",
                (guild, owner),
                many=True,
            )
            if (
                sum(
                    state
                    in {
                        "creating",
                        "pending_approval",
                        "open",
                        "waiting_user",
                        "waiting_staff",
                    }
                    for state, _ in rows
                )
                >= settings["max_open"]
            ):
                raise ValueError(
                    "You have reached the active ticket limit. Finish an existing ticket first."
                )
            if any(
                state != "failed" and now - created < settings["cooldown"]
                for state, created in rows
            ):
                raise ValueError("Please wait before opening another ticket.")
            row = await self.execute(
                "SELECT last_number FROM ticket_numbers WHERE guild=?", (guild,)
            )
            number = row[0] + 1 if row else 1
            await self.execute(
                "INSERT INTO ticket_numbers(guild,last_number) VALUES (?,?) "
                "ON CONFLICT(guild) DO UPDATE SET last_number=excluded.last_number",
                (guild, number),
            )
            member_row = await self.execute(
                "SELECT last_number FROM ticket_member_numbers WHERE guild=? AND owner=?",
                (guild, owner),
            )
            # Include tickets created before per-member numbering was introduced.
            member_number = (member_row[0] if member_row else len(rows)) + 1
            await self.execute(
                "INSERT INTO ticket_member_numbers(guild,owner,last_number) VALUES (?,?,?) "
                "ON CONFLICT(guild,owner) DO UPDATE SET last_number=excluded.last_number",
                (guild, owner, member_number),
            )
            token = uuid.uuid4().hex
            data = dict(
                number=number,
                member_number=member_number,
                owner_username=owner_username,
                thread_mode=True,
                panel=panel_id,
                type=type_id,
                type_name=config["types"][type_id]["name"],
                settings=settings,
                answers=answers,
                claimed=0,
                priority="Normal",
                guests=[],
                intro_sent=False,
                notes=[],
                first_response=0,
                last_activity=now,
                waiting_since=now,
                reminded=False,
                escalated=False,
                paused=False,
                closed_at=0,
                reason="",
                rating=0,
            )
            await self.execute(
                "INSERT INTO tickets VALUES (?,?,?,?,?,?,?)",
                (token, guild, owner, 0, "creating", now, json.dumps(data)),
            )
        return await self.get(token)

    async def reserve_verification(self, guild, owner, config, *, username="", now=None):
        """Reserve one onboarding thread, independently of ordinary support panels."""
        now = time.time() if now is None else now
        async with self.transaction(guild):
            existing = self.decode(
                await self.execute(
                    "SELECT t.* FROM tickets t JOIN verification_active a ON t.id=a.ticket "
                    "WHERE a.guild=? AND a.owner=?",
                    (guild, owner),
                )
            )
            if (
                existing
                and existing["state"] not in {"failed", "deleted"}
                and not existing.get("thread_archived_at")
            ):
                return existing, False
            if not config["enabled"]:
                raise ValueError("Verification is not enabled in this server.")
            await self.execute(
                "DELETE FROM verification_active WHERE guild=? AND owner=?", (guild, owner)
            )
            row = await self.execute(
                "SELECT last_number FROM ticket_numbers WHERE guild=?", (guild,)
            )
            number = (row[0] if row else 0) + 1
            await self.execute(
                "INSERT INTO ticket_numbers VALUES (?,?) ON CONFLICT(guild) "
                "DO UPDATE SET last_number=excluded.last_number",
                (guild, number),
            )
            row = await self.execute(
                "SELECT last_number FROM ticket_member_numbers WHERE guild=? AND owner=?",
                (guild, owner),
            )
            member_number = (row[0] if row else 0) + 1
            await self.execute(
                "INSERT INTO ticket_member_numbers VALUES (?,?,?) ON CONFLICT "
                "(guild,owner) DO UPDATE SET last_number=excluded.last_number",
                (guild, owner, member_number),
            )
            settings = defaults()["defaults"] | dict(
                support_roles=config["staff_roles"],
                manager_roles=config["staff_roles"],
                approver_roles=config["staff_roles"],
                thread_parent=config["channel"],
                user_close=False,
                feedback=False,
                dm_transcript=False,
                log_channels=[],
                transcript_channels=[],
                reminder_hours=0,
                auto_close_hours=0,
                saved_replies=copy.deepcopy(config.get("saved_replies", {})),
            )
            snapshot = {
                key: copy.deepcopy(config[key])
                for key in (
                    "entry_role",
                    "verified_role",
                    "staff_roles",
                    "require_rules",
                    "channel",
                    "log_enabled",
                    "log_channel",
                    "reminder_hours",
                    "panel",
                    "panel_channel",
                    "landing_channel",
                )
            }
            snapshot["questions"] = copy.deepcopy(config.get("questions", []))
            token = uuid.uuid4().hex
            data = dict(
                number=number,
                member_number=member_number,
                owner_username=username,
                thread_mode=True,
                panel="verification",
                type="verification",
                type_name="Verification",
                settings=settings,
                answers=[],
                claimed=0,
                priority="Normal",
                guests=[],
                intro_sent=False,
                notes=[],
                first_response=0,
                last_activity=now,
                waiting_since=now,
                reminded=False,
                escalated=False,
                paused=False,
                closed_at=0,
                reason="",
                rating=0,
                verification=dict(
                    config=snapshot,
                    stage="rules" if config["require_rules"] else "ready",
                    acknowledged=False,
                    member_activity=0,
                    outcome="",
                    archive_at=0,
                    reminder_message=0,
                    decision_message=0,
                    log_message=0,
                    dm_status="",
                    retry_at=0,
                ),
            )
            await self.execute(
                "INSERT INTO tickets VALUES (?,?,?,?,?,?,?)",
                (token, guild, owner, 0, "creating", now, json.dumps(data)),
            )
            await self.execute(
                "INSERT INTO verification_active VALUES (?,?,?)", (guild, owner, token)
            )
            return dict(
                id=token, guild=guild, owner=owner, channel=0, state="creating", created=now, **data
            ), True

    async def release_verification(self, ticket):
        async with self.transaction(ticket["guild"]):
            await self.execute(
                "DELETE FROM verification_active WHERE guild=? AND owner=? AND ticket=?",
                (ticket["guild"], ticket["owner"], ticket["id"]),
            )

    async def update(self, ticket, **changes):
        async with self.transaction(ticket["guild"]):
            current = self.decode(
                await self.execute("SELECT * FROM tickets WHERE id=?", (ticket["id"],))
            )
            if current is None:
                raise ValueError("This ticket is unavailable.")
            current.update(changes)
            data = {
                k: v
                for k, v in current.items()
                if k not in {"id", "guild", "owner", "channel", "state", "created"}
            }
            await self.execute(
                "UPDATE tickets SET channel=?,state=?,data=? WHERE id=?",
                (current["channel"], current["state"], json.dumps(data), current["id"]),
            )
        return current

    async def event(self, ticket, title, actor, detail="", *, archive=False):
        destinations = ticket["settings"]["transcript_channels" if archive else "log_channels"]
        async with self.transaction(ticket["guild"]):
            for channel in dict.fromkeys(destinations):
                await self.execute(
                    (
                        "INSERT INTO "
                        "ticket_events(id,ticket,destination,delivered,created,data) "
                        "VALUES (?,?,?,?,?,?)"
                    ),
                    (
                        uuid.uuid4().hex,
                        ticket["id"],
                        channel,
                        0,
                        time.time(),
                        json.dumps(
                            dict(
                                title=title,
                                actor=actor,
                                detail=detail[:1500],
                                archive=archive,
                            )
                        ),
                    ),
                )

    async def events(self, ticket=None):
        async with self.lock:
            if ticket:
                return await self.execute(
                    (
                        "SELECT id,ticket,destination,data FROM ticket_events WHERE "
                        "delivered=0 AND ticket=?"
                    ),
                    (ticket,),
                    many=True,
                )
            return await self.execute(
                (
                    "SELECT id,ticket,destination,data FROM ticket_events WHERE "
                    "delivered=0 AND retry_at<=? ORDER BY retry_at,created LIMIT 100"
                ),
                (time.time(),),
                many=True,
            )

    async def retry(self, event):
        async with self.lock:
            await self.execute(
                "UPDATE ticket_events SET retry_at=? WHERE id=?",
                (time.time() + 60, event),
            )

    async def delivered(self, event):
        async with self.lock:
            await self.execute("UPDATE ticket_events SET delivered=1 WHERE id=?", (event,))

    async def pending_archives(self, ticket):
        async with self.lock:
            rows = await self.execute(
                "SELECT data FROM ticket_events WHERE ticket=? AND delivered=0",
                (ticket,),
                many=True,
            )
        return any(json.loads(row[0])["archive"] for row in rows)

    async def archive(self, ticket, body=None):
        async with self.lock:
            if body is not None:
                await self.execute(
                    (
                        "INSERT INTO ticket_archives VALUES (?,?,?,?) ON CONFLICT(id) DO "
                        "UPDATE SET created=excluded.created,body=excluded.body"
                    ),
                    (ticket["id"], ticket["guild"], time.time(), body),
                )
            row = await self.execute("SELECT body FROM ticket_archives WHERE id=?", (ticket["id"],))
        return row[0] if row else None

    async def prune(self, guild, retention):
        cutoff = time.time() - retention * 86400
        async with self.transaction(guild):
            rows = await self.execute(
                "SELECT a.id,a.created,t.data,t.state FROM ticket_archives a "
                "JOIN tickets t ON a.id=t.id WHERE a.guild=? "
                "AND a.id NOT IN (SELECT ticket FROM ticket_events WHERE delivered=0)",
                (guild,),
                many=True,
            )
            for token, created, raw, state in rows:
                data = json.loads(raw)
                if created >= time.time() - data["settings"]["retention_days"] * 86400:
                    continue
                await self.execute("DELETE FROM ticket_archives WHERE id=?", (token,))
                if state in {"closed", "deleted"}:
                    data.update(answers=[], notes=[], reason="")
                    await self.execute(
                        "UPDATE tickets SET data=? WHERE id=?",
                        (json.dumps(data), token),
                    )
            await self.execute(
                (
                    "DELETE FROM ticket_events WHERE delivered=1 AND created<? AND "
                    "ticket IN (SELECT id FROM tickets WHERE guild=?)"
                ),
                (cutoff, guild),
            )
