.. KaxBot changelogs

.. KAXBOT-CHANGELOG-BEGIN: 1.0.0
.. KAXBOT-CHANGELOG-RELEASE-DATE: 2026-11-30

KaxBot 1.0.0 (2026-11-30)
=========================

First stable release.

.. changelog-contributors::

    kaxcav

Highlights
----------

- Core command framework: tree-based command parsing, global checks, permission
  system and full i18n support.
- Modular cog system with runtime installation and updating from git
  repositories (``[p]repo`` / ``[p]cog`` commands).
- Built-in cogs: admin, alias, audio, cleanup, custom commands, downloader,
  economy, filter, general, image, locales, mod, modlog, mutes, permissions,
  reports, streams, trivia and warnings.
- Storage: JSON by default, optional PostgreSQL driver (``apsw`` is used by the Audio cog for its local SQLite cache).
- Audio playback through a Lavalink v4 gateway with playlists, filters and
  equaliser support.
- Interactive TUI configuration and ``kaxbot-setup`` instance wizard.
- Application commands (slash commands), buttons and select menus wired into
  the command framework.
- Per-cog data ownership APIs (``kax_delete_data_for_user``) for GDPR-style
  data export and deletion.

Improvements
------------

- Reworked privileged-intent handling; the bot now warns explicitly when
  starting without required intents.
- ``[p]pagify`` no longer overflows pages when escaping mass mentions.
- Hardened GitHub Actions workflows against zizmor findings; third-party
  actions are pinned by lock file.
- Dependency bumps: discord.py 2.7, aiohttp 3.9, textual 6.2, orjson, zstandard.

KaxBot 0.5.0 (2026-10-19)
=========================

.. changelog-contributors::

    kaxcav

- Audio subsystem: Lavalink v4 gateway integration, track queues, playlists,
  volume/loop/shuffle controls, filters and equaliser.
- Image generation cog backed by GPT-image models (API token via shared API
  tokens).
- Streams cog: live stream alerts with rich embeds.
- Economy suite: bank, gambling commands, daily rewards, leaderboards.

KaxBot 0.1.0 (2026-08-24)
=========================

.. changelog-contributors::

    kaxcav

- Initial core framework: command parsing, checks, errors, Config and data
  manager.
- CLI entry points (``kaxbot``, ``kaxbot-setup``) and instance wizard.
- Cog loader, downloader and repository management.
- Moderation basics: kick/ban/tempban/slowmode/purge and modlog.
