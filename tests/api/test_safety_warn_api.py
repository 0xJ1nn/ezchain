# SPDX-License-Identifier: AGPL-3.0-or-later
"""API-level: an unverified token warns a person and refuses automation (issue #691)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
import sqlalchemy
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import sessionmaker

from ezchain_adapters import QuoteRouter
from ezchain_api.auth import BearerAuthMiddleware
from ezchain_api.deps import get_dexscreener, get_quote_router, get_session
from ezchain_api.models import PaperFillRow
from ezchain_api.routers import paper as paper_router
from ezchain_api.services import api_keys
from ezchain_core.types import PairInfo, SourceRef, TokenSnapshot

CHAIN = "blast"
TOKEN = "0x0000000000000000000000000000000000000abc"
PEPPER = "pepper-for-tests"
DEPLOYMENT = "deployment-token"


class UnverifiedDex:
    async def get_token(self, chain, address, *, max_age_seconds=None):
        observed = datetime.now(UTC)
        return TokenSnapshot(
            safety={"status": "unknown", "reason": "SAFETY_NOT_IMPLEMENTED"},
            chain=chain,
            address=address,
            symbol="TEST",
            name="Test",
            price_usd=Decimal("2"),
            liquidity_usd=Decimal("500000"),
            volume_24h_usd=Decimal("1000000"),
            price_change_m5=Decimal("0"),
            price_change_h1=Decimal("1"),
            price_change_h6=Decimal("0"),
            price_change_h24=Decimal("0"),
            pairs=(
                PairInfo(
                    "0xpair",
                    "uniswap",
                    "USDC",
                    Decimal("2"),
                    Decimal("500000"),
                    Decimal("1000000"),
                    None,
                ),
            ),
            source=SourceRef("dexscreener", None, observed),
            pair_created_at=datetime(2020, 1, 1, tzinfo=UTC),
        )


def _client(settings, session, key_factory, dex=None):
    source = dex or UnverifiedDex()
    app = FastAPI()
    app.add_middleware(BearerAuthMiddleware, settings=settings, session_factory=key_factory)
    app.include_router(paper_router.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_dexscreener] = lambda: source
    app.dependency_overrides[get_quote_router] = lambda: QuoteRouter(
        providers=[], dexscreener=source
    )
    return TestClient(app)


def _payload(key):
    return {
        "chain": CHAIN,
        "token_address": TOKEN,
        "side": "buy",
        "amount_usd": "25",
        "idempotency_key": key,
    }


@pytest.fixture
def key_factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def authed_settings(settings):
    return settings.model_copy(
        update={"api_token": SecretStr(DEPLOYMENT), "api_key_pepper": SecretStr(PEPPER)}
    )


def test_anonymous_person_is_warned_and_fills(settings, session, key_factory):
    client = _client(settings, session, key_factory)
    r = client.post("/api/v1/paper/orders", json=_payload("warn-anon-1"))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "filled"
    warnings = body["policy"]["warnings"]
    assert any(w["code"] == "SAFETY_UNVERIFIED" for w in warnings)
    assert session.scalar(sqlalchemy.select(sqlalchemy.func.count()).select_from(PaperFillRow)) == 1


def test_agent_is_refused(authed_settings, session, key_factory):
    with key_factory() as s:
        _row, token = api_keys.create_key(
            s, subject="hermes", scopes=["trade"], expires_in_days=30, pepper=PEPPER
        )
    client = _client(authed_settings, session, key_factory)
    r = client.post(
        "/api/v1/paper/orders",
        json=_payload("warn-agent-1"),
        headers={"authorization": f"Bearer {token}"},
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "rejected"
    assert body["reason"] == "SAFETY_UNVERIFIED"
