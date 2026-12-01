# Roadmap

Backlog for KaxBot after the 1.0.0 release. Items are ordered by priority;
each is scoped to be picked up and verified within a single working session.

## P0 — 1.0.x hardening

1. **PostgreSQL driver parity.** `tox -e postgres` and the `tox-postgres` job
   in `.github/workflows/tests.yml` already run the existing test suite against
   PostgreSQL 16 (`KAXBOT_STORAGE_TYPE=postgres`), but migration,
   backup/restore, and user-data deletion paths have no parity coverage yet.
   Audit `kaxbot/core/_drivers/postgres/postgres.py` (and `ddl.sql`) against
   `kaxbot/core/_drivers/json.py` across transaction boundaries,
   `do_migration`, `create_backup` / `RestoreInfo` round-trips, and the
   `kax_delete_data_for_user` code path, adding tests that run under both
   `JSON` and `Postgres` backends. Any behavioral drift becomes a bug ticket
   with a failing test first.
2. **CI hardening.** `.github/workflows/tests.yml` already covers Python
   3.10/3.11 tests, `tox -e style` (`black --check --diff`), `tox -e docs`
   (with `-W` failing on Sphinx warnings), and `tox-postgres`, while
   `.github/workflows/lint_python.yaml` gates PRs and pushes with
   `flake8 --select=E9,F7,F82`. Replace the legacy git-tarball `flake8` 3.7.9
   install in `lint_python.yaml` with a pinned PyPI release in
   `requirements/extra-style.in`, split `tests/core/_downloader` into its own
   CI job (real `git` subprocesses make it the slowest suite), move
   `codeql-analysis.yml` off Python 3.8 onto 3.11 on `ubuntu-24.04`, and keep
   `-W` enforced on docs builds.
3. **Docs polish.** Fix the remaining stale version references, filenames, and
   admonitions in `docs/` (such as `3.2` in `docs/guide_publish_cogs.rst`,
   `3.6.0` in `docs/install_guides/opensuse-leap-15.rst`, and
   `start_redbot.bat` in `docs/autostart_windows.rst`), verify every install
   and autostart guide against a clean machine (Linux systemd, Windows batch,
   macOS LaunchDaemon included), and verify the `.readthedocs.yml` build and
   publication on `kaxbot.readthedocs.io`.

## P1 — 1.1 features

4. **Web dashboard.** A small local web panel (FastAPI + htmx, no JS
   framework) showing: connected instances, loaded cogs and their config
   summary, audio queue state, and download/repo health. Token-authenticated,
   bound to 127.0.0.1 by default, optional launch flag.
5. **Slash-command parity.** Core already ships `kaxbot.core.app_commands` and
   `hybrid_command` / `hybrid_group`, while all 18 built-in cogs currently
   register prefix commands only. Migrate the first wave of built-in surfaces
   (`streams`, `reports`, `warnings`, `modlog` lookups) to hybrid/application
   commands, keeping help text sourced once so prefix and slash output never
   diverge.
6. **Audio cleanup.** Active playlists already live in `Audio.db`
   (`PlaylistWrapper`), while `data_schema_migration` and `PlaylistCompat23`
   still run legacy schema `< 3` `Config` playlist readers on startup. Take a
   checksummed backup before running the one-shot legacy `Config` migration on
   load, then deprecate and remove `PlaylistCompat23` and the `< 3` migration
   branches behind a deprecation window.

## P2 — later

7. **Performance.** Benchmark the `economy` (`core/bank.py`) and `trivia` hot
   paths under a concurrent message flood; evaluate `Config` / `JsonDriver`
   read-copy and write-coalescing overhead (`json.py` deep-copies on every
   `get` and rewrites + `fsync`s the full cog file on every `set`, or `orjson`
   serialization) alongside cheaper command cooldown bookkeeping. Document
   baseline numbers in `docs/`.
8. **Plugin ecosystem tooling.** Ship `tools/publish_cog.py` (validate
   `info.json` against `schema/kax_cog.schema.json` and
   `schema/kax_cog_repo.schema.json`, zip, sign) and document the cog board
   workflow on `cogboard.kaxbot.dev`.
