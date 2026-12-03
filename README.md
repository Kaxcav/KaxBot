<h1 align="center">
  <br>
  KaxBot
  <br>
</h1>

<h4 align="center">Music, Moderation, Trivia, Stream Alerts and Fully Modular.</h4>

<p align="center">
  <a href="https://pypi.org/project/KaxBot/">
     <img alt="PyPI" src="https://img.shields.io/pypi/v/KaxBot">
  </a>
  <a href="https://www.python.org/downloads/">
    <img alt="PyPI - Python Version" src="https://img.shields.io/pypi/pyversions/KaxBot">
  </a>
  <a href="https://github.com/Rapptz/discord.py/">
     <img src="https://img.shields.io/badge/discord-py-blue.svg" alt="discord.py">
  </a>
  <a href="https://github.com/psf/black">
    <img src="https://img.shields.io/badge/code%20style-black-000000.svg" alt="Code Style: Black">
  </a>
  <a href="https://github.com/KAXCAV/KaxBot/blob/main/LICENSE">
    <img src="https://img.shields.io/badge/license-GPLv3-blue.svg" alt="License: GPLv3">
  </a>
</p>

<p align="center">
  <a href="#overview">Overview</a>
  •
  <a href="#installation">Installation</a>
  •
  <a href="https://kaxbot.readthedocs.io/en/stable/">Documentation</a>
  •
  <a href="#plugins">Plugins</a>
  •
  <a href="#license">License</a>
</p>

# Overview

