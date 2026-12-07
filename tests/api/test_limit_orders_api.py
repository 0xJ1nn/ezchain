# SPDX-License-Identifier: AGPL-3.0-or-later
"""The limit-order routes: submit open, cancel and one matching pass, over HTTP."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from fastapi.testclient import TestClient

from ezchain_adapters import QuoteRouter
from ezchain_api.deps import get_dexscreener, get_quote_router
from ezchain_api.routers import paper as paper_router
from ezchain_core.types import PairInfo, SourceRef, TokenSnapshot

CHAIN = "blast"
TOKEN = "0x0000000000000000000000000000000000000abc"


class FakeDex:
    def __init__(self, price: Decimal = Decimal("2")) -> None:
        self.price = price

    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        observed = datetime.now(UTC)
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
            source=SourceRef("dexscreener", None, observed),
            pair_created_at=datetime(2020, 1, 1, tzinfo=UTC),
        )


def _client(client_for, dex: FakeDex) -> TestClient:
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    return client_for(
        paper_router.router,
        {get_dexscreener: lambda: dex, get_quote_router: lambda: router},
    )


def _payload(key: str, *, limit: str = "1.5") -> dict[str, str]:
    return {
        "chain": CHAIN,
        "token_address": TOKEN,
        "side": "buy",
        "amount_usd": "25",
        "idempotency_key": key,
        "limit_price": limit,
    }


def test_an_open_limit_order_can_be_cancelled_once(client_for) -> None:
    client = _client(client_for, FakeDex())

    created = client.post("/api/v1/paper/orders", json=_payload("api-open"))
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "open"
    order_id = body["id"]

    cancelled = client.post(f"/api/v1/paper/orders/{order_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"

    again = client.post(f"/api/v1/paper/orders/{order_id}/cancel")
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "ORDER_NOT_CANCELLABLE"

    missing = client.post("/api/v1/paper/orders/no-such-order/cancel")
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "ORDER_NOT_FOUND"


def test_a_matching_pass_fills_a_crossed_limit_order(client_for) -> None:
    dex = FakeDex()
    client = _client(client_for, dex)

    created = client.post("/api/v1/paper/orders", json=_payload("api-match"))
    assert created.status_code == 201
    order_id = created.json()["id"]
    assert created.json()["status"] == "open"

    dex.price = Decimal("1.4")
    matched = client.post(f"/api/v1/paper/orders/{order_id}/match")
    assert matched.status_code == 200
    assert matched.json()["status"] == "filled"

    # The same id is the final answer; a second pass has nothing open to match.
    second = client.post(f"/api/v1/paper/orders/{order_id}/match")
    assert second.status_code == 404
