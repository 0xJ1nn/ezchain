# SPDX-License-Identifier: AGPL-3.0-or-later
"""The order endpoint answers in budget or returns a pending id (#701)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from ezchain_adapters import QuoteRouter
from ezchain_api.actor import UNKNOWN_ACTOR
from ezchain_api.config import get_settings
from ezchain_api.deps import (
    get_dexscreener,
    get_order_scheduler,
    get_quote_router,
    get_session_factory,
)
from ezchain_api.models import PaperFillRow, PaperOrderRow
from ezchain_api.routers import paper as paper_router
from ezchain_api.services import paper
from ezchain_core import OrderRequest
from ezchain_core.types import PairInfo, SourceRef, TokenSnapshot

CHAIN = "blast"
TOKEN = "0x0000000000000000000000000000000000000abc"
KEY = "budget-order-1"


class SlowVenue:
    """A venue that never answers until the test releases it."""

    def __init__(self, price: Decimal = Decimal("2")) -> None:
        self.price = price

    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        await asyncio.Event().wait()
        raise AssertionError("unreachable")


class FastVenue:
    def __init__(self, price: Decimal = Decimal("2")) -> None:
        self.price = price

    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        return TokenSnapshot(
            safety={"status": "verified", "reason": "TEST_ONLY"},
            chain=chain,
            address=address,
            symbol="TEST",
            name="Test",
            price_usd=self.price,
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
                    self.price,
                    Decimal("500000"),
                    Decimal("1000000"),
                    None,
                ),
            ),
            source=SourceRef("dexscreener", None, datetime.now(UTC)),
            pair_created_at=datetime(2020, 1, 1, tzinfo=UTC),
        )


def _payload(key: str = KEY, amount: str = "25") -> dict[str, str]:
    return {
        "chain": CHAIN,
        "token_address": TOKEN,
        "side": "buy",
        "amount_usd": amount,
        "idempotency_key": key,
    }


def _client(client_for, settings, engine, venue) -> TestClient:
    router = QuoteRouter(providers=[], dexscreener=venue)  # type: ignore[arg-type]
    return client_for(
        paper_router.router,
        {
            get_settings: lambda: settings,
            get_dexscreener: lambda: venue,
            get_quote_router: lambda: router,
            # The background completion is exercised directly in its own test; here the
            # pending row must stay pending so the response and the retry are observed.
            get_order_scheduler: lambda: lambda coro: coro.close(),
            get_session_factory: lambda: sessionmaker(bind=engine, expire_on_commit=False),
        },
    )


@pytest.fixture
def budget_settings(settings):
    return settings.model_copy(update={"order_response_budget_seconds": 0.05})


def test_a_slow_venue_returns_a_pending_order_id(
    client_for, session, budget_settings, engine
) -> None:
    client = _client(client_for, budget_settings, engine, SlowVenue())

    response = client.post("/api/v1/paper/orders", json=_payload())

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "pending"
    assert body["reason"] == "QUOTE_TIMEOUT"
    order = session.scalar(select(PaperOrderRow).where(PaperOrderRow.idempotency_key == KEY))
    assert order is not None
    assert order.id == body["id"]
    assert order.status == "pending"


def test_retrying_the_same_key_completes_the_pending_order(
    client_for, session, settings, budget_settings, engine
) -> None:
    client = _client(client_for, budget_settings, engine, SlowVenue())
    first = client.post("/api/v1/paper/orders", json=_payload())
    assert first.status_code == 202
    pending_id = first.json()["id"]

    # The retry names the same key and the same payload, and the venue now answers.
    fast = _client(client_for, settings, engine, FastVenue())
    second = fast.post("/api/v1/paper/orders", json=_payload())

    assert second.status_code == 200
    assert second.json()["id"] == pending_id
    assert second.json()["status"] == "filled"
    assert session.scalar(select(func.count()).select_from(PaperOrderRow)) == 1
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 1


def test_the_server_completes_a_pending_order_without_a_retry(
    client_for, session, settings, budget_settings, engine
) -> None:
    client = _client(client_for, budget_settings, engine, SlowVenue())
    pending_id = client.post("/api/v1/paper/orders", json=_payload()).json()["id"]

    # The id the 202 handed back is what the client polls while the venue is slow.
    listed = {row["id"]: row for row in client.get("/api/v1/paper/orders").json()}
    assert listed[pending_id]["status"] == "pending"

    request = OrderRequest(
        chain=CHAIN,
        token_address=TOKEN,
        side="buy",
        amount_usd=Decimal("25"),
        idempotency_key=KEY,
    )
    asyncio.run(
        paper.complete_pending(
            sessionmaker(bind=engine, expire_on_commit=False),
            pending_id,
            request,
            settings,
            FastVenue(),  # type: ignore[arg-type]
            QuoteRouter(providers=[], dexscreener=FastVenue()),  # type: ignore[arg-type]
            UNKNOWN_ACTOR,
        )
    )

    session.expire_all()
    order = session.get(PaperOrderRow, pending_id)
    assert order is not None and order.status == "filled"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 1
    polled = {row["id"]: row for row in client.get("/api/v1/paper/orders").json()}
    assert polled[pending_id]["status"] == "filled"


class GatedVenue:
    """A venue that answers only once the test releases it, on the app's own loop."""

    def __init__(self, price: Decimal = Decimal("2")) -> None:
        self.price = price
        # Made up front: the order may still be on its worker when the budget ends, and
        # the background completion is then the first to reach the market.
        self.release = asyncio.Event()

    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        await self.release.wait()
        return await FastVenue(self.price).get_token(
            chain, address, max_age_seconds=max_age_seconds
        )


def test_the_real_scheduler_completes_a_pending_order(
    client_for, session, settings, budget_settings, engine
) -> None:
    # No scheduler stub: get_order_scheduler's asyncio.create_task wiring runs on the
    # client's portal loop, and the completion is awaited through that same loop.
    from ezchain_api import deps

    venue = GatedVenue()
    router = QuoteRouter(providers=[], dexscreener=venue)  # type: ignore[arg-type]
    with client_for(
        paper_router.router,
        {
            get_settings: lambda: budget_settings,
            get_dexscreener: lambda: venue,
            get_quote_router: lambda: router,
            get_session_factory: lambda: sessionmaker(bind=engine, expire_on_commit=False),
        },
    ) as client:
        response = client.post("/api/v1/paper/orders", json=_payload("scheduler-key"))
        assert response.status_code == 202
        pending_id = response.json()["id"]
        client.portal.call(venue.release.set)

        async def drain() -> None:
            while deps._BACKGROUND:
                await asyncio.gather(*list(deps._BACKGROUND), return_exceptions=True)

        client.portal.call(drain)
        # The app opens a session per request; this client reuses one, so drop what it holds.
        session.expire_all()
        polled = {row["id"]: row for row in client.get("/api/v1/paper/orders").json()}

    session.expire_all()
    order = session.get(PaperOrderRow, pending_id)
    assert order is not None and order.status == "filled"
    assert polled[pending_id]["status"] == "filled"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 1
