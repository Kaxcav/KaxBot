import json
from typing import List, Tuple

import pytest

import kaxbot.core._config as config_module
import kaxbot.core._storage_import as storage_import
from kaxbot.core import data_manager
from kaxbot.core._drivers import BackendType, get_driver_class
from kaxbot.core._storage_import import (
    MARKER_FILE_NAME,
    ImportResult,
    import_json_to_postgres,
)


class FakePostgresDriver:
    """In-memory stand-in for PostgresDriver's class-level API used by the import."""

    cogs: List[Tuple[str, str]] = []
    calls: List[str] = []

    @classmethod
    def reset(cls, cogs=()):
        cls.cogs = list(cogs)
        cls.calls = []

    @classmethod
    async def initialize(cls, **storage_details):
        cls.calls.append("initialize")

    @classmethod
    async def teardown(cls):
        cls.calls.append("teardown")

    @classmethod
    async def delete_all_data(cls, **kwargs):
        cls.calls.append("delete_all_data")
        cls.cogs = []

    @classmethod
    async def aiter_cogs(cls):
        for cog in list(cls.cogs):
            yield cog


@pytest.fixture()
def fake_pg(monkeypatch):
    FakePostgresDriver.reset()
    real_json = get_driver_class(BackendType.JSON)

    def _get_driver_class(backend):
        return real_json if backend is BackendType.JSON else FakePostgresDriver

    monkeypatch.setattr(storage_import, "get_driver_class", _get_driver_class)
    return FakePostgresDriver


@pytest.fixture()
def json_data_path(tmp_path):
    core = tmp_path / "core"
    core.mkdir()
    (core / "settings.json").write_text(
        json.dumps({"0": {"GLOBAL": {"prefix": ["?"]}}}), encoding="utf-8"
    )
    return tmp_path


def _fake_migrate(target_cogs):
    async def _migrate(cur_cls, new_cls):
        assert data_manager.basic_config["STORAGE_TYPE"] == BackendType.JSON.value
        new_cls.cogs.extend(target_cogs)

    return _migrate


async def test_import_copies_data_and_writes_marker(fake_pg, json_data_path, monkeypatch):
    """@REQ-PG-001: JSON data is imported once and a marker records the finished import."""
    monkeypatch.setattr(config_module, "migrate", _fake_migrate([("Core", "0"), ("Economy", "1")]))
    previous = data_manager.basic_config

    result = await import_json_to_postgres(json_data_path)

    assert result is ImportResult.IMPORTED
    marker = json.loads((json_data_path / MARKER_FILE_NAME).read_text(encoding="utf-8"))
    assert marker["cogs"] == ["Core", "Economy"]
    assert data_manager.basic_config is previous
    assert fake_pg.calls[-1] == "teardown"

    assert await import_json_to_postgres(json_data_path) is ImportResult.ALREADY_IMPORTED
    assert await import_json_to_postgres(json_data_path, force=True) is (
        ImportResult.ALREADY_IMPORTED
    )


async def test_import_skips_folder_without_json_data(fake_pg, tmp_path):
    """@REQ-PG-001: A data path without core/settings.json is left alone."""
    assert await import_json_to_postgres(tmp_path) is ImportResult.NO_JSON_DATA
    assert fake_pg.calls == []
    assert not (tmp_path / MARKER_FILE_NAME).exists()


async def test_import_refuses_to_overwrite_existing_postgres_data(
    fake_pg, json_data_path, monkeypatch
):
    """@REQ-PG-001: Existing PostgreSQL data is never overwritten without --force."""
    fake_pg.reset(cogs=[("Core", "0")])

    async def _must_not_run(*args):
        raise AssertionError("migrate must not run when the target has data")

    monkeypatch.setattr(config_module, "migrate", _must_not_run)

    result = await import_json_to_postgres(json_data_path)

    assert result is ImportResult.TARGET_NOT_EMPTY
    assert "delete_all_data" not in fake_pg.calls
    assert fake_pg.cogs == [("Core", "0")]
    assert not (json_data_path / MARKER_FILE_NAME).exists()


async def test_import_force_wipes_existing_postgres_data(fake_pg, json_data_path, monkeypatch):
    """@REQ-PG-001: --force replaces existing PostgreSQL data with the JSON data."""
    fake_pg.reset(cogs=[("Stale", "9")])
    monkeypatch.setattr(config_module, "migrate", _fake_migrate([("Core", "0")]))

    result = await import_json_to_postgres(json_data_path, force=True)

    assert result is ImportResult.IMPORTED
    assert fake_pg.cogs == [("Core", "0")]
    assert fake_pg.calls.index("delete_all_data") < len(fake_pg.calls) - 1


async def test_import_failure_rolls_back_postgres(fake_pg, json_data_path, monkeypatch):
    """@REQ-PG-001: A failed import leaves PostgreSQL empty and writes no marker."""

    async def _broken_migrate(cur_cls, new_cls):
        new_cls.cogs.append(("Core", "0"))
        raise RuntimeError("connection lost")

    monkeypatch.setattr(config_module, "migrate", _broken_migrate)
    previous = data_manager.basic_config

    with pytest.raises(RuntimeError, match="connection lost"):
        await import_json_to_postgres(json_data_path)

    assert fake_pg.cogs == []
    assert "delete_all_data" in fake_pg.calls
    assert fake_pg.calls[-1] == "teardown"
    assert data_manager.basic_config is previous
    assert not (json_data_path / MARKER_FILE_NAME).exists()


async def test_import_force_token_reimports_once_per_token(fake_pg, json_data_path, monkeypatch):
    """@REQ-PG-001: A new force token repeats a finished import exactly once."""
    monkeypatch.setattr(config_module, "migrate", _fake_migrate([("Core", "0")]))
    assert await import_json_to_postgres(json_data_path) is ImportResult.IMPORTED
    marker_path = json_data_path / MARKER_FILE_NAME
    assert json.loads(marker_path.read_text(encoding="utf-8"))["force_token"] is None

    fake_pg.reset(cogs=[("Stale", "9")])
    monkeypatch.setattr(config_module, "migrate", _fake_migrate([("Fresh", "1")]))

    assert await import_json_to_postgres(json_data_path, force_token="1") is (
        ImportResult.IMPORTED
    )
    assert fake_pg.cogs == [("Fresh", "1")]
    assert "delete_all_data" in fake_pg.calls
    assert json.loads(marker_path.read_text(encoding="utf-8"))["force_token"] == "1"

    fake_pg.reset(cogs=[("Live", "2")])
    assert await import_json_to_postgres(json_data_path, force_token="1") is (
        ImportResult.ALREADY_IMPORTED
    )
    assert fake_pg.cogs == [("Live", "2")]
    assert "delete_all_data" not in fake_pg.calls


async def test_import_force_token_reads_legacy_marker(fake_pg, json_data_path, monkeypatch):
    """@REQ-PG-001: A marker written before force tokens existed still allows one re-import."""
    (json_data_path / MARKER_FILE_NAME).write_text(
        json.dumps({"imported_at": "2026-12-02T14:59:00+00:00", "cogs": ["Core"]}),
        encoding="utf-8",
    )
    fake_pg.reset(cogs=[("Stale", "9")])
    monkeypatch.setattr(config_module, "migrate", _fake_migrate([("Core", "0")]))

    assert await import_json_to_postgres(json_data_path) is ImportResult.ALREADY_IMPORTED
    assert await import_json_to_postgres(json_data_path, force_token="1") is (
        ImportResult.IMPORTED
    )
    assert fake_pg.cogs == [("Core", "0")]
