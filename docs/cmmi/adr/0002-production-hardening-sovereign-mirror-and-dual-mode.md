---
adr_id: ADR-0002
id: ADR-0002
title: "Production Hardening: PostgreSQL 16 Container Support, Sovereign Lavalink Mirror, GitHub Releases Version Check, Env API Hydration & Dual-Mode Hybrid Slash Commands"
status: Accepted
date: 2026-12-01
requirements:
  - "@REQ-PG-001"
  - "@REQ-AUDIO-001"
  - "@REQ-VER-001"
  - "@REQ-SLASH-001"
  - "@REQ-ENVAPI-001"
forbidden_edges: []
---

# ADR-0002 — Production Hardening, Sovereign Mirrors, Headless Railway Config & Dual-Mode Slash Commands

## Context
Post-rebrand production audit of KaxBot 1.0.0 identified two critical runtime blockers and three operational gaps:
1. PostgreSQL DDL/driver schema alignment (`kax_config` / `kax_utils` + `kax_config.toggle`) and container runtime support (`Dockerfile` lacked `[postgres]` extra `asyncpg`, and `docker/entrypoint.sh` hardcoded `--backend json` even when `DATABASE_URL` / `KAXBOT_STORAGE_TYPE=postgres` was provided on Railway).
2. Audio managed Lavalink node pointed to `KAXCAV/Lavalink-Jars` before the sovereign repository existed (404).
3. Startup version check queried `pypi.org/simple/KaxBot` (not published on PyPI), logging `ERROR: Failed to fetch latest version information from PyPI.` on every startup.
4. Although `kaxbot.core.app_commands`, `KaxTree`, and `hybrid_command` / `hybrid_group` were shipped in core, zero built-in cogs registered hybrid/slash commands.
5. Cogs requiring external API credentials (`Audio` Spotify/YouTube/AudioDB, `Streams` Twitch/YouTube/Kick, `Image` Imgur/GIPHY) required interactive `[p]set api` in Discord with no environment-variable hydration for headless deployments.

## Architectural Decisions
1. **PostgreSQL 16 Full-Stack Support (`@REQ-PG-001`):**
   - Keep `ddl.sql`, `drop_ddl.sql`, and `PostgresDriver` strictly aligned on `kax_config` / `kax_utils` and `kax_config.toggle`.
   - Install `.[postgres]` in `Dockerfile` (`asyncpg` bundled) and enhance `docker/entrypoint.sh` + `PostgresDriver` to support `KAXBOT_STORAGE_TYPE=postgres` and Railway's `DATABASE_URL` (`postgresql://...` mapped to `PGHOST`/`PGPORT`/`PGUSER`/`PGPASSWORD`/`PGDATABASE` when `PG*` vars are unset).
2. **Sovereign Lavalink Mirror (`@REQ-AUDIO-001`):**
   - Host `Lavalink.jar` (`3.7.13+red.5`, SHA-256 `64411785e471e926a2329af600563d6fc2a33428ab2c8f6705dab358460a9bbc`) on `https://github.com/Kaxcav/Lavalink-Jars/releases/download/3.7.13+red.5/Lavalink.jar` as the canonical `ServerManager.LAVALINK_DOWNLOAD_URL`, while honoring `KAXBOT_LAVALINK_JAR_URL` when set.
3. **GitHub Releases Version Check (`@REQ-VER-001`):**
   - When `KAXBOT_SIMPLE_API_URL` is explicitly configured, preserve PEP 691 Simple Repository API semantics for private indexes and updater tests.
   - By default (`KAXBOT_SIMPLE_API_URL` unset), query `https://api.github.com/repos/Kaxcav/KaxBot/releases` (overridable via `KAXBOT_RELEASES_API_URL`). If no release is published yet (`[]` or `404`), return the running `Version(__version__)` cleanly without logging errors.
4. **First-Wave Dual-Mode Hybrid Slash Commands (`@REQ-SLASH-001`):**
   - Upgrade core `ping` / `info` and built-in user-facing lookup/utility commands in `General` (`roll`, `flip`, `8ball` -> slash `8ball`/`eightball`, `lmgtfy`, `urban`, `serverinfo`, `userinfo`), `ModLog` (`case`, `casesfor`, `listcases`, `reason`), `Warnings` (`mywarnings`, `warnings`), `Reports` (`report`), and `Streams` (`twitchstream`, `youtubestream`) to `@commands.hybrid_command` so both prefix and Discord slash invocations share a single implementation and help text.
   - Support `KAXBOT_AUTO_ENABLE_SLASH=1` to automatically enable registered global slash commands in `KaxTree` (and sync on ready when `KAXBOT_AUTO_SYNC_SLASH=1`) for zero-click headless deployments while preserving KaxBot's opt-in `[p]slash enable` default.
5. **Non-Destructive Environment API Token Hydration (`@REQ-ENVAPI-001`):**
   - Resolve environment tokens from both generic `KAXBOT_API_<SERVICE>__<KEY>` variables (plus `KAXBOT_API_TOKENS_JSON`) and ergonomic service variables (`SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `YOUTUBE_API_KEY`, `TWITCH_CLIENT_ID`, `TWITCH_CLIENT_SECRET`, `KICK_CLIENT_ID`, `KICK_CLIENT_SECRET`, `GIPHY_API_KEY`, `IMGUR_CLIENT_ID`, `AUDIODB_API_KEY`).
   - Hydrate missing keys into `SHARED_API_TOKENS` on startup and fall back in `KaxBot.get_shared_api_tokens()` without overwriting credentials explicitly configured via `[p]set api`.
