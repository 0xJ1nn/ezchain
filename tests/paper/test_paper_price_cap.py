# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-0063: paper never books a price far better than the market."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from ezchain_core import Quote, SourceRef, utcnow
from ezchain_core.paper_price import cap_paper_quote
from tests.executor.test_outbox_restart import make_snapshot

SOL_MARKET = Decimal("58.32")


def market(price: Decimal | None = SOL_MARKET, age: float = 0.0, **changes: object):
    source = SourceRef("market", "https://market.invalid", utcnow() - timedelta(seconds=age))
    return replace(make_snapshot(), price_usd=price, source=source, **changes)


def quote(side: str, amount_in: str, amount_out: str, places: int | None = 9) -> Quote:
    spent, received = Decimal(amount_in), Decimal(amount_out)
    price = received / spent if side == "sell" else spent / received
    return Quote(
        chain="solana",
        token_in="in",
        token_out="out",
        side=side,  # type: ignore[arg-type]
        amount_in=spent,
        amount_out=received,
        price=price,
        price_impact_pct=Decimal(0),
        fee_usd=Decimal(0),
        kind="jupiter",
        route="a small pool",
        source=SourceRef("venue", "https://venue.invalid", utcnow()),
        min_amount_out=received * Decimal("0.995"),
        amount_out_decimals=places,
    )


def cap(value: Quote, snapshot: object):
    return cap_paper_quote(value, snapshot, max_mark_age_seconds=60)  # type: ignore[arg-type]


def test_the_sale_that_booked_a_false_gain_fills_at_the_market() -> None:
    offered = quote("sell", "0.857238752", "50.91981")
    filled, note = cap(offered, market())
    assert filled.price == SOL_MARKET
    assert filled.amount_out == Decimal("0.857238752") * SOL_MARKET < Decimal("50")
    assert filled.amount_in == offered.amount_in
    assert note == "PAPER_PRICE_CAPPED"
    assert note is not None and note.detail == {
        "quoted_price": str(offered.price),
        "market_price": "58.32",
    }


def test_a_buy_far_under_the_market_gets_no_more_than_the_market_sells() -> None:
    filled, note = cap(quote("buy", "50", "0.900000000"), market())
    assert note == "PAPER_PRICE_CAPPED" and filled.price == SOL_MARKET
    assert filled.amount_out == Decimal("0.857338820")
    assert filled.amount_out * SOL_MARKET <= 50
    assert filled.min_amount_out is not None and filled.min_amount_out <= filled.amount_out


@pytest.mark.parametrize(
    ("spent", "offered", "price", "places", "received"),
    [
        # A provider drops trailing zeros, so the amount never shows the token's precision.
        ("200", "0.002", "102000", 8, "0.00196078"),
        ("100", "150", "0.7", 6, "142.857142"),
        ("100", "150", "0.7", None, "142.857142857142857142"),
        ("5", "1", "50", 0, None),  # less than one whole unit: the quote stands
    ],
)
def test_a_capped_buy_keeps_the_tokens_own_precision(
    spent: str, offered: str, price: str, places: int | None, received: str | None
) -> None:
    given = quote("buy", spent, offered, places)
    filled, note = cap(given, market(Decimal(price)))
    if received is None:
        assert (filled, note) == (given, None)
    else:
        assert filled.amount_out == Decimal(received) and note == "PAPER_PRICE_CAPPED"


@pytest.mark.parametrize(
    ("side", "amount_in", "amount_out"),
    [
        ("sell", "1", "58.9032"),  # exactly 1% better
        ("sell", "1", "58.32"),
        ("sell", "1", "50"),  # worse than the market is never improved
        ("buy", "57.7368", "1"),  # exactly 1% better
        ("buy", "70", "1"),
    ],
)
def test_an_ordinary_or_worse_quote_is_left_alone(
    side: str, amount_in: str, amount_out: str
) -> None:
    offered = quote(side, amount_in, amount_out)
    assert cap(offered, market()) == (offered, None)


@pytest.mark.parametrize(
    "snapshot", [None, market(None), market(Decimal(0)), market(age=61), market(stale=True)]
)
def test_without_a_fresh_market_price_the_quote_stands(snapshot: object) -> None:
    offered = quote("sell", "1", "90")
    assert cap(offered, snapshot) == (offered, None)
