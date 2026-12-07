# SPDX-License-Identifier: AGPL-3.0-or-later
"""Liveness stays up when the database is unreachable (docs/INFRA.md §6).

The deployability check runs the API image with no database beside it and probes
``/healthz``. A lifespan that exits on the first refused connection makes that probe
fail even though liveness is defined not to depend on the database; readiness is where
the missing dependency is reported.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from ezchain_api import db
from ezchain_api.config import get_settings
from ezchain_api.main import create_app


@pytest.fixture
def no_database(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("EZCHAIN_DATABASE_URL", "postgresql+psycopg://127.0.0.1:1/ezchain")
    monkeypatch.setenv("EZCHAIN_DATA_MODE", "fixture")
    monkeypatch.setenv("EZCHAIN_ENGINE_INLINE", "false")
    monkeypatch.setenv("EZCHAIN_MARKET_SCAN_INLINE", "false")
    get_settings.cache_clear()
    db.engine.cache_clear()
    db.session_factory.cache_clear()
    yield
    get_settings.cache_clear()
    db.engine.cache_clear()
    db.session_factory.cache_clear()


def test_healthz_answers_and_readyz_reports_unready_without_a_database(
    no_database: None,
) -> None:
    with TestClient(create_app()) as client:
        health = client.get("/healthz")
        ready = client.get("/readyz")
    assert health.status_code == 200
    assert ready.status_code == 503
    assert ready.json()["db"] == "down"
