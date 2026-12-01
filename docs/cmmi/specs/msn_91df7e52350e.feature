Feature: KaxBot modular Discord bot framework
  KaxBot is a fully modular Discord bot framework shipping a single Python
  package with a dual-mode command system (prefix + application commands),
  a driver-agnostic persistent data layer and built-in cogs covering music,
  moderation, economy, trivia and streams.

  @REQ-PG-001 @node:sub-kaxbot @priority:critical
  Scenario: PostgreSQL DDL and driver align on kax_config and kax_utils schemas
    Given the PostgreSQL driver and its DDL and drop scripts
    When PostgresDriver initializes or tears down its schema and executes Config operations
    Then ddl.sql and drop_ddl.sql create and drop kax_config and kax_utils with zero legacy schema names
    And PostgresDriver.toggle invokes kax_config.toggle rather than kax_config.inc

  @REQ-AUDIO-001 @node:sub-kaxbot @priority:critical
  Scenario: Managed Lavalink node resolves a live JAR URL with optional env override
    Given the Audio ServerManager with its pinned JAR_VERSION
    When the managed node resolves its Lavalink.jar download URL
    Then it defaults to the Cog-Creators/Lavalink-Jars release matching JAR_VERSION
    And KAXBOT_LAVALINK_JAR_URL overrides the download URL when set