# AGENTS.md

Guidance for AI agents (and humans) working in this repository.

## What this is

KaxBot is a fully modular Discord bot framework built on top of
[discord.py](https://github.com/Rapptz/discord.py). A single Python package
(`kaxbot`) ships the core runtime, a dual-mode command system (prefix commands
and Discord application/slash commands), a persistent data layer
(SQLite via `apsw` by default, optional PostgreSQL), and 18 built-in cogs
(modular plugins loaded at runtime) covering music, moderation, economy,
trivia, streams and more.

- Version: `1.0.0` (single source of truth: `_VERSION` in `kaxbot/__init__.py`)
- License: GPLv3
- Python: `>=3.8.1,<3.12` — develop and test on 3.11

## Environment & common commands

The dev environment is a Python 3.11 virtualenv at `.venv` (managed with `uv`).

```bash
source .venv/bin/activate            # or invoke .venv/bin/python directly

kaxbot --version                     # CLI smoke test
kaxbot setup                         # interactive instance setup (Textual TUI)
python -m pytest tests/core -q       # core test suite (offline, no token needed)
python -m pytest tests/cogs/audio -q # per-cog suites
black kaxbot tests && flake8 kaxbot  # format + lint (run before committing)
```

Formatting is `black` with line length **99** (see `[tool.black]` in
`pyproject.toml`) plus `flake8`. Never introduce unused imports or dead code;
the linter and reviewers both catch it.

## Repository layout

```
kaxbot/                 # the package (import name: kaxbot)
  __init__.py           # _VERSION — do not duplicate the version elsewhere
  _cli.py               # Textual-based TUI entrypoint (setup wizard)
  __main__.py           # console script wiring (kaxbot / kaxbot-setup)
  bot.py                # KaxBot main class (discord.py subclass)
  core/
    commands/           # prefix command framework: converter, arguments, cooldowns, menus
    app_commands/       # slash commands, context menus, transformers
    _drivers/           # _apsw.py (default SQLite driver), _postgres.py
    _config.py          # Config: namespaced JSON documents over the active driver
    data_manager.py     # per-cog/per-user data folders & files (JSON)
    _downloader/        # git-backed cog repository manager ([p]cog install/update)
    i18n.py             # gettext-based translation layer
    utils/              # menus, views, formatting, dbtools, …
  cogs/                 # built-in cogs, one directory each (see cogs/__init__.py)
    admin alias audio cleanup customcom downloader economy filter general
    image locales mod modlog mutes permissions reports streams trivia warnings
  pytest/               # shared pytest fixtures (including the git test-repo export)
tests/                  # pytest suites mirroring the kaxbot/ layout
docs/                   # Sphinx documentation (CHANGES.rst uses the custom
                        # .. changelog-contributors:: directive in docs/_ext/)
schema/                 # JSON Schemas for cog info.json files
tools/                  # developer utilities
requirements/           # split pip requirements (base, extra-test, …)
```

## Architecture notes — read before touching core

- **Cogs are plugins.** Each directory under `kaxbot/cogs/` defines a
  `Cog()` class; core loads them from `CORE_COGS` in `cogs/__init__.py`.
  Cogs must not import each other directly — coordinate through `Config`,
  `data_manager`, or dispatched events.
- **Storage is driver-agnostic.** All persistence goes through `Config` or
  `data_manager`. Never open database files directly. The active driver is
  chosen per instance at setup time (`kaxbot setup` / `--storage`);
  PostgreSQL requires the `[postgres]` extra.
- **Two command systems coexist.** Prefix commands live in `core/commands/`,
  application commands in `core/app_commands/`. A single cog may register
  both; when adding a feature, keep both paths in sync.
- **i18n.** User-facing strings go through `_()` from
  `kaxbot.core.utils.i18n`; English is the source language. Do not emit raw
  string literals from code paths users can see.
- **Bot output hygiene.** Messages sent to Discord must not contain native
  Unicode emoji; use custom `<:name:id>` / `<a:name:id>` tokens instead.
- **Logging.** Use namespaced loggers (`logging.getLogger("kaxbot.…")`);
  never log through the root logger.
- **Downloader test fixture.** `tests/core/_downloader/*` run against a
  crafted git repository fast-imported from
  `kaxbot/pytest/downloader_testrepo.export`. That repo contains *intentional*
  short-SHA collisions: branches `ambiguous_1` and `ambiguous_2` point at two
  commits sharing an 8-hex-character prefix, and annotated tag
  `ambiguous_tag_66387` collides with the `ambiguous_with_tag` branch's
  commit. Git tests assert against exact `rev-parse` error output, so do not
  "tidy" those collisions. If you must rework the fixture, edit the repo with
  `tools/edit_testrepo.py`, re-export with
  `python tools/edit_testrepo.py export <dir> --yes`, and update every SHA
  referenced in `tests/core/_downloader/*.py` and
  `kaxbot/pytest/downloader_testrepo.md`.
- **Third-party PyPI names.** `Red-Commons` (imported as `red_commons`) and
  `Red-Lavalink` are the canonical upstream project names of external
  libraries this project depends on. They are third-party identifiers and are
  intentionally kept as-is — do not rename them.

## Development conventions

- Commit messages: imperative mood, subject ≤ 72 chars, no emoji.
- Tests must stay offline (no live Discord token, no live network except the
  explicitly network-marked downloader suites).
- New public API gets a docstring in the existing Sphinx style.
- Keep the `tests/` tree mirroring the `kaxbot/` tree; fixtures belong in
  `kaxbot/pytest/` when shared.
- Bump the version only in release commits (`_VERSION`, `CHANGES.rst`,
  `docs/conf.py` via `|version|`).

## Where work is heading

See [ROADMAP.md](ROADMAP.md) for the prioritized backlog.
