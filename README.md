# KY-BOT
KY BOT is a sophisticated, all-in-one Discord bot created around simplicity, versatility, and ease of use. From everyday essentials to more advanced functionality, every feature is designed to feel intuitive, cohesive, and effortlessly accessible. Powerful by nature. Simple by design.

## Foundation

### Welcome messages and server settings

Administrators can use `/settings` to open a private Command Center panel. The branded
**COMMAND CENTER** header appears at the top, with Welcome and Logging rows beneath it.
Each row has an inline **Manage** button beside its description. **Choose channel** opens
Discord's channel picker;
no channel IDs are needed. Each server saves its own configuration across restarts.

In **Welcome**, choose a channel to enable messages on member joins. Use **Edit welcome message**
to customize the text with `{member}` (new member mention) and `{server}` (server name).
Only the joining member can be pinged; role and everyone mentions are suppressed.
**Disable welcomes** stops messages and keeps the custom text for later.
Welcome cards are a single image with the member's avatar and name, server name,
custom greeting, and a small KY BOT badge. **Welcome → Design** lets administrators
upload a server-specific background, edit the title, accent color and background darkening,
restore the default artwork, and preview privately. Still images up to 8 MB are supported.
Backgrounds and appearance settings persist in the server settings database.
The bot needs View Channel, Send Messages, Embed Links, and Attach Files in the selected channel,
and Server Members Intent must be enabled in the Discord Developer Portal.
Restart the bot to load these changes; the existing `/settings` command needs no new registration.
The upload menu requires discord.py 2.7 or later; install the updated project dependencies.
The panel uses Discord Components V2. The title artwork
is packaged with the bot, so hosting it does not require fonts. Regenerate just this header with
`python design/tools/build_command_center_header.py` when the licensed local VONCA fonts are available.
Dynamic welcome text uses those local fonts when available, with a built-in fallback on other hosts.

A slash-command-first discord.py application with modular cogs, private Discord UI menus,
validated environment configuration, rotating logs, safe error responses, and async resource cleanup.

Available features include the private Help Center and Command Center, welcome cards,
server activity logging, checklists, Ask to DM/FR, custom embeds with sticky delivery,
emoji/sticker copying, leveling and rewards, moderation, autodelete, autothreading,
autoreactions, and branded header/footer design. See `/help` for command-specific access
and usage. Games remain planned.

### Member moderation

Use `/kick member reason`, `/ban member reason`, or `/timeout member duration reason`.
Reasons are optional. Each action opens a private review; confirm to apply or cancel to
leave the member unchanged. Server administrators can also open
**Command Center → Moderation** for member pickers and action details.

Kick requires **Kick Members**, ban requires **Ban Members**, and timeout requires
**Moderate Members**, for both the moderator and KY BOT. Both highest roles must be above
the target (the server owner bypasses only the moderator role comparison). Self, bot and
server-owner targets are protected. Permissions and hierarchy are fetched again on confirmation.
Kicked members can rejoin with a valid invite; banned members cannot rejoin until unbanned.
Kicks and bans keep existing messages. The moderator and optional reason appear in Discord’s
audit log. Timeouts accept `30m`, `2h`, `3d 12h`, or `1 hour 30 minutes`, up to 28 days;
bots and Administrator members cannot be timed out. A new timeout replaces the current one.

After deploying a new slash command, use the configured command-sync process and restart
the bot so `/kick` is registered in the intended server or global scope.

### Level-up message formatting

Open **Command Center → Leveling → Level-Up Messages → Edit formatting** to edit the
heading, announcement message, card height (300–420), heading size (40–80), and username
size (60–110). Announcements support `{mention}`, `{name}`, and `{level}`; automatic
mentions are suppressed. Settings persist per server. **Preview** privately renders a
level 1 card using the current settings. The compact default uses a lotus between the
heading and level, plus a larger iridescent silver username.

## First launch on Windows

