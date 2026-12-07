# SPDX-License-Identifier: AGPL-3.0-or-later
"""Liveness stays up when the database is unreachable (docs/INFRA.md §6).

The deployability check runs the API image with no database beside it and probes
``/healthz``. A lifespan that exits on the first refused connection makes that probe
fail even though liveness is defined not to depend on the database; readiness is where
the missing dependency is reported.

Readiness must also stay unready until the startup bootstrap (schema, paper genesis,
kill-switch seed) has succeeded: a database that comes up later would otherwise report
ready while the genesis never ran.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from ezchain_api import db
from ezchain_api.config import get_settings
from ezchain_api.main import create_app
from ezchain_api.models import LedgerEntryRow, SystemFlagRow
from ezchain_api.services.paper import GENESIS_GROUP
from ezchain_api.services.system_flags import KILL_SWITCH_KEY


def _clear_caches() -> None:
    get_settings.cache_clear()
    db.engine.cache_clear()
    db.session_factory.cache_clear()


@pytest.fixture
def no_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("EZCHAIN_DATABASE_URL", "postgresql+psycopg://127.0.0.1:1/ezchain")
    monkeypatch.setenv("EZCHAIN_DATA_MODE", "fixture")
    monkeypatch.setenv("EZCHAIN_ENGINE_INLINE", "false")
    monkeypatch.setenv("EZCHAIN_MARKET_SCAN_INLINE", "false")
    _clear_caches()
    yield
    _clear_caches()


def test_healthz_answers_and_readyz_reports_unready_without_a_database(
    no_database: None,
) -> None:
    with TestClient(create_app()) as client:
        health = client.get("/healthz")
        ready = client.get("/readyz")
    assert health.status_code == 200
    assert ready.status_code == 503
    assert ready.json()["db"] == "down"
    assert ready.json()["bootstrap"] == "pending"


def test_readyz_retries_the_bootstrap_until_the_database_comes_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A database that starts later still gets the schema, genesis and kill-switch seed.

    SQLite cannot open a file whose parent directory is missing: the same URL is a
    database that is down and then up without a server or Docker.
    """
    database = tmp_path / "later" / "ezchain.db"
    monkeypatch.setenv("EZCHAIN_DATABASE_URL", f"sqlite+pysqlite:///{database}")
    monkeypatch.setenv("EZCHAIN_ENVIRONMENT", "desktop")
    monkeypatch.setenv("EZCHAIN_DATA_MODE", "fixture")
    monkeypatch.setenv("EZCHAIN_ENGINE_INLINE", "false")
    monkeypatch.setenv("EZCHAIN_MARKET_SCAN_INLINE", "false")
    _clear_caches()
    try:
        with TestClient(create_app()) as client:
            assert client.get("/healthz").status_code == 200
            pending = client.get("/readyz")
            assert pending.status_code == 503
            assert pending.json()["bootstrap"] == "pending"

            database.parent.mkdir()
            ready = client.get("/readyz")
            assert ready.status_code == 200
            assert ready.json()["bootstrap"] == "ok"

        with db.session_factory()() as session:
            assert session.get(SystemFlagRow, KILL_SWITCH_KEY) is not None
            genesis = session.scalar(
                select(LedgerEntryRow.id).where(LedgerEntryRow.group_id == GENESIS_GROUP).limit(1)
            )
            assert genesis is not None
    finally:
        _clear_caches()
