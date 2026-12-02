# AGENTS.md

Guidance for AI agents (and humans) working in this repository.

## What this is

KaxBot is a fully modular Discord bot framework built on top of
[discord.py](https://github.com/Rapptz/discord.py) (`AutoShardedBot` subclass).
A single Python package (`kaxbot`) ships the core runtime, a dual-mode command
system (prefix/hybrid commands and Discord application/slash commands), a
driver-agnostic persistent `Config` layer (JSON files by default, optional
PostgreSQL), and 18 built-in cogs (modular plugins loaded at runtime) covering
music, moderation, economy, trivia, stream alerts and more.

- Version: `1.0.0` (single source of truth: `_VERSION` in `kaxbot/__init__.py`)
- License: GPLv3 (`LICENSE`, `pyproject.toml`)
- Python: `>=3.8.1,<3.12` (`kaxbot/__init__.py`, `setup.py`) — develop and test on 3.11

## Environment & common commands

The dev environment is a Python 3.11 virtualenv at `.venv` (managed with `uv`
against the compiled `requirements/*.txt` lockfiles plus the CI-pinned `flake8`
tarballs from `.github/workflows/lint_python.yaml`).

```bash
source .venv/bin/activate                                                    # or invoke .venv/bin/python directly

kaxbot --version                                                             # CLI smoke test (kaxbot.__main__:main)
kaxbot-setup                                                                 # interactive Click instance wizard (kaxbot.setup:run_cli)
python -m pytest tests -q                                                    # full offline suite (319 passed, 7 skipped)
python -m pytest tests/core -q                                               # core test suite
python -m pytest tests/cogs/audio -q                                         # per-cog suite
python -m black --check kaxbot tests tools                                   # style check (CI runs tox -e style -> make stylediff)
python -m flake8 kaxbot tests tools --count --select=E9,F7,F82 --show-source # matches CI (.github/workflows/lint_python.yaml)
```

Formatting is `black` with line length **99** (see `[tool.black]` in
`pyproject.toml`; CI runs `tox -e style`, which calls `make stylediff`).
`.github/workflows/lint_python.yaml` runs
`python -m flake8 . --count --select=E9,F7,F82 --show-source` on a clean
checkout without `.venv`; locally, pass `kaxbot tests tools` so `.venv` is
excluded. Never introduce syntax errors, undefined names, unused imports or
dead code.

## Repository layout

```
kaxbot/                 # the package (import name: kaxbot)
  __init__.py           # _VERSION (single version source), VersionInfo, _early_init
  __main__.py           # `kaxbot` console script wiring (`kaxbot.__main__:main`)
  setup.py              # `kaxbot-setup` Click CLI wizard (instance creation + `delete`, `convert`, `backup`, `restore`)
  logging.py            # rotating file + Rich console logging setup
  _update/              # internal updater helpers & Textual changelog viewer (`tui.py`, paired with `redbot-update`)
  vendored/             # vendored `discord.ext.menus` (excluded from black in `pyproject.toml`)
  core/
    bot.py              # KaxBot main class (`AutoShardedBot` subclass)
    _cli.py             # `argparse` runtime CLI flags (`parse_cli_flags`) & first-run token/prefix prompts
    _cog_manager.py     # CogManager (`CORE_PATH` discovery) and `[p]cogs` / path management UI
    commands/           # prefix + hybrid command framework (`commands.py`, `context.py`, `converter.py`, `errors.py`, `help.py`, `requires.py`)
    app_commands/       # `discord.app_commands` re-exports plus KaxBot `checks.py` and `errors.py`
    tree.py             # `KaxTree` application-command tree & interaction error/permission handling
    _drivers/           # `json.py` (`JsonDriver`, default), `postgres/` (`postgres.py`, `ddl.sql`), `base.py`, `_mongo.py` (dead, error/migration only)
    config.py           # `Config`: namespaced JSON-serializable documents over the active driver (`_config.py` holds `migrate` / `get_latest_confs`)
    data_manager.py     # instance registry (`config.json`) & per-instance `core_data_path`, `cog_data_path`, `bundled_data_path`
    _downloader/        # git-backed cog repository manager (`RepoManager`, `Installable`, `info_schemas.py`) backing `cogs/downloader`
    i18n.py             # `.po`/`.pot` catalog translation layer (`Translator`, `cog_i18n`) & Babel locale helpers (`_i18n.py` contextvars)
    bank.py             # shared economy bank API backed by `Config`
    ai.py               # shared LLM API (Claude or Gemini via optional `[ai]` extra): budgets, rate limits, output sanitising
    _ai_commands.py     # `AISettings` core cog (`[p]aiset`)
    modlog.py           # moderation case-log API backed by `Config`
    _rpc.py             # optional localhost JSON-RPC server (`--rpc` / `--rpc-port`)
    utils/              # `menus.py`, `views.py`, `chat_formatting.py`, `dbtools.py` (`APSWConnectionWrapper`), `embed.py`, `predicates.py`, …
  cogs/                 # 18 built-in cog packages (`__init__.py` is empty; `locales/` is an empty locale dir, not a cog)
    admin alias audio cleanup customcom downloader economy filter general
    image mod modlog mutes permissions reports streams trivia warnings
  pytest/               # shared pytest plugin (`kaxbot.pytest`) & fixtures, including `downloader_testrepo.export`
tests/                  # offline pytest suites (`tests/core/` and `tests/cogs/`)
docs/                   # Sphinx documentation (`docs/changelog.rst` includes root `CHANGES.rst`; custom directives in `docs/_ext/`; CMMI artifacts in `docs/cmmi/`)
CHANGES.rst             # release changelog using `.. changelog-contributors::` from `docs/_ext/changelog_contributors.py`
schema/                 # JSON Schemas: `kax_cog.schema.json`, `kax_cog_repo.schema.json`, `trivia.schema.json`
tools/                  # developer utilities (`edit_testrepo.py`, `release_helper.py`, `dev-requirements.txt`)
requirements/           # compiled pip lockfiles (`base.txt`, `extra-*.txt`) and `.in` sources wired into package extras by `setup.py`
```

## Architecture notes — read before touching core

- **Cogs are plugins.** Each of the 18 cog directories under `kaxbot/cogs/`
  defines a `Cog` subclass; `kaxbot/cogs/__init__.py` is empty (no `CORE_COGS`
  constant), and core discovers built-in cogs dynamically from
  `CogManager.CORE_PATH` (`kaxbot/core/_cog_manager.py`). Cogs must not import
  each other directly — coordinate through `Config`, `data_manager`, shared
  core APIs (`bank`, `modlog`), or dispatched events.
- **Storage is driver-agnostic.** Shared persistence goes through `Config`
  (`kaxbot/core/config.py`) or `data_manager` (`kaxbot/core/data_manager.py`).
  The active `Config` backend (`BackendType.JSON` / `BackendType.POSTGRES` in
  `kaxbot/core/_drivers/__init__.py`, mapped to `JsonDriver` in
  `kaxbot/core/_drivers/json.py` by default or `PostgresDriver` in
  `kaxbot/core/_drivers/postgres/postgres.py` + `ddl.sql`) is selected per
  instance in `kaxbot-setup` (`kaxbot/setup.py::get_storage_type` or
  `--backend json|postgres`) and can be migrated via `kaxbot-setup convert`;
  runtime flags for `kaxbot` live in `kaxbot/core/_cli.py::parse_cli_flags`
  (there is no `--storage` flag). PostgreSQL requires the `[postgres]` extra
  (`requirements/extra-postgres.txt` via `setup.py`); `_mongo.py` is a dead
  driver kept solely for legacy migration/error reporting. `apsw` is not a
  `Config` backend — it backs `APSWConnectionWrapper` in
  `kaxbot/core/utils/dbtools.py`, used by `Audio` for its local SQLite cache
  and playlist database (`Audio.db`).
- **Two command systems coexist.** Prefix and hybrid commands live in
  `kaxbot/core/commands/`, application commands in `kaxbot/core/app_commands/`
  and `kaxbot/core/tree.py`. A single cog may register both; when adding a
  dual-mode feature, keep both paths in sync.
- **i18n.** `Translator` and `cog_i18n` come from `kaxbot.core.i18n`; modules
  bind `_ = Translator("CogName", __file__)` (and decorate cog classes with
  `@cog_i18n(_)`). English (`en-US`) is the source language, and `.pot`
  catalogs are extracted via `make gettext`. Do not emit raw string literals
  from code paths users can see.
- **Bot output hygiene.** Messages sent to Discord must not contain native
  Unicode emoji; use custom `<:name:id>` / `<a:name:id>` tokens instead.
- **Logging.** Use namespaced loggers (`logging.getLogger("kaxbot.…")` or
  `red_commons.logging.getLogger("kaxbot.…")`); never log through the root
  logger.
- **Downloader test fixture.** `tests/core/_downloader/*` run against a
  crafted git repository fast-imported from
  `kaxbot/pytest/downloader_testrepo.export`. That repo contains *intentional*
  short-SHA collisions: branches `ambiguous_1` and `ambiguous_2` point at two
  commits sharing the 8-hex-character prefix `179c8af6`, and annotated tag
  `ambiguous_tag_66387` collides on prefix `7575` (`75751ad5`) with the
  `ambiguous_with_tag` branch's commit. Git tests assert against exact
  `rev-parse` error output, so do not "tidy" those collisions. If you must
  rework the fixture, import/edit the repo with `tools/edit_testrepo.py`
  (`python tools/edit_testrepo.py import <dir>`), re-export with
  `python tools/edit_testrepo.py export <dir> --yes`, and update every SHA
  referenced in `tests/core/_downloader/*.py` and
  `kaxbot/pytest/downloader_testrepo.md`.
- **Third-party PyPI & artifact names.** `Red-Commons` (imported as
  `red_commons`), `Red-Lavalink` (imported as `lavalink`), and `redbot-update`
  (imported as `redbot_update`) are the canonical upstream project names of
  external libraries this project depends on (`requirements/base.in`,
  `requirements/base.txt`), while `Kaxcav/Lavalink-Jars` in
  `kaxbot/cogs/audio/manager.py` (overridable via `KAXBOT_LAVALINK_JAR_URL`)
  hosts the sovereign `+red.N` `Lavalink.jar` builds paired with `Red-Lavalink`.
  Keep those third-party PyPI package names intact.

## Development conventions

- Commit messages: imperative mood, subject ≤ 72 chars, no emoji.
- Tests must stay offline, without a live Discord token or network access.
- New public API gets a docstring in the existing Sphinx (`napoleon` / NumPy)
  style.
- Place tests under `tests/core/` and `tests/cogs/` mirroring `kaxbot/`;
  shared fixtures belong in `kaxbot/pytest/`.
- Bump the version only in release commits (`_VERSION` in `kaxbot/__init__.py`
  and `CHANGES.rst`; `docs/conf.py` imports `__version__` from `kaxbot.core`).
- `docs/cmmi/organograma.json` is the canonical Dual-Plane WBS source, paired
  with `docs/cmmi/specs/*.feature`; Fábrica pre-commit hooks run
  `gates --scope alterados` and `organograma reconcile`.

## Where work is heading

See [ROADMAP.md](ROADMAP.md) for the prioritized backlog.
