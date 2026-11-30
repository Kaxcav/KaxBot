# Roadmap

Backlog for KaxBot after the 1.0.0 release. Items are ordered by priority;
each is scoped to be picked up and verified within a single working session.

## P0 — 1.0.x hardening

1. **PostgreSQL driver parity.** Audit `kaxbot/core/_drivers/_postgres.py`
   against `_apsw.py` behavior: transaction boundaries, backup/restore
   round-trips, and the `kax_delete_data_for_user` code path. Add a
   PostgreSQL-backed pytest profile (service container in CI) and run the
   full core suite against both drivers. Any behavioral drift becomes a bug
   ticket with a failing test first.
2. **CI hardening.** The GitHub Actions matrix currently covers Python
   3.10/3.11. Add a lint gate (black `--check` + flake8) on PRs, split the
   downloader git-integration suite into its own job (it is the slowest and
   most flaky one), and fail the build on any docs warning (`-W` is already
   set — keep it).
3. **Docs polish.** Fix the remaining admonitions left over from early
   versions, verify every install guide against a clean machine (Linux
   systemd, Windows batch, macOS LaunchDaemon autostart included), and wire
   the published docs to `kaxbot.readthedocs.io`.

## P1 — 1.1 features

4. **Web dashboard.** A small local web panel (FastAPI + htmx, no JS
   framework) showing: connected instances, loaded cogs and their config
   summary, audio queue state, and download/repo health. Token-authenticated,
   bound to 127.0.0.1 by default, optional launch flag.
5. **Slash-command parity.** Migrate the remaining prefix-only surfaces
   (streams, reports, warnings, modlog lookups) to application commands.
   Keep help text sourced once (shared formatter) so prefix and slash output
   never diverge.
6. **Audio cleanup.** Deprecate pre-1.0 playlist storage blobs: one-shot
   migration on load with a checksummed backup of the original file, then
   remove the legacy reader behind a deprecation window.

## P2 — later

7. **Performance.** Benchmark the economy and trivia hot paths under a
   concurrent message flood; evaluate pooled apsw read connections and
   cheaper cooldown bookkeeping. Document baseline numbers in `docs/`.
8. **Plugin ecosystem tooling.** Ship `tools/publish_cog.py` (validate
   `info.json` against `schema/`, zip, sign) and document the cog board
   workflow on `cogboard.kaxbot.dev`.
