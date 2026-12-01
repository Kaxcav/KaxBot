import re
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import kaxbot.core._drivers.postgres.postgres as pg_module
from kaxbot.core._drivers.base import ConfigCategory, IdentifierData
from kaxbot.core._drivers.postgres.postgres import PostgresDriver

_PG_DIR = Path(pg_module.__file__).resolve().parent
_DDL_SQL = _PG_DIR / "ddl.sql"
_DROP_DDL_SQL = _PG_DIR / "drop_ddl.sql"
_POSTGRES_PY = _PG_DIR / "postgres.py"


def test_postgres_ddl_schemas_and_routines_match_driver():
    """@REQ-PG-001: DDL/drop scripts and PostgresDriver must agree on kax_config/kax_utils."""
    ddl = _DDL_SQL.read_text(encoding="utf-8")
    drop_ddl = _DROP_DDL_SQL.read_text(encoding="utf-8")
    driver_src = _POSTGRES_PY.read_text(encoding="utf-8")

    assert re.search(r"\bred_(?:config|utils)\b", ddl) is None
    assert re.search(r"\bred_(?:config|utils)\b", drop_ddl) is None

    assert "CREATE SCHEMA IF NOT EXISTS kax_config;" in ddl
    assert "CREATE SCHEMA IF NOT EXISTS kax_utils;" in ddl
    assert "SELECT kax_config.delete_all_schemas();" in drop_ddl
    assert "DROP SCHEMA IF EXISTS kax_config CASCADE;" in drop_ddl
    assert "DROP SCHEMA IF EXISTS kax_utils CASCADE;" in drop_ddl

    referenced_symbols = set(re.findall(r"\bkax_config\.([a-z_]+)\b", driver_src))
    assert referenced_symbols == {"get", "set", "clear", "inc", "toggle", "kaxbot_cogs"}

    for symbol in referenced_symbols | {"delete_all_schemas"}:
        assert f"kax_config.{symbol}" in ddl

    jsonb_set2_calls = [
        call
        for call in re.findall(r"kax_utils\.jsonb_set2\(([^;]+)\);", ddl, flags=re.DOTALL)
        if "target jsonb" not in call
    ]
    assert len(jsonb_set2_calls) == 7
    for call in jsonb_set2_calls:
        assert "VARIADIC id_data.identifiers" in call

    for fn_name in ("inc", "toggle"):
        fn_block = ddl.split(f"kax_config.{fn_name}(")[1].split("$$;")[0]
        fn_calls = re.findall(r"kax_utils\.jsonb_set2\(([^;]+)\);", fn_block, flags=re.DOTALL)
        assert len(fn_calls) == 2
        for fn_call in fn_calls:
            assert "to_jsonb(result)" in fn_call
            assert "VARIADIC id_data.identifiers" in fn_call

    extend_sig = ddl.split("kax_config.extend(")[1].split("LANGUAGE 'plpgsql'")[0]
    assert "new_value jsonb" in extend_sig
    assert "default_value jsonb" in extend_sig


async def test_postgres_driver_toggle_invokes_sql_toggle(monkeypatch):
    """@REQ-PG-001: PostgresDriver.toggle must call kax_config.toggle($1, $2), not inc."""
    mock_pool = MagicMock()
    mock_pool.fetchval = AsyncMock(return_value=True)
    monkeypatch.setattr(PostgresDriver, "_pool", mock_pool)

    driver = PostgresDriver("Economy", "987654321")
    ident = IdentifierData(
        "Economy",
        "987654321",
        ConfigCategory.GLOBAL,
        (),
        ("enabled",),
        0,
    )

    result = await driver.toggle(ident, False)

    assert result is True
    mock_pool.fetchval.assert_awaited_once_with(
        "SELECT kax_config.toggle($1, $2)",
        ("Economy", "987654321", ConfigCategory.GLOBAL, ["0"], ["enabled"], 1, False),
        False,
    )
