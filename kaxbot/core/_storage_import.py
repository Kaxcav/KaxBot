"""One-shot import of a JSON-backend data folder into the PostgreSQL backend.

Used by ``kaxbot-setup import-json`` and by the container entrypoint so that a
deploy which switches from JSON to PostgreSQL keeps all existing settings.

The import is idempotent and refuses to overwrite live data:

* a marker file in the data path records a finished import, so it never runs twice,
  unless a new ``force_token`` asks for one more forced re-import;
* if the target database already holds KaxBot data, nothing is written unless
  ``force=True`` is passed, in which case the database is wiped first;
* if the copy fails part way, everything written to PostgreSQL is dropped again,
  so a retry starts from an empty database instead of a half-migrated one.

The JSON files are left untouched and act as the rollback path.
"""

from __future__ import annotations

import enum
import json
import logging
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from kaxbot.core import data_manager
from kaxbot.core._drivers import BackendType, get_driver_class

__all__ = ("ImportResult", "MARKER_FILE_NAME", "import_json_to_postgres", "json_data_present")

log = logging.getLogger("kaxbot.converter")

MARKER_FILE_NAME = ".postgres-import.json"


class ImportResult(enum.Enum):
    IMPORTED = "imported"
    ALREADY_IMPORTED = "already-imported"
    NO_JSON_DATA = "no-json-data"
    TARGET_NOT_EMPTY = "target-not-empty"


def json_data_present(data_path: Path) -> bool:
    """Return True if ``data_path`` holds data written by the JSON backend."""
    core_settings = data_path / data_manager.basic_config_default["CORE_PATH_APPEND"]
    return (core_settings / "settings.json").is_file()


def _json_basic_config(data_path: Path) -> Dict[str, Any]:
    cfg = deepcopy(data_manager.basic_config_default)
    cfg["DATA_PATH"] = str(data_path)
    cfg["STORAGE_TYPE"] = BackendType.JSON.value
    cfg["STORAGE_DETAILS"] = {}
    return cfg


def _marker_force_token(marker: Path) -> Optional[str]:
    try:
        token = json.loads(marker.read_text(encoding="utf-8")).get("force_token")
    except (OSError, ValueError, AttributeError):
        return None
    return token if isinstance(token, str) else None


async def _target_has_data(driver_cls) -> bool:
    async for _cog in driver_cls.aiter_cogs():
        return True
    return False


async def import_json_to_postgres(
    data_path: Path,
    *,
    storage_details: Optional[Dict[str, Any]] = None,
    force: bool = False,
    force_token: Optional[str] = None,
) -> ImportResult:
    """Copy every Config entry found under ``data_path`` into PostgreSQL.

    Parameters
    ----------
    data_path
        Instance data path that the JSON backend used (contains ``core/settings.json``).
    storage_details
        Keyword arguments for :meth:`PostgresDriver.initialize`. Empty means
        "resolve from the environment" (``PGHOST``/``PG*`` or ``DATABASE_URL``).
    force
        Wipe KaxBot data already present in PostgreSQL and import anyway.
        A finished import (marker file present) is still skipped, so a forgotten
        force flag cannot wipe the database on every boot; delete the marker
        file to import again.
    force_token
        Re-import even after a finished import, wiping PostgreSQL first (implies
        ``force``). Runs once per distinct token: the token is stored in the
        marker, so leaving the same value set does not wipe the database again.
    """
    # Imported lazily: kaxbot.core._config pulls in Config, which must not be
    # imported before the basic configuration below is loaded.
    from kaxbot.core._config import migrate
    from kaxbot.core.config import _config_cache

    data_path = data_path.resolve()
    marker = data_path / MARKER_FILE_NAME

    force_token = force_token or None
    if force_token is not None:
        force = True
    if marker.exists():
        done_token = _marker_force_token(marker)
        if force_token is None or force_token == done_token:
            log.info("JSON data in %s was already imported into PostgreSQL; skipping.", data_path)
            return ImportResult.ALREADY_IMPORTED
        log.warning(
            "New force token %r (last forced import: %r): re-importing %s into PostgreSQL.",
            force_token,
            done_token,
            data_path,
        )
    if not json_data_present(data_path):
        log.info("No JSON backend data found in %s; nothing to import.", data_path)
        return ImportResult.NO_JSON_DATA

    json_cls = get_driver_class(BackendType.JSON)
    pg_cls = get_driver_class(BackendType.POSTGRES)

    previous_config = data_manager.basic_config
    data_manager.basic_config = _json_basic_config(data_path)
    _config_cache.clear()
    try:
        await json_cls.initialize()
        await pg_cls.initialize(**(storage_details or {}))
        try:
            if await _target_has_data(pg_cls):
                if not force:
                    log.warning(
                        "PostgreSQL already holds KaxBot data; refusing to import %s over it."
                        " Re-run with --force to wipe PostgreSQL and import the JSON data.",
                        data_path,
                    )
                    return ImportResult.TARGET_NOT_EMPTY
                log.warning("--force given: deleting existing KaxBot data in PostgreSQL.")
                await pg_cls.delete_all_data()
                await pg_cls.teardown()
                await pg_cls.initialize(**(storage_details or {}))

            try:
                await migrate(json_cls, pg_cls)
            except BaseException:
                log.exception("JSON import failed; rolling back PostgreSQL to an empty state.")
                await pg_cls.delete_all_data()
                raise

            imported = [name async for name, _ in pg_cls.aiter_cogs()]
        finally:
            await pg_cls.teardown()
            await json_cls.teardown()
    finally:
        _config_cache.clear()
        data_manager.basic_config = previous_config

    marker.write_text(
        json.dumps(
            {
                "imported_at": datetime.now(timezone.utc).isoformat(),
                "cogs": sorted(set(imported)),
                "force_token": force_token,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    log.info("Imported %d cog store(s) from %s into PostgreSQL.", len(imported), data_path)
    return ImportResult.IMPORTED