**KaxBot** is a highly customisable Discord bot written in Python, built on
[discord.py](https://github.com/Rapptz/discord.py). Instead of one rigid code
base, KaxBot is assembled from **cogs** — self-contained plugins that can be
installed, removed and updated at runtime without restarting the bot.

Highlights:

- **Modular by design** — enable only what you need; cogs install straight
  from git repositories with `[p]repo` / `[p]cog`.
- **Audio** — full playback through a [Lavalink v4](https://github.com/lavalink-devs/Lavalink)
  gateway: queues, playlists, filters, equaliser.
- **Moderation** — bans, kicks, tempbans, mutes, slowmode, purges, reports,
  warnings and an audit-style modlog.
- **Community tools** — economy with bank and gambling commands, trivia with
  built-in question sets, stream alerts, image generation, custom commands,
  aliases and filters.
- **Permissions** — per-user/role/channel command permissions, including for
  slash commands, buttons and select menus.
- **Data management** — JSON files out of the box, PostgreSQL in production,
  per-cog data ownership with user data export/deletion APIs.
- **Internationalisation** — translation-ready with gettext-style catalogs.

The default prefix is `[p]` (configurable at runtime with `[p]set prefix`).

# Installation

KaxBot requires **Python 3.8 – 3.11** (3.11 recommended) on Windows, macOS or
Linux.

### From PyPI

```bash
pipx install kaxbot          # or: pip install kaxbot
```

### From source

```bash
git clone https://github.com/KAXCAV/KaxBot.git
cd KaxBot
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e .
```

### Run your first bot

```bash
kaxbot-setup                 # create a new instance (guided wizard)
kaxbot myinstance            # start the instance interactively
```

For non-interactive startup (e.g. under systemd or Docker):

```bash
KAXBOT_TOKEN=YOUR_BOT_TOKEN kaxbot myinstance --no-prompt --prefix "!"
```

### Deploy on Railway

The repository ships a `Dockerfile` and `railway.json`, so Railway builds and
runs the bot without extra configuration.

1. In the [Discord Developer Portal](https://discord.com/developers/applications),
   create the application, copy the bot token and enable the three Privileged
   Gateway Intents (Presence, Server Members, Message Content).
2. On Railway, create a project from this GitHub repository.
3. Add a PostgreSQL database to the project (**+ New → Database → PostgreSQL**)
   and, on the bot service, add the variable reference
   `DATABASE_URL=${{Postgres.DATABASE_URL}}`. When `DATABASE_URL`, `POSTGRES_URL`
   or `PGHOST` is set, the bot stores all settings in PostgreSQL; otherwise it
   falls back to JSON files under `/data`.
4. Attach a volume to the service mounted at `/data`. Downloaded cogs, audio
   cache and cog-specific files live there, and with the JSON backend all bot
   data does too.
5. Set the service variables:

   | Variable | Required | Purpose |
   |---|---|---|
   | `KAXBOT_TOKEN` | yes | Bot token from the Developer Portal |
   | `KAXBOT_PREFIX` | no | Command prefix (default `!`) |
   | `KAXBOT_OWNER` | no | Your Discord user ID, if the application is owned by a team |
   | `KAXBOT_INSTANCE` | no | Instance name (default `kaxbot`) |
   | `DATABASE_URL` | recommended | PostgreSQL connection URL (Railway reference variable) |
   | `KAXBOT_STORAGE_TYPE` | no | Force `json` or `postgres` instead of auto-detecting |
   | `KAXBOT_SKIP_JSON_IMPORT` | no | `1` skips the JSON to PostgreSQL import on boot |
   | `KAXBOT_FORCE_JSON_IMPORT` | no | Any new value (`1`, then `2`, ...) wipes PostgreSQL and re-imports the JSON data on the volume once, even after an earlier import; `0` or unset does nothing |

6. Deploy, then invite the bot with the OAuth2 URL generator (`bot` and
   `applications.commands` scopes).

#### Moving an existing deploy from JSON to PostgreSQL

Do step 3 above on a service that already runs on JSON and keep the `/data`
volume attached. On the next boot the entrypoint runs
`kaxbot-setup import-json /data`, which copies every setting from the JSON files
into PostgreSQL before the bot starts, then writes `/data/.postgres-import.json`
so it never runs again. The JSON files are left untouched as a backup; to roll
back, set `KAXBOT_STORAGE_TYPE=json`.

The import refuses to write over a database that already holds KaxBot data (the
bot then starts on PostgreSQL as-is and logs a warning). If the copy fails part
way, the database is emptied again and the boot aborts, so the automatic restart
retries from a clean state. Outside Railway, the same command works by hand with
`PG*` or `DATABASE_URL` set: `kaxbot-setup import-json <data path> [--force]`.

The image includes `git` (Downloader cog) and a Java 17 runtime (managed
Lavalink node for the Audio cog). `[p]restart` works: the service restarts on
any non-zero exit code.

Full setup guides — including privileged intents, Docker and autostart — live
in the [documentation](https://kaxbot.readthedocs.io/en/stable/).

# Plugins

Cogs bundled with KaxBot:

| Cog | What it does |
| --- | --- |
| `admin` | Instance management: prefix, cogs, repos, shared API tokens |
| `alias` | Command aliases |
| `audio` | Music playback via Lavalink |
| `cleanup` | Bulk message cleanup (also for embeds/reactions) |
| `customcom` | Fully custom commands with rich embeds and placeholders |
| `downloader` | Install/update community cogs from repositories |
| `economy` | Bank, currency, gambling, daily rewards |
| `filter` | Channel word filters |
| `general` | Common chat utilities (`[p]8ball`, `[p]roll`, ...) |
| `image` | GPT-image generation |
| `locales` | Bot language management |
| `mod` | Core moderation commands |
| `modlog` | Persistent moderation audit trail |
| `mutes` | Time-limited channel/guild mutes |
| `permissions` | Granular command permission management |
| `reports` | Community report system with review queue |
| `streams` | Live stream alerts |
| `trivia` | Trivia with bundled question sets and custom lists |
| `warnings` | Per-user warning system |

Community cogs can be discovered on the public
[KaxBot index](https://index.kaxbot.dev).

# Development

```bash
pip install -e ".[dev]"
make newenv            # or manage your own venv
pytest                 # test suite
make stylecheck        # black formatting check
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for conventions and workflow details.

# License

GPLv3 — see [LICENSE](LICENSE).
