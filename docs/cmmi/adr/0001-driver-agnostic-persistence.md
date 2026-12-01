# ADR-0001: Driver-agnostic persistence and dual command registration

- **Status:** accepted
- **Date:** 2026-08-11
- **Requirements:** @REQ-CORE-001, @REQ-PKG-001, @REQ-TEST-001

## Context

KaxBot instances range from single-server home bots to multi-guild
production deployments. Persistence must work identically across them
without cog code knowing which backend is active, and every user-facing
capability must be reachable through both prefix commands and Discord
application commands.

## Decision

1. All state flows through `Config` (namespaced JSON documents) or
   `data_manager` (per-cog/per-user files). The concrete store is selected
   per instance at setup time (JSON by default, optional PostgreSQL) and
   cogs never open Config database files or issue SQL directly (`apsw` is
   only used by the Audio cog via `core/utils/dbtools.py` for its local
   SQLite cache).
2. Prefix commands live in `core/commands/`, application commands in
   `core/app_commands/`; a cog registers both surfaces and keeps them in
   sync. Cross-cog coordination happens only through `Config`,
   `data_manager` or dispatched events — cogs never import each other.

## Consequences

- Adding a new storage backend is a driver-level change only.
- Every feature ships two code paths that must be updated together; the
  offline test suite (`tests/`) asserts both dispatch surfaces stay wired.
