"""Token safety/informatics report (#694).

Every field carries source and observation time; missing or stale evidence is unknown,
never a fake zero.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ezchain_api.config import Settings
from ezchain_api.deps import get_dexscreener
from ezchain_api.routers import markets
from ezchain_core import PairInfo, SourceRef, TokenSnapshot


class FakeTokenAdapter:
    def __init__(self, snapshot: TokenSnapshot):
        self.snapshot = snapshot
        self.source = snapshot.source or SourceRef(
            "dexscreener", "https://dexscreener.com", datetime.now(UTC)
        )

    async def get_token(self, chain: str, address: str, *, max_age_seconds: int | None = None):
        return self.snapshot

    async def discover_markets(self, **kwargs):  # pragma: no cover - not used
        return [], self.source, []


def client_for(adapter: FakeTokenAdapter) -> TestClient:
    app = FastAPI()
    app.include_router(markets.router)
    app.dependency_overrides[get_dexscreener] = lambda: adapter
    app.dependency_overrides[markets.get_settings] = lambda: Settings(
        environment="test", data_mode="fixture", max_mark_age_seconds=300
    )
    return TestClient(app)


def _snapshot(
    *, observed_at: datetime, pair_created_at: datetime | None, safety_report: dict | None = None
) -> TokenSnapshot:
    return TokenSnapshot(
        chain="solana",
        address="So11111111111111111111111111111111111111112",
        symbol="SOL",
        name="Solana",
        price_usd=Decimal("123.45"),
        liquidity_usd=Decimal("500000"),
        volume_24h_usd=Decimal("1000000"),
        price_change_m5=None,
        price_change_h1=Decimal("1.2"),
        price_change_h6=None,
        price_change_h24=Decimal("3.4"),
        pairs=(
            PairInfo(
                pair_address="pair1",
                dex="raydium",
                quote_token="USDC",
                price_usd=Decimal("123.45"),
                liquidity_usd=Decimal("500000"),
                volume_24h_usd=Decimal("1000000"),
                url=None,
            ),
        ),
        safety={"status": "unknown", "reason": "SAFETY_NOT_IMPLEMENTED"},
        source=SourceRef("dexscreener", "https://dexscreener.com", observed_at),
        stale=False,
        pair_created_at=pair_created_at,
        pair_address="pair1",
        dex="raydium",
        base_token_address="So11111111111111111111111111111111111111112",
        quote_token_address="USDC",
        url="https://dexscreener.com/solana/pair1",
        safety_report=safety_report or {},
    )


def test_token_safety_report_returns_unknown_fields_with_provenance() -> None:
    observed = datetime.now(UTC) - timedelta(seconds=30)
    snap = _snapshot(observed_at=observed, pair_created_at=observed - timedelta(hours=2))
    client = client_for(FakeTokenAdapter(snap))

    r = client.get("/api/v1/tokens/solana/So11111111111111111111111111111111111111112")
    assert r.status_code == 200
    body = r.json()
    report = body["safety_report"]

    # All requested fields exist.
    for key in [
        "mint_authority",
        "freeze_authority",
        "lp_burned_or_locked",
        "buy_tax_pct",
        "sell_tax_pct",
        "top10_holder_share_pct",
        "dev_holding_pct",
        "dev_sold",
        "bundlers_pct",
        "snipers_pct",
        "insiders_pct",
        "holder_count",
        "holder_trend",
        "token_age_seconds",
    ]:
        assert key in report
        field = report[key]
        assert field["known"] in (True, False)
        assert field["status"] in ("known", "unknown", "stale")
        # missing value must never be fake zero
        if not field["known"]:
            assert field["value"] is None

    # socials present, and an unknown social still names the snapshot observation
    assert "website" in report["socials"]
    assert report["socials"]["website"]["value"] is None
    assert report["socials"]["website"]["known"] is False
    assert report["socials"]["website"]["source"]["name"] == "dexscreener"
    assert report["socials"]["website"]["observed_at"] is not None
    assert report["socials"]["website"]["age_seconds"] is not None

    # token age is derivable from pair_created_at + source observation
    age = report["token_age_seconds"]
    assert age["known"] is True
    assert age["status"] == "known"
    assert age["value"] is not None
    assert int(age["value"]) >= 7200
    assert age["source"]["name"] == "dexscreener"
    assert age["observed_at"] is not None
    assert age["age_seconds"] is not None

    # unknown field still carries no fake zero, but keeps the snapshot's provenance
    assert report["mint_authority"]["value"] is None
    assert report["mint_authority"]["known"] is False
    assert report["mint_authority"]["status"] == "unknown"
    assert report["mint_authority"]["source"]["name"] == "dexscreener"
    assert report["mint_authority"]["observed_at"] is not None
    assert report["mint_authority"]["age_seconds"] is not None


def test_stale_evidence_becomes_unknown() -> None:
    observed = datetime.now(UTC) - timedelta(hours=2)  # stale vs 300s budget
    snap = _snapshot(
        observed_at=observed,
        pair_created_at=observed - timedelta(hours=1),
        safety_report={"mint_authority": {"value": "revoked", "known": True, "status": "known"}},
    )
    client = client_for(FakeTokenAdapter(snap))

    r = client.get("/api/v1/tokens/solana/So11111111111111111111111111111111111111112")
    assert r.status_code == 200
    report = r.json()["safety_report"]

    # stale known evidence must not be reported as known
    mint = report["mint_authority"]
    assert mint["known"] is False
    assert mint["status"] == "stale"
    assert mint["value"] is None

    # token age also becomes unknown when the snapshot is stale (TTL rule)
    age = report["token_age_seconds"]
    assert age["known"] is False
    assert age["status"] == "stale"
    assert age["value"] is None
