Feature: KaxBot production hardening, sovereign Lavalink mirror, GitHub version check, env API hydration and dual-mode slash commands
  KaxBot runs cleanly in production and on Railway with PostgreSQL 16, managed
  Lavalink from Kaxcav/Lavalink-Jars, GitHub Releases version checks, automatic
  environment-variable API token hydration and native hybrid slash commands.

  @REQ-PG-001 @node:sub-kaxbot @priority:critical
  Scenario: PostgreSQL DDL, driver toggle and container runtime execute end-to-end
    Given PostgresDriver with ddl.sql and drop_ddl.sql and Railway container scripts
    When Config operations run against PostgreSQL 16 or KAXBOT_STORAGE_TYPE=postgres is set
    Then kax_config and kax_utils schemas and kax_config.toggle execute without error
    And Dockerfile installs asyncpg while entrypoint configures postgres from env vars
    And entrypoint imports existing JSON data into PostgreSQL once, with rollback on failure

  @REQ-AUDIO-001 @node:sub-kaxbot @priority:critical
  Scenario: Managed Lavalink downloads from Kaxcav/Lavalink-Jars with env override
    Given Audio ServerManager with pinned JAR_VERSION 3.7.13+red.5
    When the managed node resolves its Lavalink.jar download URL
    Then it defaults to Kaxcav/Lavalink-Jars release 3.7.13+red.5 returning HTTP 200
    And KAXBOT_LAVALINK_JAR_URL overrides the download URL when set

  @REQ-VER-001 @node:sub-kaxbot @priority:high
  Scenario: Version check queries GitHub Releases cleanly without PyPI errors
    Given KaxBot is not published on PyPI and KAXBOT_SIMPLE_API_URL is unset
    When fetch_latest_version runs during startup or info command
    Then it queries Kaxcav/KaxBot GitHub Releases and treats missing releases as current version without error logs
    And setting KAXBOT_SIMPLE_API_URL preserves PEP 691 Simple API behavior

  @REQ-SLASH-001 @node:sub-kaxbot @priority:high
  Scenario: Built-in cogs expose native hybrid slash commands in dual-mode
    Given Core and built-in cogs (General, ModLog, Warnings, Reports, Streams)
    When KaxBot loads its cogs at startup
    Then hybrid commands register in both prefix commands and KaxTree application commands
    And KAXBOT_AUTO_ENABLE_SLASH enables and syncs registered slash commands automatically when set

  @REQ-ENVAPI-001 @node:sub-kaxbot @priority:high
  Scenario: Shared API tokens hydrate from environment variables without [p]set api
    Given environment variables for Spotify, YouTube, Twitch, Kick, GIPHY, Imgur or KAXBOT_API_*
    When cogs call get_shared_api_tokens or the bot initializes Config
    Then missing tokens are populated from environment variables while preserving explicit [p]set api values