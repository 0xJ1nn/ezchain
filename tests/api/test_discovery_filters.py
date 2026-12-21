# SPDX-License-Identifier: AGPL-3.0-or-later
"""Discovery filters and saved presets (#699).

The feed must be filterable by age, liquidity, volume, change, chain, source and
safety status, and bonding/migration state must be surfaced as unknown when the
source does not provide it.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import ezchain_api.models  # noqa: F401
from ezchain_adapters import ChainCoverage
from ezchain_adapters.safety import SafetyCheckValue, SafetyReport
from ezchain_api.config import Settings
from ezchain_api.db import Base
from ezchain_api.deps import get_dexscreener, get_safety_checker, get_session
from ezchain_api.routers import discovery
from ezchain_core import MarketRow, SourceRef

NOW = datetime.now(UTC)


@pytest.fixture(autouse=True)
def _fresh_now(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rows are stamped when the test runs: the feed hides a row older than its limit."""
    monkeypatch.setitem(globals(), "NOW", datetime.now(UTC))


class FakeDiscovery:
    def __init__(self, rows: list[MarketRow], coverage: list[ChainCoverage] | None = None) -> None:
        self.rows = rows
        self.coverage = coverage
        self.source = SourceRef("dexscreener", "https://dexscreener.com", NOW)
        self.calls: list[dict[str, Any]] = []

    async def discover_markets(
        self,
        *,
        chain: str | None = None,
        query: str | None = None,
        sort: str = "trending",
        limit: int = 50,
    ) -> tuple[list[MarketRow], SourceRef, list[ChainCoverage] | None]:
        self.calls.append({"chain": chain, "query": query, "sort": sort, "limit": limit})
        return self.rows, self.source, self.coverage


def make_row(
    symbol: str,
    *,
    chain: str = "solana",
    token: str | None = None,
    liquidity: str | None = "50000",
    volume: str | None = "100000",
    h24: str | None = "5",
    age_hours: float = 2,
    source_name: str = "dexscreener",
    observed: datetime | None = None,
) -> MarketRow:
    stamp = NOW if observed is None else observed
    return MarketRow(
        chain=chain,
        pair_address=f"pair-{symbol}",
        dex="testdex",
        base_token=token if token is not None else f"token-{symbol}",
        quote_token="USDC",
        symbol=symbol,
        name=symbol,
        price_usd=Decimal("1.5"),
        liquidity_usd=None if liquidity is None else Decimal(liquidity),
        volume_24h_usd=None if volume is None else Decimal(volume),
        price_change_m5=None,
        price_change_h1=None,
        price_change_h6=None,
        price_change_h24=None if h24 is None else Decimal(h24),
        pair_created_at=NOW - timedelta(hours=age_hours),
        url=None,
        source=SourceRef(source_name, "https://example.com", stamp),
    )


class FakeSafetyChecker:
    """A safety source with one fixed verdict per token address."""

    def __init__(self, verdicts: dict[str, str]) -> None:
        self.verdicts = verdicts
        self.asked: list[str] = []

    async def check(self, chain: Any, address: str, *, sell_probe: Any = None) -> SafetyReport:
        self.asked.append(address)
        status = self.verdicts.get(address, "unknown")
        reason = f"SAFETY_{status.upper()}"
        return SafetyReport(
            checks=(SafetyCheckValue("mint_authority", status, reason),),
            source=SourceRef("goplus", "https://gopluslabs.io", NOW),
            status=status,
            reason=reason,
        )


def client_for(adapter: Any, checker: Any = None) -> tuple[TestClient, Session]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    app = FastAPI()
    app.include_router(discovery.router)
    app.dependency_overrides[get_dexscreener] = lambda: adapter
    app.dependency_overrides[get_session] = lambda: session
    if checker is not None:
        app.dependency_overrides[get_safety_checker] = lambda: checker
    app.dependency_overrides[discovery.get_settings] = lambda: Settings(
        environment="test",
        data_mode="fixture",
        min_pair_age_minutes=10,
        min_liquidity_usd=Decimal("10000"),
        max_mark_age_seconds=300,
    )
    return TestClient(app), session


