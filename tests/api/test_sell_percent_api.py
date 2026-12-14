# SPDX-License-Identifier: AGPL-3.0-or-later
"""API: percent and initials sells are server-sized reduce-only exits (#692)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from ezchain_adapters import QuoteRouter
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_dexscreener, get_quote_router
from ezchain_api.models import MarketSnapshotRow, PaperFillRow, PaperOrderRow
from ezchain_api.routers import paper as paper_router
from ezchain_core import PairInfo, SourceRef, TokenSnapshot

CHAIN = "blast"
TOKEN = "0x0000000000000000000000000000000000000abc"


class FakeDex:
    def __init__(self, price: Decimal = Decimal("2")) -> None:
        self.price = price
        self.snapshot = self._snapshot(price)

    def _snapshot(self, price: Decimal) -> TokenSnapshot:
        return TokenSnapshot(
            chain=CHAIN,
            address=TOKEN,
            symbol="TEST",
            name="Test",
            price_usd=price,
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
                    price,
                    Decimal("500000"),
                    Decimal("1000000"),
                    None,
                ),
            ),
            source=SourceRef("dexscreener", None, datetime.now(UTC)),
            pair_created_at=datetime(2020, 1, 1, tzinfo=UTC),
        )

    def set_price(self, price: Decimal) -> None:
        self.snapshot = self._snapshot(price)

    async def get_token(self, chain, address, *, max_age_seconds=None):
        return self.snapshot


def _post(client, payload):
    return client.post("/api/v1/paper/orders", json=payload)


def _client(client_for, dex: FakeDex, settings: Settings | None = None):
    overrides = {
        get_dexscreener: lambda: dex,
        get_quote_router: lambda: QuoteRouter(providers=[], dexscreener=dex),  # type: ignore[arg-type]
    }
    if settings is not None:
        overrides[get_settings] = lambda: settings
    return client_for(paper_router.router, overrides)


def _open(client, key: str) -> None:
    buy = _post(
        client,
        {
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "100",
            "idempotency_key": key,
        },
    )
    assert buy.status_code == 201
    assert buy.json()["status"] == "filled"


def _assert_exit(session: Session, order_id: str, expected_qty: str) -> None:
    order = session.get(PaperOrderRow, order_id)
    assert order is not None
    # The exit is marked reduce-only in the server's own record, not just the intent.
    assert order.quote_json is not None
    assert order.quote_json["reduce_only"] is True
    fill = session.query(PaperFillRow).filter_by(order_id=order_id).one()
    assert fill.quantity == Decimal(expected_qty)


@pytest.mark.parametrize(
    "percent,expected_qty",
    [("25", "12.5"), ("50", "25"), ("75", "37.5"), ("100", "50")],
)
def test_sell_percent_through_api(
    client_for, session: Session, percent: str, expected_qty: str
) -> None:
    dex = FakeDex()
    client = _client(client_for, dex)
    _open(client, f"api-pct-{percent}-buy")

    sell = _post(
        client,
        {
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "sell",
            "idempotency_key": f"api-pct-{percent}-sell",
            "sell_percent": percent,
        },
    )
    assert sell.status_code == 201
    body = sell.json()
    assert body["status"] == "filled"
    _assert_exit(session, body["id"], expected_qty)


def test_sell_initials_through_api_keeps_profit(client_for, session: Session) -> None:
    dex = FakeDex()
    client = _client(client_for, dex)
    _open(client, "api-si-buy")

    # Price doubles: the $100 basis is 25 tokens, so half the position stays behind.
    dex.set_price(Decimal("4"))
    initials = _post(
        client,
        {
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "sell",
            "idempotency_key": "api-si-sell",
            "sell_initials": True,
        },
    )
    assert initials.status_code == 201
    body = initials.json()
    assert body["status"] == "filled"
    _assert_exit(session, body["id"], "25")


def test_percent_exit_is_not_refused_by_entry_sizing(
    client_for, session: Session, settings: Settings
) -> None:
    # With a deployment risk profile set and the held token unmarked, equity is unknown.
    # Entry sizing would answer EQUITY_UNKNOWN; a reduce-only exit must still be read.
    dex = FakeDex()
    client = _client(client_for, dex)
    _open(client, "api-entry-sizing-buy")
    session.query(MarketSnapshotRow).delete()
    session.commit()

    profiled = _client(client_for, dex, settings.model_copy(update={"trade_risk_profile": "mid"}))
    sell = _post(
        profiled,
        {
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "sell",
            "idempotency_key": "api-entry-sizing-sell",
            "sell_percent": "100",
        },
    )
    assert sell.status_code == 201
    body = sell.json()
    assert body["status"] == "filled"
    _assert_exit(session, body["id"], "50")