1. Install Python 3.11 or newer from [python.org](https://www.python.org/downloads/).
   Enable its PATH option if offered, then open a new PowerShell window.
2. Open PowerShell **in this project folder** (the folder containing `pyproject.toml`).
3. Create an isolated environment and install the project:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e ".[dev]"
   Copy-Item .env.example .env
   notepad .env
   ```

   Skip the copy if `.env` already exists. Activation is unnecessary.
   If using the environment already prepared in this workspace, skip environment creation and installation.

4. In `.env`, set `DISCORD_TOKEN` to the **bot token** from the Developer Portal's Bot page.
   Use neither the application ID nor the client secret. Never send the token in chat or commit it.
   Set `COMMAND_SYNC=guild` and `DEV_GUILD_ID` to your test server ID. To copy the server ID,
   enable Discord's Developer Mode, then right-click the server and choose Copy Server ID.
5. In the [Discord Developer Portal](https://discord.com/developers/applications), enable
   **Server Members Intent** and **Message Content Intent**, and leave **Presence Intent off**.
   The code matches these settings. Guild/message events are enabled; other optional event
   groups and startup member caching are disabled until a feature needs them.
6. Install the bot in your server using a Guild Install link with the `bot` and
   `applications.commands` scopes. For the foundation, select View Channels, Send Messages,
   and Embed Links. You need permission to manage the server to install it.
   Administrator is unnecessary. Add feature-specific permissions when those features exist.
7. Start the bot:

   ```powershell
   .\.venv\Scripts\python.exe -m ky_bot
   ```

8. Wait for `KY BOT online`, then try `/help` and `/ping` in the test server.
   The menu is visible only to you and its controls expire after three minutes of inactivity.
   After the successful first sync, set `COMMAND_SYNC=none` for subsequent starts.
   Stop with Ctrl+C. The bot is online only while this process runs.

On macOS/Linux, use `python3 -m venv .venv`, `.venv/bin/python` in place of the Windows
executable, and `cp .env.example .env` for the initial configuration copy.

## Configuration and command registration

Run from the project folder: `.env` and relative log paths resolve from the working directory.
Real environment variables override `.env`, so production hosts can inject secrets directly.

| Variable | Purpose | Default |
| --- | --- | --- |
| `DISCORD_TOKEN` | Required bot token, excluded from settings repr and redacted from logs | None |
| `COMMAND_SYNC` | `none`, `guild` (test server), or `global` (all installations) | `none` |
| `DEV_GUILD_ID` | Positive server ID; required for guild sync | Empty |
| `LOG_LEVEL` | DEBUG, INFO, WARNING, ERROR, CRITICAL | INFO |
| `LOG_DIR` | Rotating UTF-8 log location | `logs` |
| `DATABASE_PATH` | SQLite settings file; parent folder created automatically | `data/ky-bot.sqlite3` |

Loading cogs registers commands locally; **sync publishes the command definitions to Discord**.
It happens once during setup, never on reconnect. Re-sync after changing command definitions.
Sync replaces this application's command set in the selected scope, so keep the complete
extension registry loaded and use a test server while developing.

For release, set `COMMAND_SYNC=global`, start once, then return to `none`.
Global command visibility may take time to update. Existing test-server registrations are
deliberately not deleted by global sync; they can shadow global versions in that server.
Keep that server for development. If later removing the test registrations, explicitly clear
and sync only that guild after checking the target ID; do not clear global commands.

## Project layout

```text
src/ky_bot/
  __main__.py       Startup, shutdown, and actionable startup failures
  config.py         Environment validation
  bot.py            Intents, resource lifecycle, extension registry, command sync
  errors.py         Central slash-command and component error responses
  logging_setup.py  Console and rotating file logs with token redaction
  cogs/core.py      /help and /ping
  views/           Reusable owner-checked menus and component error handling
  services/        Domain services and future games
  database/        Async SQLite settings repository and schema migration
```

Add one cog extension per feature, expose `async def setup(bot)`, and list its import path in
`EXTENSIONS` in `bot.py`. Required extension failures stop startup rather than silently leaving
part of the bot unavailable. Keep slash-command callbacks thin: validate permissions and input,
call a service, and return a response. Use cog listeners for message-based automation; prefix
commands are intentionally disabled. Centralize command errors in `errors.py` so local error
handlers do not send duplicate responses. Defer interactions before long-running work.

Moderation/admin commands enforce both user and bot permissions at execution time;
UI visibility is not authorization. Use permission decorators and check role hierarchy and target
constraints in the service. Recheck authorization in components that perform privileged actions.
Scheduled autodelete/autothreading jobs should be cancellable, rate-limit-aware, and restarted
from persisted server settings; stop owned background tasks in cog unload hooks.

The async SQLite repository opens before extensions load and closes with the bot, including
on startup failure. Schema v1 is created automatically; a database from a newer schema version
is rejected. Single-statement updates commit atomically and settings are scoped by guild ID.
Future multi-statement operations must use serialized transactions; migrate schemas explicitly.
Enabled member events do not imply a complete cached member list: fetch members as needed.

## Server settings

Restart once with `COMMAND_SYNC=guild` (and your test server ID) to register `/settings`, then
return to `none`. Administrators can open the private menu to choose, clear, or refresh a log
channel. Selections save immediately and survive restarts. Both the slash command and every
component interaction enforce Administrator permission; only the menu opener may use its controls.
The bot must be able to view the chosen text channel, send messages, and embed links.
**Logging is not implemented yet**; choosing a channel prepares configuration for that module.

Only server IDs and selected channel IDs are saved. Opening a menu does not create a database
row. Clear log channel removes that server's row in schema v1. The database is Git-ignored.
Run one bot process per database. Stop the bot before copying the database for a backup or
moving it. For this OneDrive checkout, pause syncing while the bot runs or set `DATABASE_PATH`
to a file outside OneDrive; do not share a live SQLite database between computers.

To check persistence, set a channel, restart, and reopen `/settings`. Also test a non-admin
account, removal of admin permission while a menu is open, a channel the bot cannot access,
and a second server. Refresh reloads current saved values; unavailable saved channels are labeled.

## Custom footer frameworks

`/footer` creates a private PNG download using your uploaded background and a fixed centered
KY BOT botanical icon. Choose dark silver, gold, or silver neon. The canvas is 2176 × 320.
The background fills the rectangular image with subtle corners. You can adjust crop, darkening
and icon size. Optional custom slogans and left/right logos use the alternate slogan layout.

Upload still PNG, JPEG or WebP images up to 8 MB, 16 megapixels and 8192 pixels per side.
Custom icons need transparency. Images are processed in memory; exports do not automatically
change existing messages. Custom slogans need the owner's licensed VONCA font on the host.

The floral library and transparent templates are in `design/assets/branding/footers/standardized/`
and `design/assets/branding/footers/frameworks/`. Place your background beneath a transparent template
to keep the fixed centered KY BOT icon. Matching frame layers are optional. The ZIP downloads
include the updated artwork and manifests. The old photographic collection has been retired.

## Checks

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m ruff format --check .
```

A live smoke test requires
your application token and installation in a test server. Check `/help`, each category, Close menu,
timeout, `/ping`, restart with sync disabled, and confirm the token does not appear in logs.

## Troubleshooting

- **Missing token:** edit `.env` in the folder you run from. If a process environment variable
  already defines the token, it overrides the file.
- **Invalid token:** copy the bot token locally again; reset it in the Portal if exposed.
- **Privileged intent failure / close code 4014:** align Portal toggles with the intents above.
- **Slash commands absent:** use guild sync with the correct server ID; confirm the app is installed
  with `applications.commands` and the channel allows application commands. Check the log for sync errors.
- **Missing Access during sync:** confirm this bot is installed in the configured test server.
- **Expired controls:** run `/help` again. Menus are session-local and do not survive a restart.
- **Python not found:** install Python, reopen PowerShell, and check `py --version`.

`.env`, logs, environments, caches, and local databases are ignored by Git. Logs contain diagnostics
and IDs; restrict access and retention when hosting. Do not put message content, credentials, or full interaction payloads in diagnostic logs. Review the existing [Privacy Policy](Privacy-Policy.md)
and [Terms of Service](Terms-of-Service.md) as data-handling features are implemented.

Implementation references: [discord.py commands API](https://discordpy.readthedocs.io/en/stable/ext/commands/api.html),
[interactions and UI API](https://discordpy.readthedocs.io/en/stable/interactions/api.html), and
[gateway intents](https://discordpy.readthedocs.io/en/stable/intents.html).

## Railway deployment

The included Dockerfile installs the bot and its runtime artwork and starts it with
`python -m ky_bot`. Push it to GitHub to use it on Railway. The Docker build excludes
local secrets, databases, logs, development environments, and source artwork.

Use the Dockerfile builder. Clear any custom build or start command overrides
so Railway uses the Dockerfile startup command.

Attach a persistent volume at `/data`, then set these service variables:

| Variable | Value |
| --- | --- |
| `DISCORD_TOKEN` | Enter your bot token privately in Railway |
| `DATABASE_PATH` | `/data/ky-bot.sqlite3` |
| `LOG_DIR` | `/data/logs` |
| `COMMAND_SYNC` | `none` when commands are already registered |

Keep one replica, Serverless disabled, and restart policy On Failure. For a
bot-only service, leave the HTTP healthcheck and public domain unset.
Stop any local bot instance before deploying, and look for `KY BOT online` in
Railway logs. Verify `/ping`, `/help`, `/settings`, and `/footer` in Discord.
If commands need registering, use `guild` with `DEV_GUILD_ID` for testing, or
`global` for release; switch back to `none` after a successful sync.

The volume preserves settings across deployments. Existing local settings are not
uploaded automatically. To migrate them, stop the bot and transfer its SQLite
file before the hosted bot starts. Back up any existing destination database first.
Custom slogans require your licensed font on the volume and `FOOTER_FONT_PATH`
set to its Linux path, such as `/data/fonts/Vonca.otf`.

Railway references: [Dockerfiles](https://docs.railway.com/builds/dockerfiles),
[variables](https://docs.railway.com/variables), and
[volumes](https://docs.railway.com/volumes).

### KY BOT dashboard

To enable the command guide with Discord sign-in, add a public domain in the
existing KY BOT service's networking settings, then set these service variables.

| Variable | Value |
| --- | --- |
| `KY_DASHBOARD_ORIGIN` | The service's public HTTPS origin with no path or trailing slash |
| `KY_DASHBOARD_CLIENT_ID` | The KY BOT Discord application's ID |
| `KY_DASHBOARD_CLIENT_SECRET` | The same application's OAuth2 client secret |

In the Discord Developer Portal, register the origin followed by
`/dashboard/auth/callback` under **OAuth2 → Redirects**. After deploying, open
`/dashboard/` on that origin. The HTTP listener uses Railway's `PORT` or
`8080` when the variable is absent. The guide requests only the Discord
`identify` scope. Its sessions expire after one hour or on restart.

The website root redirects to `/dashboard/`. The Main Menu, Command Guide, and
Help Center are public. Before login, the header shows **Log in to manage your server**
in the server-picker position. After login, administrators can choose their servers
from the dropdown. Server configuration and developer tools still require authorization.

## KY BOT typography

VONCA is the standard for all designed visual text. Use Bold for display titles, Medium for
headings, Regular for body and labels, and Light for POWERFUL BY NATURE. SIMPLE BY DESIGN.
The shared graphic renderer is `ky_bot.design.typography`; font roles and tracking live there.
See [the typography reference](design/assets/branding/typography/KY-BOT-Typography-Reference.md)
and [style tokens](design/assets/branding/typography/KY-BOT-Typography-Tokens.json) for the complete hierarchy.

Licensed local fonts are ignored by Git and excluded from the Docker build. For hosted custom
slogans, install your private font on the persistent volume and point `KY_BOT_FONT_DIR` at
that directory, or set `FOOTER_FONT_PATH` to `/data/fonts/Vonca-Light.otf`.
Discord controls fonts in native embed text and buttons; exact VONCA applies to rendered graphics.
Approved artwork builders use the same shared VONCA typography renderer.

## Menu and embed headers

The approved collection uses illustrated KY BOT flowers on matte charcoal in **dark silver**,
**gold**, and **silver neon**. All three have matching headers and short centered-icon footers.
Flower shapes retain their proportions across standard and compact sizes. The Command Center
uses silver neon, a small corner badge and readable centered COMMAND CENTER lettering.

`/header` accepts your own still PNG, JPEG or WebP background and keeps the KY BOT name and
icon fixed in the top-left corner. Choose the finish, add an optional VONCA title, adjust
crop/darkening, and select `height` from 240–800 pixels (default 520; try 280 for compact).
Width stays at 1600 pixels. A thin matching outline is optional; borderless is the default.
Titles have subdued color with two fine rules. Dark silver uses a soft charcoal badge plate with a pale silver name and icon.

Transparent header templates and separate brand/frame layers are in
`design/assets/branding/headers/templates/` and `design/assets/branding/headers/layers/`. Put your own image
underneath the transparent template; the badge remains in place. Use `ky_header_templates.zip`
for all finishes and sizes. The final floral presets are in `design/assets/branding/headers/designs/`.
Runtime artwork is bundled into the Python package and Docker image. No licensed font files
are committed or bundled. Blank headers work without fonts; custom titles require the owner's
licensed VONCA Bold in `KY_BOT_FONT_DIR`.

`ky_bot.design.headers.design_file(style, framed=False, compact=True)` returns a compact
preset for one of `dark_silver`, `gold`, or `silver_neon`. `render_header` handles uploads and
custom sizes. Exports are private downloads and do not change existing bot messages.

To rebuild the approved collection locally with the licensed fonts available, run:

```powershell
python design/tools/build_rectangular_footers.py
python design/tools/build_headers.py
python design/tools/build_command_center_header.py
```

The old presets and their historical builders were removed from the active collection.
Unused drafts, retired archives, and duplicate runtime exports have been removed. Restart or redeploy the bot
for new artwork. Sync slash commands once if command options or descriptions changed, then
return `COMMAND_SYNC` to `none`.


## Server activity logging

Open `/settings` and choose Server Activity. Set Server Events for message, role and
moderation logs, and Members & Invites for joins and departures with inviter details. Each
destination is independent: clearing one disables only that stream. Members & Invites
starts disabled and never falls back to the existing server-event destination. Its compact
cards use decorative titles, key details and a member avatar when available. The bot logs message edits, single/bulk deletions,
member joins/leaves, member role assignments/removals, role creation/update/deletion,
and bans/unbans. Invite creation/deletion updates internal tracking without posting cards.
Member-join logs include the inferred inviter
when exactly one known invite increases by one use. Invite codes are not displayed. Attribution requires
Manage Server permission and a baseline collected while the bot is online. Concurrent joins,
expired/single-use or vanity links, and unavailable invite data may show Unknown; the bot
does not guess. Reconnects establish a fresh baseline. The captured inviter ID is stored
per server and member, survives restarts, and appears on the member-left card. An unknown
rejoin replaces any previous inviter. Member and inviter fields use silent clickable mentions
with User ID labels; no invite codes or inference qualifiers appear in cards.

The destination requires View Channel, Send Messages, and Embed Links. Discord's
Server Members and Message Content privileged intents must be enabled in the Developer
Portal. Invite gateway events additionally require Manage Channels permission.
Members are cached to compare role assignments; recent messages use discord.py's bounded
1,000-message memory cache. Deleted/previous text that was never cached, was evicted,
or predates a restart is marked unavailable. No message archive is stored in SQLite.
Log posts remain in Discord until server moderators delete them. Events in the log channel
are excluded to prevent logging its own messages. The bot never pings people through logs.


## Project folders

- `design/`: editable branding assets, header/footer templates, profile images and artwork builders.
- `admin-functions/`: admin maintenance tools and an index of server configuration features.
- `src/ky_bot/design/`: installed design commands, renderers and runtime images.
- `src/ky_bot/admin_functions/`: settings menus, validation, persistence, welcomes and event logs.
- `src/ky_bot/cogs/` and `src/ky_bot/views/`: general help/ping commands and shared UI.

Private licensed fonts now live at `design/assets/branding/fonts/private/`; they remain
excluded from Git. Railway's persistent `/data/fonts` installation is unchanged.


### Checklists

Use `/create checklist` in the server text channel where the board should live.
Choose `checklist_log: Yes` to open a private log-channel picker, or `No` to create
without checklist logs. Setup creates nothing until the required selection is complete.
The compact gold header and footer are default; customize the VONCA title, finish,
header height, header/footer backgrounds, footer icon or text, and authorized role.

Each task has an inline Manage button. Category headings match SERVER SETTINGS in
VONCA, size and spacing, with italic open-task counts and pastel priority circles.
Task completion/reopening, editing, priorities, category management, manual order,
priority sorting, pagination, private discussion threads and completion history are
preserved. Updating setup preserves tasks. See [checklist setup](design/checklists/README.md).

After deploying, run command sync once to register `/create checklist`, then return
COMMAND_SYNC to none. No checklist is created automatically.


## Shared PostgreSQL storage

`DATABASE_URL` selects PostgreSQL for server settings, welcome artwork, checklists,
category ordering, discussion IDs and completion history. If it is unset, the bot
continues using SQLite. An invalid/unreachable PostgreSQL destination does not
silently fall back to an empty SQLite database.

### Railway setup and migration

1. Push this version yourself and deploy it with `DATABASE_URL` still unset.
   This keeps the live bot on its existing SQLite data while installing the driver.
2. Add a PostgreSQL service to the same Railway project. Keep the current bot
   volume: it still holds the licensed fonts and the original SQLite files.
3. For the maintenance window, temporarily set the bot service Start Command to
   `sleep infinity` and redeploy. This keeps the volume accessible without running
   the Discord bot. Back up `/data/ky-bot.sqlite3` and `/data/ky-checklists.sqlite3` using SQLite's
   backup facility. Pause checklist/settings changes during the final copy, then
   stop the bot process before importing. Do not migrate stale local test files.
4. Open a Railway SSH shell in that maintenance deployment. Run the migration
   from a maintenance process that has the current bot volume
   mounted and the new database reachable. Set `MIGRATION_DATABASE_URL` in that
   process to the PostgreSQL destination (not in source code). First preview:

   ```sh
   python -m ky_bot.storage.migrate --settings /data/ky-bot.sqlite3 --checklists /data/ky-checklists.sqlite3
   ```

   Then run the same command with `--apply`. Use actual source paths if your
   `DATABASE_PATH` differs. The tool leaves source files unchanged, refuses a
   populated destination, preserves IDs/artwork/history, verifies record counts,
   restores ID sequences and imports all records in one transaction. Do not run
   this automatically on every deployment. For a fresh installation with no
   existing data, skip importing and start with the new empty database.
5. After the import succeeds, add the PostgreSQL service's `DATABASE_URL` as a
   reference variable on the bot service, restore its Start Command to
   `python -m ky_bot`, then start/redeploy the bot. The old
   `DATABASE_PATH` remains the SQLite fallback path, not the PostgreSQL location.
6. A future web backend uses a reference to the same database. Keep one running
   Discord bot worker; the web process accesses storage without starting KYBot.

Railway documentation: [PostgreSQL](https://docs.railway.com/databases/postgresql)
and [reference variables](https://docs.railway.com/variables).

### Access from a web backend

Use `open_settings(path, database_url=url)` for async server settings and
`PostgresChecklistStore(url)` for checklist storage. `ServerChecklistData` wraps
checklist reads/edits/completion with a required server scope. The web app must
first authenticate with Discord and verify membership plus admin/authorized-role
permissions; never trust a server ID or actor ID supplied by the browser.

```python
import asyncio
from ky_bot.storage.postgres import PostgresChecklistStore
from ky_bot.storage.server_data import ServerChecklistData

store = PostgresChecklistStore(database_url)
server = ServerChecklistData(store, verified_guild_id)
# Checklist methods are synchronous; async web routes run them in a worker thread.
tasks = await asyncio.to_thread(server.tasks, verified_channel_id)
updated = await asyncio.to_thread(
    server.complete, verified_channel_id, task_id, verified_user_id, task_revision,
)
# Close store.db when the web service shuts down.
```

Checklist writes are transactionally serialized across processes and reject stale
revisions. Use repository methods rather than direct table writes, so task edits
mark the board for refresh and completions enter the normal checklist-log outbox.
The bot polls pending work every 15 seconds; a web change may appear after the
next poll. Render acknowledgements keep later changes pending instead of clearing
an update written while Discord was receiving the previous panel.

Settings are read from shared storage on demand. Both services need private
server-side database credentials; browser clients never receive them. Checklist
storage currently retains a synchronous API with bounded database timeouts; keep
bot and database on the same private network. PostgreSQL-backed tests require a
**disposable** `TEST_DATABASE_URL`; these tests truncate its KY BOT tables.

No web dashboard, Discord OAuth flow or HTTP API is included in this storage change.


## Branding controls

Standalone `/header` and `/footer` commands are retired. `/create checklist` no
longer exposes finish, header height/background or footer artwork controls; existing
boards retain their saved artwork. Shared menu branding will be managed through
`/settings` after the AutoDelete menu design is finished. The existing header/footer
renderers and delete-export context action remain available internally.


### Hidden context-menu styling

Use `InlineView` for hidden task/category/rule context menus and edit dialogs.
It supplies a card, inline button sections and a larger title with literal stars
and botanical symbols through `views.private_style`. New context-menu headings
can use `private_heading(title)` or an existing leading bold heading.
Main menu panels keep their colored VONCA heading images and use their existing
LayoutView composition; being ephemeral alone does not make a menu a context menu.
Discord native modal input forms keep their plain titles.


## AutoThread

`/autothread` opens a private server-admin menu with compact multicolor silver Command Center artwork,
inline action buttons and decorated hidden context titles. No channel is enrolled
on installation, startup, menu open, or preview. Configure a destination, choose
content and settings, then Preview & Save -> Save to enable future-post handling.
Saved Rules and Server Rules reopen existing configurations; Turn On / Off toggles
saved rules without creating new ones. Remove Rule requires a separate review and
leaves posts and threads intact. Returning preserves the draft; Cancel discards it.

Content includes text, picture/video/GIF uploads, Discord voice messages and
media/GIF links. Multiple selections are supported. Require Attachment accepts
uploaded pictures/videos. Media-only enforcement requires pictures/videos and
removes invalid parent-channel posts (including GIFs), with a 10-second warning.
Bots and thread replies are excluded; Ignore Webhooks defaults on. No external
media URL is fetched and no historical scan runs.

Public threads inherit channel access, add the original author when possible,
use the display name + "'s thread", and create one welcome per original post.
Welcome text supports {user}/{display_name}, explicit colors or category default,
Restore Default and a private preview. Inactivity options are 1 hour, 24 hours
(default), 3 days and 7 days. Explicit archiving only targets bot-owned tracked
threads whose original rule is still enabled; threads are never locked/deleted by
that timer. Delivery deduplication, bounded retries, stable welcome payloads and
warning cleanup survive restarts.

Manage Server permission is required. The bot needs View Channel, Read Message
History, Create Public Threads, Send Messages in Threads, Send Messages, Embed
Links and Manage Threads. Media-only enforcement also requires Manage Messages.
Configuration is checked again on save; panels are owner/server-bound and stale
rule edits are rejected. Run one active bot process per database.

PostgreSQL uses isolated autothread_* tables in DATABASE_URL. Startup creates the
new schema without enabling any rules or altering checklist records. Local SQLite
uses ky-autothread.sqlite3 beside DATABASE_PATH. The service lives in
src/ky_bot/admin_functions/autothread/. Do not repeat the earlier data migration.

## AutoReact

`/autoreact` opens a private Manage Server Command Center menu with multicolor silver artwork and inline controls. Choose channels, configure up to 20 ordered emojis, select content triggers and optional bot/webhook/thread-reply filters, then review and save. Opening the menu activates nothing. Existing paused rules stay paused on save. Rules can be paused, resumed or removed; removing a rule leaves existing reactions intact. The bot needs View Channel, Read Message History and Add Reactions in each destination. Only new messages are processed; delayed media embeds can qualify within five minutes. Delivery checkpoints and bounded retries survive restarts.

AutoReact uses the shared DATABASE_URL when configured, with isolated autoreact tables created automatically. Otherwise it uses ky-autoreact.sqlite3 beside the settings database. No migration rerun is needed for these new tables. The bundled Unicode emoji catalog and license are packaged with the bot.

## Shared embed design editor

Open `/settings` and choose EMBED DESIGN. Select one or more menu types, or an individual checklist, then edit the finish, header title and height, custom header/footer backgrounds, footer icon or VONCA text, and matching frame. The welcome image is edited separately in this same settings editor. All controls are inline. Preview uses the actual menu renderer and disabled example buttons; Apply design saves all selected drafts atomically for this server. Back to editing keeps the draft, and Cancel discards it. An outdated administrator draft cannot overwrite a newer saved design.

Saved designs persist in SQLite or the shared PostgreSQL database. Existing checklists refresh after approval; private menus use the updated design when reopened or refreshed. The editor never creates an automation rule or checklist. AutoDelete is available under /autodelete and selectable in this editor. Design controls are centralized here; the separate welcome Design button has been removed.

## AutoDelete

`/autodelete` opens the compact multicolor silver Command Center menu with inline controls. Choose destinations, configure message/media/thread content and bot-media overrides, choose an age from one minute to one year, then review and save. Saved rules can be edited, paused, resumed or removed. The separate one-time cleanup supports Within the past or Older than age windows, scan limits and explicit confirmation. Opening the command activates nothing. AutoDelete requires Manage Server, with View Channel, Read Message History, Manage Messages and/or Manage Threads checked for each operation. Original start boundaries protect earlier channel history.

Activity Logs is opt-in for enabled AutoDelete sources, with a separate destination and selectable event types. It retains no image/video contents or URLs, groups linked replies and member activity, and keeps posted logs until staff delete them; confirmed working copies are compacted. No VICE guild IDs or roles are seeded. Database storage uses shared PostgreSQL when DATABASE_URL is set, otherwise ky-autodelete.sqlite3. Global command sync must run after deploying this new extension; a deployment with COMMAND_SYNC=none will not register the command. Header/footer styles are edited solely in /settings > Embed Design.

General Settings in the /settings Command Center opens a directory for AutoDelete, AutoThread and AutoReact. Each inline Manage button navigates within the same Command Center panel. Back returns to General Settings; Close exits the Command Center. The General Settings panel uses the Command Center artwork and can be customized under Embed Design.

Automation headers use GENERAL SETTINGS | AUTODELETE, GENERAL SETTINGS | AUTOTHREAD, and GENERAL SETTINGS | AUTOREACT. They inherit the General Settings artwork and use the multicolor silver finish by default. Per-menu customizations remain available in Embed Design under settings-scoped profiles; existing custom images and dimensions are retained. Slash commands remain shortcuts to the same styled controls.

## Permanent Command Center

Run `/settings` and use the first **COMMAND CENTER CHANNEL** section to choose a
text channel. KY BOT posts one durable Command Center per server. Choosing the same
channel refreshes that panel; choosing a different channel moves it and removes the
previous post. Once a panel exists, `/settings` provides a link to it.

The posted menu stays available and returns to its landing view after ten minutes
without an accepted administrator interaction (checked every ten seconds). One
administrator uses the shared panel at a time; Home or the idle reset releases it.
All three automation menus use the same reset. Design editing opens a private draft
and returns the shared panel home. Stale controls from a reset cannot change it.

KY BOT needs View Channel, Send Messages, Embed Links, Attach Files and Read Message
History in the selected channel. The saved channel/message IDs are stored in the
shared settings database, and the bot restores the landing panel after a restart.
The new storage table is created automatically; no manual migration is needed.
Panel navigation and relocation are excluded from server message-event logs.


## Leveling

Open **LEVELING** on the `/settings` Command Center landing page. All settings and
member XP belong to one server; pausing a server keeps its progress and has no
effect on other servers. The menu uses inline controls, section dividers, and the
Command Center silver artwork. Customize its header/footer under **EMBED DESIGN >
Leveling**. Public menus use the existing ten-minute return-to-Home behavior.

Message XP starts enabled: 15-25 XP per eligible message, with a 60-second cooldown
per member. Administrators can change the range (1-1000 XP) and cooldown
(5-86400 seconds), or disable message earning independently. Bots, webhooks, system
messages, commands beginning with /, !, ?, or a KY BOT mention, short messages
without attachments, repeated text within five minutes, and checklist channels,
logs and discussion threads do not earn XP. Edits and old/replayed messages do not
award XP. Only a content digest is stored for repeat detection, never message text.

Voice XP is OFF by default. Administrators can enable it and set the amount
(1-1000 XP) and interval (30-86400 seconds); the initial values are 5 XP per minute.
At least two eligible, unmuted and undeafened humans must share a voice channel.
AFK channels and excluded channels/roles do not earn XP. Partial intervals reset
when participation or eligibility changes, settings change, or the bot disconnects
or restarts. A 15-second worker checks intervals; no offline time is backfilled.

Exclusions cover up to 25 channels and 25 roles. Excluding a channel also excludes
its threads. Message and voice awards recheck exclusions and the per-server pause
inside the XP transaction. Level thresholds are total XP = 50 * level * (level + 1):
level 1 needs 100, level 2 needs 300, and level 10 needs 5500. The leaderboard shows
10 members per page. XP is capped at level 10000.

Optional role rewards accumulate and are checked when a member next earns XP.
KY BOT needs Manage Roles and a role above each reward; managed, default, and
administrative roles cannot be rewards. Removing a reward does not remove existing
member roles. No role names appear in level-up announcements.

Choose an announcement channel to enable the wide silver welcome-style level-up
card, or clear it to stop announcements while retaining XP. The card has a thin
frame, member avatar/name, level, upper-left KY BOT brand, and upper-right UTC date.
Preview sends a private sample, without awarding XP or posting to the destination.
KY BOT needs View Channel, Send Messages, Embed Links and Attach Files there.
Announcements contain a clickable member mention without sending a notification.
Delivery failures are logged; XP stays saved, and missed announcements are not
replayed. Reward permission failures retry on the member's next eligible award.

Storage uses the existing DATABASE_URL PostgreSQL database when configured;
otherwise leveling tables share DATABASE_PATH with server settings. Tables are
created automatically. No manual data migration is needed. The SQLite import tool also includes leveling tables when present.
For an authenticated web backend, use `ky_bot.leveling.store.LevelStore` with the
same database URL and an authorized server ID. `config`, `configure`, `award`, and
`leaderboard` are async; configure requires the revision returned by config.
Transactions serialize per server across PostgreSQL processes, keeping cooldowns
and edits safe across bot/web connections. Web callers must enforce membership
and administrator permissions before accessing a server's data.


### Member XP adjustments

Administrators can use **Leveling > MEMBER XP > Manage**, choose a current human
member, and use the inline **Add XP**, **Remove XP**, or **Set level** controls.
The same actions are available as global, server-only slash commands:

- `/xp add member:Member amount:250`
- `/xp remove member:Member amount:100`
- `/xp level member:Member level:10`

Adding/removing uses the member's current total and updates their derived level.
Removal stops at zero; addition stops at the level-10000 XP cap. Setting a level
accepts 0-10000 and sets XP to that level's starting threshold (level 10 = 5500 XP),
replacing any partial progress. New members start with zero XP. Every correction
is limited to the current server, requires Administrator at runtime, and works
while XP earning is paused or the member is excluded from automatic earning.

Corrections preserve message/voice cooldowns and replay guards. Upward level
changes can grant configured role rewards; downward changes keep existing roles.
No public level-up card is posted for an admin correction. Slash confirmations are
private, with silent clickable member mentions. A shared database audit row stores
the actor, target, action, requested value and before/after XP; repeated delivery
of the same interaction cannot apply an adjustment twice. No new log channel is
created. The new audit table is created automatically in SQLite/PostgreSQL and is
included in the SQLite import when present.

After deploying this command addition, register `/xp` with a **global** command
sync (`COMMAND_SYNC=global`). Guild-only/test-server sync is not needed. This does
not change the server-scoped nature of XP: global commands operate on the server
where the administrator runs them.


## Ask to DM/FR

Open **Command Center ??? Ask to DM/FR ??? Manage**. Choose the member request channel
and a separate staff-only log channel, configure role permissions, publish the member panel,
then enable requests. No separate setup slash command is needed.

The dark silver **ASK TO DM/FR** panel uses KY BOT header/footer artwork and inline buttons.
Members select a person, DM/friend/roleplay request type, and optional private reason,
then confirm before anything is sent. Requesters can cancel unanswered requests;
recipients can accept, decline with an optional reason, or withdraw accepted permission.
Unanswered requests expire after 48 hours. This records consent; it does not send a friend
request or grant access automatically.

**Channel request visibility** controls public request cards, independently of staff logs.
Hidden requests still deliver privately and log normally. Switching to Hidden removes known
public cards on the next delivery cycle (normally within 20 seconds). It cannot erase a card
someone already saw. Private reasons never appear on public cards. Switching back to Shown
does not publish requests originally submitted privately. The member entry panel stays visible.

**Role permissions & restrictions** has separate allowed sender/recipient role lists and
blocked sender/recipient role lists (up to ten roles each). An empty allow list permits all
members; any matching blocked role overrides allowed roles, including for administrators.
Roles and current membership are rechecked before recording a request and on acceptance.
Cancellation and withdrawal remain available even if new requests are disabled.
Only server administrators can change settings, through the Command Center.

Both channels require View Channel, Send Messages, Embed Links, Attach Files and Read Message
History. The request channel additionally needs Create Private Threads, Send Messages in
Threads and Manage Threads. Configure the log channel as staff-only. DMs blocked by Discord
fall back to a private thread with only that member invited; staff with Manage Threads can
access it. Resolved fallback threads lock/archive after 24 hours. Do not use a public thread
as a substitute. Pending deliveries retry every 20 seconds without posting public failure notices.

Settings, confirmation drafts, requests, outcomes and delivery checkpoints persist in the
configured settings database (SQLite or DATABASE_URL PostgreSQL). Stable button IDs recover
after restart. Retried confirmations and competing decisions are transactional; a confirmed
draft cannot create two requests. Discord sends and database receipts cannot commit together,
so a crash immediately after a successful send may produce a repeated notification on retry.
Ten requests per member per server per hour limits spam. No VICE IDs, historical log rebuilds
or old channel cleanup jobs are imported.


## Create custom embeds

Open Command Center > Manage Embeds. Choose a saved embed to see explicit **Edit embed**
and **Delete embed** actions. The library also offers **Delete embed** directly;
choose the embed and confirm to remove its draft and published message.
Create a new saved draft or choose an existing
embed from the library. Editors opened from Command Center stay on that shared panel; previews are private to the administrator.

- Content: a private saved name, optional title, message and footer text.
- Images: upload an optional header and/or footer (8 MB per source image).
  Images are normalized to a static PNG, preserve their proportions and are saved
  in the database; sticky copies do not rely on expiring Discord attachment links.
- Color and formatting: choose a preset or six-digit hex highlight, use Discord
  Markdown directly, or append bold, italic, underlined, spoiler, heading, quote,
  monospace or special-lettering text using the formatter.
- Delivery: choose a server text channel. Sticky Off leaves the post in place;
  a count of 1 moves after every new message, and 2-10000 waits that many messages.
- Preview and Publish: preview without posting to the destination, then publish.
  Publishing updates the known message in place or moves it to a new channel.
  Draft changes do not affect the published message or its sticky copies until
  published. Role, user and everyone notifications are suppressed.

The bot needs View Channel, Send Messages, Embed Links, Attach Files and Read
Message History in the destination. Sticky moves remove the old copy. Failed
deletions remain queued across restarts; further copies wait until cleanup can
finish. Counts and published snapshots persist in the settings database, with
history recovery after downtime. KY BOT's own messages do not count toward a
sticky threshold, preventing its menus from endlessly moving each other.

Deleting an embed requires confirmation and removes its saved content and known
posted copies, without deleting the channel or anyone else's messages. If the
bot cannot access an old channel, removal remains queued and retries.
Discord sends and database commits cannot be atomic; a crash immediately after
a successful send but before its receipt is saved can leave an untracked copy.
No new slash-command sync is needed for this Command Center feature.

Existing menu appearance settings are under General Settings > Menu Appearance.


## Copy emojis and stickers

- `/steal set server`: save a destination per user, using autocomplete or a server ID.
- `/steal emoji source name`: paste multiple custom emojis, a message link, an emoji
  ID or a Discord asset link. The name is optional for a single asset.
- `/steal sticker source name`: supply a sticker ID/link or a posted message link.
- Apps > Steal emojis / stickers on a message: open a private picker for all custom
  emojis and stickers in that message, including messages supplied to a user install.

The dark silver picker starts with everything checked. Uncheck unwanted items,
page through long lists, rename individual assets and choose Copy selected.
Successful items are not repeated when retrying a partial batch. Unconfirmed
network results require checking the destination before starting another copy.
Original names are kept unless overridden; an unknown original name requires one.

Animated emojis use Discord's animated WebP representation. APNG/GIF stickers
are copied without flattening. Lottie stays JSON for Verified/Partnered servers;
ordinary servers receive a 320x320 animated APNG copy rendered in an isolated
process. The renderer may reduce frame rate to fit 512 KiB, preserves playback
duration and never substitutes a still image. Unsupported or oversized results
report a failure. Discord size, duration, rate and available-slot limits remain.

Both the user and bot need Create Expressions or Manage Expressions in the
destination, and the bot must be installed there. Saved destinations and fresh
permissions are checked before uploads. Message-link lookup requires both
parties to view/read the source channel; personal installation grants no general
access to another server's history. Use the message's Apps action there instead.

Deployment: install the updated dependencies (including rlottie-python); the
Docker image includes its C++ runtime. In Discord Developer Portal > Installation,
enable Guild Install and User Install, with applications.commands for User Install.
Deploy once with COMMAND_SYNC=global to register /steal, the message action and
updated /help globally, then return COMMAND_SYNC to none. A guild-only command
sync cannot register commands for personal installation. Each user must add KY BOT
to their account to use it in other servers or private conversations, subject to
Discord's app permissions in that context. /help explains these features.


### Custom embed editor shortcuts and text styles

Administrators can run `/create embed` in any server channel to create a private
draft directly. New drafts default to the current text channel (a thread uses
its parent text channel). The editor home shows the destination dropdown, and
Saved Embeds appears only there. Existing saved destinations are preserved.
Content & Text Styles starts with Add styled text for appending a passage to the
message. Each title/message/footer field has its own style dropdown immediately
above its edit button. These dropdowns apply to the whole field; manual Markdown
can still format individual passages. Titles default to a large heading.
Highlight Color contains only color controls. Preview and Publish remain separate.
Register `/create embed` with one command sync after deployment.

Menu Appearance now includes Ask to DM/FR for its member and administrator menus.
The normal draft/preview/apply flow supports finish, header/footer artwork, title
and footer decoration. Applying updates an existing member panel in place; private
menus use the design when reopened or refreshed, and sticky copies retain it.


### Menu category strips

Main menus now group related controls beneath slim branded serif category strips.
Command Center: Server Setup, Community, Tools & Design, Administration.
Leveling: Rankings & Member Management, Rewards & Announcements, XP & Eligibility.
Welcome Settings: Channel & Delivery, Message, Appearance. Create Embed, Ask to
DM/FR settings, Server Activity, Help, Automation Menus and the Emoji & Sticker
Picker use their corresponding categories. Compact confirmations keep simple
dividers. Back/Home/Close remain separate navigation. Strip images are packaged
in all three finishes, with no runtime font dependency. Existing persistent
panels use the new layout when refreshed. No command sync is needed for this
appearance update.


### Emoji-safe display names on cards

Level-up and welcome cards use the VICE-style grapheme-aware text renderer.
VONCA remains the primary typeface, with packaged Noto fallback fonts for special
letters/symbols and Noto Color Emoji for joined emoji, skin tones, flags and keycaps.
Emoji keep their original colors while the level-up name text keeps its metallic
finish. Wrapping and avatar initials preserve whole graphemes. Long names are
fitted inside the name area rather than clipped. No Discord/CDN request is needed
to render a Unicode emoji. Server names and welcome message text use the same
fallback handling. Unsupported private-use glyphs still require a font containing
those glyphs; the full display name remains in the Discord announcement.

The redistributable Noto fonts and licenses are packaged under design/assets/fonts,
with an explicit Git ignore exception for those public TTF files. The licensed
VONCA font directory stays excluded. Install updated dependencies or rebuild the
Docker image after deployment; Docker also installs Noto core/CJK fonts for wider
script coverage. No slash command sync is needed.


## Confessions and the Logs hub

`/confess` and the persistent Submit confession panel open a private submission form.
Members choose a destination when multiple configured channels are available. The final
confirmation discloses author logging and administrator approval before submission.
Public posts and replies omit the sender’s name, avatar and user ID. The body can still
identify a person if the member includes identifying information themselves.

Administrators open **Command Center → Confessions** to add or manage channels. Each
channel has its own on/off state, color, header/footer uploads and text, reply/report
switches, optional named author logs, optional administrator approval, allowed/blocked
roles, cooldown, length limit, and confession-ban enforcement. Defaults are paused, no
author logs, no approval, and reporting off until a private review channel is selected.
Use the channel’s Preview before Publish panel. Sticky can be off or move the submission
panel after 1–100 new member messages; confession posts and replies stay in place.

Only administrators can approve/reject, remove posts, dismiss reports or manage confession
bans. Approval queues identify authors even when ongoing logging is off. Private author
log and review/report destinations must be restricted to administrators and KY BOT.
These permissions are checked before delivery, and administrator status is fetched again
for privileged actions. Confession bans affect submissions/replies in channels enforcing
the restriction, and do not kick or ban anyone from the Discord server.

**Command Center → Logs** groups Server Activity and Other Logs. Its shortcuts edit the
same saved settings used in the original feature menus. Confession log cards use the
corresponding public channel’s color. Enabling logging later does not retroactively reveal
earlier unlogged authors. A keyed, per-server pseudonymous identifier supports confession
bans and cooldowns even with direct author logging off. Content, moderation status and
routing identifiers persist for recovery; author IDs are retained while needed for named
review or logging and are cleared from unlogged posts after publication/rejection.
Existing Discord queue/log messages are not automatically erased when a setting changes.

Submission operations and approval transitions are atomic. An uncertain public send is
marked for manual investigation and is never automatically repeated. Failed queue/report
notifications remain available through the admin Pending approvals/Reports menus.
An interrupted publish must be checked against the public channel before recovery; do not
resubmit blindly. SQLite and PostgreSQL schemas are created when this extension loads.

Deployment requires a normal bot restart and one deliberate command sync to register
`/confess`. No command sync or production posting is performed while reviewing the preview.


## NSFW Flash Logs and log grouping

Administrators can use Command Center > Logs > NSFW Flash Logs or
`/nsfw toggle [channel] [enabled] [logs] [log_channel] [require_spoilers]`.
With no channel option, the command uses its current text channel. With no enabled
option, it toggles Discord's Age-Restricted Channel setting. Set enabled explicitly
when changing only logging or spoiler preferences. Each source has independent
log destination/event choices. Logging is optional and does not need an AutoDelete
rule. Source and destination must be separate; the log destination must also be
age-restricted. KY BOT needs Manage Channels for age changes and View Channel,
Read Message History, Send Messages and Embed Links for log delivery.

Spoiler enforcement is optional (off by default). Image/video uploads and recognized
media links must have spoiler tags when enabled. The whole noncompliant post is
removed and its author is asked to repost with spoilers. The bot does not download
or repost media. Manage Messages is required; these bot removals are suppressed
in deletion logs. Disabling age restriction also disables flash logging.

Opt-in events: text/captions; image/video upload notices; before/after text edits;
manual deletions; removed/cleared reactions; optional Tenor/Giphy provider-page
links without previews. No image/video bytes, filenames, direct media URLs or
previews are retained. Capture begins when enabled; no history is backfilled.
Discord does not identify the actor behind a manual deletion. Exact KY BOT cleanup
receipts suppress AutoDelete removals; VICE's 300-330 second heuristic for enabled
five-minute rules is retained and can also omit a member deletion in that interval.

Flash activity groups by source/destination/member for one minute. Linked replies
use a same-channel conversation group. Pages update existing Discord messages;
large groups continue on additional pages. Server-event logs now use the same
queue, grouping related changes by subject and source, including multiple role
updates for the same member. Join/leave cards keep their existing dedicated layout.
Server Events includes a persistent channel/category exclusion dropdown, including
threads under excluded parents/categories; it does not disable separate flash logs.

VICE storage behavior: posted activity logs remain until staff delete them. Legacy
automatic log-expiry jobs are retired. After the two-minute batching guard, fully
confirmed batches discard duplicate delivered text while retaining delivery and
deduplication receipts. Pending/sending/partially delivered pages keep their retry
payloads. Live source snapshots remain for edits/deletions and reply context. SQLite
and the existing PostgreSQL activity-log adapter use the same behavior. Existing
posts are not rebuilt or regrouped. Register /nsfw with one command sync after deployment.


### Iridescent red finish

Iridescent red (`red_iridescent`) is the fourth standard header/footer and Menu Appearance
finish. It preserves the existing floral artwork, charcoal texture, proportions and
branding with ruby, rose and violet highlights. Standard, compact, framed and borderless
variants are included. `/header` and `/footer` expose the same finish after command sync;
Menu Appearance uses its existing controls. The other three finishes are unchanged.


### Independent confession channel appearance

Confessions → choose a channel → Appearance separates Header Image, Footer Image,
Panel Heading Colors, Embed Color & Titles, and Submission Panel Text. Each channel saves its
own banner title, standard artwork finish or uploads, confession/panel wording, button
label, accent color and decorative text finish. The text dropdown offers iridescent silver,
gold, dark silver, iridescent red, and Custom color. Selecting a standard text finish clears
a previous custom override; a blank custom hex value follows that selected finish.
Header and footer artwork can use a different finish from the lettering. These controls
save only to the selected server/channel, not to another confession channel or a shared
appearance profile. Per-channel staff logs retain the corresponding channel’s styling.


### Compact confession logs and shared lettering finishes

The Logs hub uses the same category strips and right-hand rules as Command Center,
with compact rows and standard footer navigation. Confession author logs use native
Server Activity-style embeds: a decorated event title, labeled author/channel/ID/text
fields, the channel’s accent color, a confession message link, and the
`KY BOT · CONFESSIONS` footer with timestamp. Long text continues in another field.
They do not repeat
the public floral header/footer artwork. Administrator approval cards remain private
review panels and continue to show the author before approval.

Confession headings and header titles now use the shared `text_ink` renderer used by
other menus. Standard finishes are iridescent gold, iridescent dark silver, multicolor
iridescent silver, and multicolor iridescent red; explicit custom hex colors override
the finish without changing another channel’s settings.

Manage Embeds image settings offer independent standard header and footer dropdowns
in all four finishes, alongside custom uploads and Remove. Presets are saved as real
PNG data in the draft; changing a header leaves the footer unchanged. Formatting
offers title/footer style dropdowns directly, followed by decorative lettering finish,
custom text color, highlight color and sections. Selecting a standard lettering finish
clears a custom text-color override. Back remains a right-side button on editor submenus.

Confessions setup launched from the shared Command Center updates that shared panel.
Approval queues and report lists always open in a separate, administrator-only private
message with Reload list and Close. Closing a review leaves the existing shared panel
unchanged; private reviews do not open ordinary configuration menus.
Ordinary settings omit Refresh; Back is retained only for a different submenu target.
Shared Home resets the Command Center panel and releases its administrator session.


### Consistent Command Center navigation

Ordinary settings opened from the published Command Center update that same shared
panel: Logs, Server Activity, Checklist Logs, NSFW channel settings, leveling,
automation, request settings, and menu appearance controls. Home restores the main
panel and releases the administrator session. Back is kept when it has a distinct
destination, such as Back to Logs or Back to General Settings; autosaved settings
do not show a redundant Refresh button.

Member actions, confession review lists and explicit previews remain private. Embed
authoring opened from Command Center stays on that shared panel until explicitly published. Private dialogs have detached navigation contexts: their
Back/Home/Close actions cannot acquire or edit the shared panel. Appearance previews
use an independent draft copy while the shared appearance editor stays in place.
Standalone slash-command settings remain private; their subsequent component updates
edit the existing private response instead of creating another hidden message.

## Multi-panel ticketing

Command Center → **TICKETS** and private **`/ticket` → Setup Overview** configure multiple public
panels, ticket types, staff teams, log and transcript destinations, forms, workflow
and automation. Use **`/ticket` → Manage Current Ticket** inside a ticket for staff/member controls.
See [TICKETS.md](TICKETS.md) for setup, permissions, routing, retention and deployment.

## Editing image and text colors

Appearance editors distinguish **image colors** from **text colors**. Choose a preset
or custom KY BOT artwork colors; for your own picture, upload it and use the header
or footer text controls to add lettering. Image text can use its own hex color with
metallic highlights. Header and footer text colors are independent; uploaded pixels
outside the added text retain their original colors. Text already baked into a
picture cannot be recolored by these controls.

Appearance follows **Header image → Footer image → Text & colors → Preview** across
Confessions, Ask for Advice, Tickets, Manage Embeds, Media Removal and shared menu/checklist
design. Each image editor keeps its upload, artwork preset/custom palette, metallic image text,
shared saved colors and private preview together. Confessions and shared menu images can use
independent presets. Ticket topic/section formatting also offers a direct preview, including
unassigned topics. Welcome cards expose the same color and preview options for their single
image; they have no footer image.

- **Ask for Advice / Confessions:** choose a channel → Appearance → Edit header / Edit footer.
- **Tickets:** edit a public or opened-ticket panel → Appearance → Edit header / Edit footer.
- **Manage Embeds / Media Removal:** open the panel editor → Header image / Footer image.
- **Ask to DM/FR, checklists and shared menus:** General Settings → Menu Appearance → select
  the menu → Edit header / Edit footer. Text & colors edits the section lettering separately.

Image-page **Saved colors** opens with that image's text target. Section text finishes preserve
header/footer designs. Formatting pages keep their bottom navigation divider and the shared
compact description spacing.

Color previews do not save until their save button is selected. Shared menu designs
remain drafts until **Apply design**. Public panels and custom embeds use their
saved changes when published; saving a color alone does not silently repost them.


Server-facing panel editors include **Saved colors**, one named custom-color library shared by
all menus in the same server. Add a color once, choose a target in any panel editor, and select
**Apply color**. Previously saved setup-local colors are imported as their editors are opened;
conflicting names are preserved with a suffix. Editing a saved color leaves previously applied
colors unchanged. Shared menu designs still require **Apply design**; posted panels use their
usual preview/publish controls. Advice’s main heading controls update all section headings,
while each section editor changes only its own heading. Button rows can also have an optional
bold text label above their description, with the button alongside. Hex values accept an optional `#`.

Advice setup has an **Edit panel text** shortcut: its quick editor lists the question panel,
section headings, and button-row text together with direct Edit buttons. Confessions also has
a direct **Edit text** action on its channel menu. Successful settings changes show a one-shot
save confirmation; design and automation drafts identify unsaved changes explicitly. Advice
button rows and section groups use spacing without visible divider lines, and neither Advice
entry panel has a divider immediately above its footer image.


### Member media removal

Command Center → Community → Media Removal is opt-in. No panel is posted on startup and no
cleanup is enabled until a panel channel is selected. Preview the customizable panel, then
Publish it. The inline button label, description, bold label and position are editable. The
appearance editor provides the same sections, header/footer uploads, metallic lettering,
text/line colors and server-wide saved colors as Custom Embeds. Initial copy is a placeholder.

Members can request removal only of **their own uploaded image/video posts across the server**.
They receive a private permanent-deletion confirmation first. Captions and any other content
attached to those matching posts are removed with the message. Text-only messages, GIF-only
posts, audio-only posts, stickers, links and other file-only posts are kept. Member controls cannot remove anyone else’s content. Administrators have a separate
media-only command; VICE’s broader text/all-content modes are not exposed here.

Cleanup scans accessible channel history and active/archived public and accessible private
threads, with a cutoff fixed at confirmation. It deletes individually, including old messages,
and resumes from persisted page cursors after restart. Concurrent clicks reuse an active job;
worker leases prevent simultaneous workers scanning the same job. Disabling the feature or
moving/clearing its panel channel pauses active jobs. An already in-flight Discord request may
finish. The progress view has a private Refresh action; reopening the panel shows active status
or the last result. No media bytes, URLs, captions or message text are stored by this feature.

Missing permissions, inaccessible private threads, and undeletable posts produce a **partial**
result. Thread/forum starter posts are retained when deleting them could remove other members’
replies; this is reported as an incomplete check. This feature requires KY BOT to have View
Channel, Read Message History and Manage Messages in channels being scanned. Standard panel
publishing also requires Send Messages and Attach Files. SQLite and PostgreSQL use the same
durable job schema. No VICE channel IDs, role IDs, panel wording, or staff-only commands are
activated by importing this feature. Activity-log deletion receipts suppress internal cleanup
noise using the existing logging integration.


Administrators can use `/remove-media user:` with a mention or numeric user ID (including a
former member). The command requires Administrator permission, an enabled Media Removal setup,
and a private confirmation naming the target. Permission is checked again when confirming and
viewing progress. It removes only that target’s qualifying image/video posts; text-only posts
are kept. The requesting administrator’s ID is recorded with the cleanup job. Member self-service
buttons retain their original owner-only permissions. Restart and sync slash commands after deployment.


KY BOT decorative lettering keeps its metallic highlights, shadows and reflection when custom
hex or saved colors are selected. The same paint path covers Command Center category strips,
DM/FR headings, Confessions, Advice, Custom Embeds, Media Removal, ticket topics/text sections,
and checklist headings/footer lettering. Native Discord body text and independent line-color
settings keep their existing behavior. Republish member-facing panels to regenerate their images.


## Role Management (Command Center)

Open **General Settings → Role Management** as an administrator. Assign Roles and
Remove Roles support multiple roles, selected people, everyone, or members with
specified roles. Humans are selected by default; bots and exclusions are optional.
Review the matching-member count before confirming. Role History shows progress,
results, stop controls, and a reviewed retry for failed members. Completed changes
are retained when stopping an operation. One bulk operation runs per server.

Autoroles supports multiple join rules, humans/bots, role exclusions, an optional
delay, and waiting for membership screening (enabled by default). Rules affect future
joins. Pending timers and bulk progress survive restarts. Removed or paused rules
cancel their pending work. Role assignment requires KY BOT to have Manage Roles;
selected roles must be below both the administrator and KY BOT in the role hierarchy.
The initiating administrator's permissions are checked again during execution.

Self-Assign Roles publishes persistent dropdown menus with single or multiple choices.
Members can clear their choices; only roles offered by that menu are changed.
Staff/management roles and integration-managed roles cannot be offered. Paused,
deleted, moved, or stale menus cannot assign roles. Up to 25 roles fit in one menu;
up to 25 autorole rules and 25 self-assign menus can be saved per server.

Role settings, history, join timers and bulk operations use SQLite or PostgreSQL.
The dashboard exposes the same controls under **General Settings → Role Management**.
Assign Roles and Remove Roles use a guided flow: choose roles, choose members, then review
and confirm. Review drafts are private to the administrator and server, expire after ten
minutes, and can be confirmed only once. They do not apply changes until confirmation.
Autorole rules and self-assign menus share saved settings with the Command Center; publishing
uses the same validated Discord panel service. Role History shows shared progress, stop
controls and reviewed retries. Reopen menus after restarting to load new controls.

Role Management uses the existing dashboard masthead and branded title artwork, followed
by the same centered, italic introduction as its Command Center submenu. The five-menu
navigation sits beside the guided workspace and wraps above it on smaller screens.


Dashboard submenus use `submenu_introduction(key)` directly below their top header.
Reuse the matching Command Center introduction key and its generated `intro-*.png` artwork
to preserve the centered, italic KY BOT lettering. These images are generated from the
shared description text and body typography; no licensed font files are served to browsers.

## Community Features dashboard

The expandable **Community Features** category has separate Confessions, Ask for Advice,
Ask to DM/FR, and Media Removal views. Each editor places native member-panel previews
above full-width collapsible settings, with the shared artwork, color and typography
controls. Ask to DM/FR designs also style the private request form and inbox while keeping
their participant checks and persistent request actions.

**Save draft** stores a server-scoped draft without changing live settings or sticky posts.
Publishing applies the settings and uses the existing feature's Discord delivery service.
With Enable off, **Apply disabled settings** pauses the feature without posting another panel.
Saved channel drafts appear in the channel setup selector. Publishing failures retain the
draft and identify when settings were already applied so the administrator can correct and retry.

Confessions includes private approvals, reports and confession bans; Advice includes its
approval queue and independently selectable access and submission panels. Normal saving
and publishing do not change channel permissions. Advice's channel-access update is a
separate review and confirmation action.

## Welcome setup controls

Start with **Entry Options & Channels**, then configure rules, role access, panel design,
optional staff tickets, and logs. **On/Off & Publish** contains working controls for the
whole onboarding module, the rules check, staff approval, and the permanent rules post.
Rules and staff approval are independent: turning both checks off allows direct entry
through the member panel. Existing tickets retain their saved settings.

Role and channel selectors have permanent labels above them. Changing an entry check
refreshes existing published entry messages using published designs, without publishing
unrelated drafts. **Publish updates** preserves the Command Center's onboarding On/Off
choice. Turning the permanent rules option off leaves an existing reference post in place.
The dashboard exposes the same entry choices at the beginning and end of guided setup,
with a separate action to turn onboarding off immediately.


Private onboarding rules are configured separately from the optional permanent rules post in
Welcome & Verification → Rules Setup. Both use the same rules list; headers, footers, text,
and agreement-button design can be customized separately. When staff approval is off, the
secondary-channel entry card shows “Read the rules.” Clicking opens an ephemeral panel in
that channel, and agreeing assigns the member role and removes the entry role without a ticket.
Publish updates applies the saved entry-card design. Existing posts need refreshing with the
updated bot before their old wording changes. Publishing checks effective newcomer visibility;
it does not write channel permissions. Apply access remains a separate, explicit action.


## Checklist dashboard

The administrator dashboard’s Checklists category includes Checklist Setup alongside the
existing completion logs. Setup & Design provides a live native-message preview, separate
channel and authorized-role selectors, initial categories, optional logs, header/footer
uploads, and the shared inherited color/palette editor. Save Draft persists an isolated draft;
Create & Publish or Update & Publish applies it through the existing checklist renderer.
Each channel has one checklist. Published tasks are preserved during setup updates.

Categories supports adding, renaming and manual ordering. Tasks & Reminders provides open
and completed views, category filtering and paging, task text/category/priority editing,
manual ordering, UTC due dates, private reminders for the signed-in administrator, subtasks,
and the existing private discussion thread. Adding a category in a task editor selects it
without saving the task; Save Task commits its text, category, priority and schedule together.
Deletion requires confirmation. Task and checklist history/discussions follow the same
retention rules as the Command Center. Origin checks, fresh administrator authorization,
channel access, server ownership and revision checks protect every write. Stale setup drafts
can be explicitly discarded without modifying published settings.

## AutoDelete and AutoThread dashboard

General Settings includes AutoDelete and AutoThread with collapsible configuration sections,
individual channel dropdowns, saved rules, private drafts and explicit Save & Apply actions.
Both use the existing Command Center rule stores and services. AutoDelete includes content
filters, bot-media exceptions, deletion age, activity logs and confirmed manual cleanup.
Cleanup reviews expire after ten minutes, belong to the requesting administrator and can run
only once; permissions are checked again before execution. Previewing never deletes content.
AutoThread includes content triggers, attachment requirements, webhook filtering, auto-archive,
accent colors and the Thread Starter Message editor with live preview. The Command Center
uses the same Thread Starter Message label. Paused rules remain paused when edited.

## Menu Appearance dashboard

Manage Embeds → Menu Appearance edits the same shared design profiles as the server Command
Center. Select one or several menus, preview a selected menu, and change header/footer artwork,
lettering, frames, dimensions, welcome-card darkening and colors in full-width collapsible
sections. The shared Colors & Styling control supports inherited presets, custom metallic
palettes, solid colors, element overrides and named server colors. Only changed fields are
applied across a batch, preserving each menu's other settings and original title.

Save Draft keeps an administrator's draft private. Apply to selected menus validates all
designs and saves them together with revision protection against concurrent Command Center
or dashboard changes. Checklists are edited separately from other menus; the welcome card
is edited on its own. Applying refreshes existing checklist artwork and the Ask to DM/FR
panel where available. Other server menus pick up changes when reopened or refreshed.
Appearance changes do not alter channels, roles, permission overwrites or automation rules.

## Leveling dashboard

Members & Invites → Leveling includes XP Setup, Role Rewards, Level-Up Messages, Leaderboard
and Member XP. It uses the same Leveling settings, XP store and reward service as the server
Command Center. Message/voice earning, cooldowns, exclusions, rewards and announcement delivery
are configured in full-width collapsible sections. Save Draft is private to the administrator;
Save & Apply checks the settings revision and preserves existing XP and member roles.

Level-up messages provide a live native-card preview, heading/message placeholders, card and
text dimensions, and the shared Colors & Styling editor. Card palettes support floral artwork,
heading, member-name and frame/accent overrides, with named server colors and palettes. Older
configurations keep their original silver card until a palette is explicitly changed. Saved
colors are also used by live announcements and previews in the Command Center.

Rankings are server-scoped and paginated. Member adjustments require a private, expiring,
one-use confirmation. Membership is checked again, and XP/settings are checked atomically.
Adjustments use the native audit/idempotency path and work while earning is paused. Increasing
a member's level can grant eligible reward roles; removing XP or rewards does not revoke roles.
Admin corrections never send public level-up announcements or change channel permissions.
