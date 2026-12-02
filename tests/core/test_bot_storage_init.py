import argparse
from unittest.mock import AsyncMock, MagicMock

import kaxbot.core.bot as bot_module
from kaxbot.core._drivers.postgres.postgres import PostgresDriver


async def test_create_bot_initializes_driver_before_reading_core_config(monkeypatch):
    """@REQ-PG-BOOT: _create_bot must not read config through an uninitialized driver."""
    order = []

    class FakeDriver:
        @classmethod
        async def initialize(cls, **storage_details):
            order.append(("initialize", storage_details))

    async def intents_all():
        order.append(("config-read", None))
        return {}

    fake_config = MagicMock()
    fake_config.intents.all = intents_all

    monkeypatch.setattr(bot_module._drivers, "get_driver_class", lambda: FakeDriver)
    monkeypatch.setattr(bot_module.data_manager, "storage_details", lambda: {"dsn": "x"})
    monkeypatch.setattr(bot_module, "_get_core_config", lambda: fake_config)
    monkeypatch.setattr(bot_module, "KaxBot", MagicMock(return_value="bot"))

    flags = argparse.Namespace(privileged_intents={}, disable_intent=[])
    assert await bot_module._create_bot(flags) == "bot"
    assert [step for step, _ in order] == ["initialize", "config-read"]
    assert order[0][1] == {"dsn": "x"}


async def test_postgres_initialize_is_idempotent(monkeypatch):
    """A second initialize() must reuse the live pool instead of opening another one."""
    existing = object()
    create_pool = AsyncMock()
    monkeypatch.setattr(PostgresDriver, "_pool", existing)
    monkeypatch.setattr(
        "kaxbot.core._drivers.postgres.postgres.asyncpg",
        MagicMock(create_pool=create_pool),
    )
    await PostgresDriver.initialize(dsn="postgresql://unused")
    create_pool.assert_not_called()
    assert PostgresDriver._pool is existing