def get(client: TestClient, **params: Any) -> dict[str, Any]:
    response = client.get("/api/v1/discovery/new-pairs", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def test_filters_by_age_liquidity_volume_change_and_source() -> None:
    rows = [
        make_row("YOUNG", age_hours=0.5, liquidity="50000", volume="100000", h24="10"),
        make_row("OLDLOW", age_hours=5, liquidity="20000", volume="1000", h24="1"),
        make_row(
            "MID", age_hours=3, liquidity="60000", volume="50000", h24="-2", source_name="gecko"
        ),
    ]
    client, _session = client_for(FakeDiscovery(rows))

    # age filter (min/max)
    body = get(client, min_age_seconds=3600, max_age_seconds=4 * 3600)
    assert [r["symbol"] for r in body["rows"]] == ["MID"]

    # liquidity / volume / change filters
    body = get(client, min_liquidity_usd="30000", min_volume_usd="10000", max_change_pct="0")
    assert [r["symbol"] for r in body["rows"]] == ["MID"]

    # source filter
    body = get(client, source="gecko")
    assert [r["symbol"] for r in body["rows"]] == ["MID"]


def test_safety_status_filter_selects_the_status_the_response_reports() -> None:
    """The filter runs on attached evidence, not the unknown placeholder from ranking.

    Before the fix every row was still ``unknown`` at filter time, so a row the answer
    reported as ``flagged`` could never be selected as ``flagged`` and ``unknown`` matched
    everything.
    """
    rows = [make_row("GOOD"), make_row("BAD")]
    checker = FakeSafetyChecker({"token-GOOD": "verified", "token-BAD": "flagged"})
    client, _session = client_for(FakeDiscovery(rows), checker=checker)

    body = get(client)
    assert {r["symbol"]: r["safety"]["status"] for r in body["rows"]} == {
        "GOOD": "verified",
        "BAD": "flagged",
    }

    body = get(client, safety_status="flagged")
    assert [r["symbol"] for r in body["rows"]] == ["BAD"]
    assert body["total"] == 1

    body = get(client, safety_status="verified")
    assert [r["symbol"] for r in body["rows"]] == ["GOOD"]
    assert body["total"] == 1

    body = get(client, safety_status="unknown")
    assert body["rows"] == []
    assert body["reason"] == "NO_QUALIFIED_MOVERS"

    # The page is cut before GOOD is checked, so the answer says it is incomplete instead
    # of claiming there is no verified row.
    body = get(client, safety_status="verified", limit=1)
    assert body["rows"] == []
    assert body["total"] == 0
    assert body["truncated"] is True


def test_applied_echoes_the_request_filters() -> None:
    client, _session = client_for(FakeDiscovery([]))

    body = get(
        client,
        min_age_seconds=60,
        max_age_seconds=3600,
        min_liquidity_usd="30000",
        min_volume_usd="10000",
        min_change_pct="-10",
        max_change_pct="200",
        source="gecko",
        safety_status="unknown",
    )

    assert body["applied"]["filters"] == {
        "min_age_seconds": 60,
        "max_age_seconds": 3600,
        "min_liquidity_usd": "30000",
        "min_volume_usd": "10000",
        "min_change_pct": "-10",
        "max_change_pct": "200",
        "source": "gecko",
        "safety_status": "unknown",
    }
    # An unset filter echoes null, never a zero that looks like a choice.
    body = get(client)
    assert body["applied"]["filters"] == {
        "min_age_seconds": None,
        "max_age_seconds": None,
        "min_liquidity_usd": None,
        "min_volume_usd": None,
        "min_change_pct": None,
        "max_change_pct": None,
        "source": None,
        "safety_status": None,
    }


def test_unknown_numeric_values_do_not_match_min_filters() -> None:
    rows = [make_row("NOVOL", volume=None, h24=None, liquidity="50000")]
    client, _session = client_for(FakeDiscovery(rows))

    body = get(client, min_volume_usd="1")
    assert body["rows"] == []
    body = get(client, min_change_pct="-999")
    assert body["rows"] == []


def test_bonding_and_migration_state_are_unknown_when_source_has_none() -> None:
    client, _session = client_for(FakeDiscovery([make_row("A")]))
    body = get(client)
    row = body["rows"][0]
    assert row["bonding"]["progress_pct"] is None
    assert row["bonding"]["progress_known"] is False
    assert row["bonding"]["migration_state"] == "unknown"
    assert row["bonding"]["source"] is None


def test_filter_preset_rejects_invalid_decimal_fields() -> None:
    client, _session = client_for(FakeDiscovery([]))

    for field in ("min_liquidity_usd", "min_volume_usd", "min_change_pct", "max_change_pct"):
        response = client.post(
            "/api/v1/discovery/filter-presets",
            json={"name": "Bad", "chain": "solana", field: "nope"},
        )
        assert response.status_code == 422, (field, response.text)
        assert response.json()["detail"]["code"] == "INVALID_FILTER"

    assert client.get("/api/v1/discovery/filter-presets").json() == []


def test_filter_presets_crud() -> None:
    client, _session = client_for(FakeDiscovery([]))

    created = client.post(
        "/api/v1/discovery/filter-presets",
        json={
            "name": "Fresh solana",
            "chain": "solana",
            "min_age_seconds": 60,
            "max_age_seconds": 3600,
            "min_liquidity_usd": "10000",
            "min_volume_usd": "5000",
            "min_change_pct": "-10",
            "max_change_pct": "200",
            "source": "dexscreener",
            "safety_status": "unknown",
        },
    )
    assert created.status_code == 201
    preset = created.json()
    assert preset["name"] == "Fresh solana"
    assert preset["chain"] == "solana"
    assert preset["min_liquidity_usd"] == "10000"

    listed = client.get("/api/v1/discovery/filter-presets")
    assert listed.status_code == 200
    assert [p["id"] for p in listed.json()] == [preset["id"]]

    deleted = client.delete(f"/api/v1/discovery/filter-presets/{preset['id']}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}

    listed = client.get("/api/v1/discovery/filter-presets")
    assert listed.json() == []
