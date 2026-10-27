# KaxBot — canonical REQM/RD specification
# Source of truth: docs/cmmi/organograma.json (Dual-Plane WBS)

Feature: KaxBot modular Discord bot framework
  KaxBot is a fully modular Discord bot framework shipping a single Python
  package with a dual-mode command system (prefix + application commands),
  a driver-agnostic persistent data layer and built-in cogs covering music,
  moderation, economy, trivia and streams.

  @REQ-KAXBOT-001 @node:root-kaxbot @priority:critical
  Scenario: Framework ships as a dual-command Discord bot runtime
    Given a KaxBot instance configured with a storage driver
    When the bot loads its core cogs at startup
    Then both the prefix and the application command paths dispatch commands
    And persistent state round-trips through the active driver

  @REQ-CI-001 @node:sub-github @priority:high
  Scenario: CI verifies lint, style and test gates on every change
    Given a push or pull request against main
    When the lint_python and tests workflows run
    Then black, flake8 and pytest gates report their status
    And the labeler assigns labels by changed path

  @REQ-DOCS-001 @node:sub-docs @priority:medium
  Scenario: Sphinx documentation site builds from source
    Given the docs tree with its Sphinx configuration
    When the documentation build runs
    Then the API reference, user guides and core data statement render
    And every canonical link points to kaxbot.readthedocs.io

  @REQ-CORE-001 @node:sub-kaxbot @priority:critical
  Scenario: Core runtime loads cogs without cross-cog imports
    Given the kaxbot package with its built-in cogs
    When a cog registers prefix and slash commands
    Then both command systems stay in sync
    And cogs coordinate only through Config, data_manager or dispatched events

  @REQ-DEPS-001 @node:sub-requirements @priority:high
  Scenario: Pinned requirements install under a supported Python
    Given the split requirements files for base, extra-test and extra-style
    When pip installs them into a CPython 3.11 virtualenv
    Then every pin resolves and imports cleanly
    And the third-party identifiers Red-Commons and Red-Lavalink remain intact

  @REQ-PKG-001 @node:sub-root-files @priority:medium
  Scenario: Project packaging exposes version 1.0.0
    Given the setup.py and pyproject.toml metadata
    When kaxbot --version runs from the console script
    Then it prints Current Version: 1.0.0
    And the setup entrypoint launches the Textual configuration wizard

  @REQ-SCHEMA-001 @node:sub-schema @priority:medium
  Scenario: Cog metadata validates against JSON schemas
    Given a cog repository exposing info.json files
    When the downloader validates them against the schema directory
    Then valid cogs satisfy the kax_cog.schema.json contract
    And reserved compatibility tags match the kax-X.Y-ready pattern

  @REQ-TEST-001 @node:sub-tests @priority:critical
  Scenario: Offline test suite passes without network or token
    Given the tests tree mirroring the kaxbot tree
    When pytest runs against the full suite
    Then every suite passes offline
    And no suite requires a live Discord token

  @REQ-TOOLS-001 @node:sub-tools @priority:low
  Scenario: Developer tooling drives the release workflow
    Given the release helper running on branch main
    When a release commit bumps the 1.x version line
    Then changelog and release branch names follow the de-prefixed scheme
    And the git config section is named kax-release-helper
