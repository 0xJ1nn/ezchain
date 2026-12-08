# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sell percent and sell initials: the server sizes the exit from the live position."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select

from ezchain_api.models import PaperFillRow
from ezchain_core import OrderRequest

from .conftest import CHAIN, TOKEN, make_request, make_snapshot, place


def _open(session, settings, dex, jupiter, key: str = "open") -> None:
    dex.set(make_snapshot(price=Decimal("2"), chain=CHAIN, address=TOKEN))
    jupiter.price = Decimal("2")
    opened = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(side="buy", amount_usd="100", key=key),
    )
    assert opened.status == "filled"


@pytest.mark.parametrize(
    "percent,expected_qty",
    [("25", "12.5"), ("50", "25"), ("75", "37.5"), ("100", "50")],
)
def test_sell_percent_sizes_from_live_position(
    session, settings, dex, jupiter, percent: str, expected_qty: str
) -> None:
    _open(session, settings, dex, jupiter, key=f"pct-{percent}-buy")
    sell = place(
        session,
        settings,
        dex,
        jupiter,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="sell",
            amount_usd=Decimal("100"),
            idempotency_key=f"pct-{percent}-sell",
            sell_percent=Decimal(percent),
        ),
    )
    assert sell.status == "filled"
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == sell.id))
    assert fill is not None
    assert fill.quantity == Decimal(expected_qty)


def test_sell_initials_known_cost_basis_keeps_profit(session, settings, dex, jupiter) -> None:
    _open(session, settings, dex, jupiter, key="si-buy")
    # Price doubled: selling initials should sell cost basis ($100) at $4 => 25 tokens, keeping 25.
    dex.set(make_snapshot(price=Decimal("4"), chain=CHAIN, address=TOKEN))
    jupiter.price = Decimal("4")
    sell = place(
        session,
        settings,
        dex,
        jupiter,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="sell",
            amount_usd=Decimal("100"),
            idempotency_key="si-sell",
            sell_initials=True,
        ),
    )
    assert sell.status == "filled"
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == sell.id))
    assert fill is not None
    # cost basis $100 / $4 = 25 tokens, half the position
    assert fill.quantity == Decimal("25")


def test_sell_initials_unknown_cost_basis_falls_back_to_full_exit() -> None:
    # No known cost basis: the exit falls back to the whole held position so it is
    # never trapped. Mark is usable here; the basis itself is unknown (zero).
    from ezchain_api.services.paper import _sell_quantity

    snapshot = make_snapshot(price=Decimal("2"), chain=CHAIN, address=TOKEN)
    req = OrderRequest(
        chain=CHAIN,
        token_address=TOKEN,
        side="sell",
        amount_usd=Decimal("0"),
        idempotency_key="si-unk",
        sell_initials=True,
    )
    qty = _sell_quantity(req, snapshot, Decimal("50"), Decimal("0"), mark_usable=True)
    assert qty == Decimal("50")


def test_sell_percent_never_blocked_by_choice_check(session, settings, dex, jupiter) -> None:
    # The person has set SIZE_ABOVE_MAX to stop, so an over-size buy is refused. The
    # same limit must never trap a reduce-only percent exit: choice checks gate entries.
    _open(session, settings, dex, jupiter, key="choice-buy")
    tight = settings.model_copy(
        update={
            "max_order_usd": Decimal("50"),
            "choice_limit_modes": {"SIZE_ABOVE_MAX": "stop"},
        }
    )
    blocked = place(
        session,
        tight,
        dex,
        jupiter,
        make_request(side="buy", amount_usd="100", key="choice-buy-blocked"),
    )
    assert blocked.status == "rejected"

    sell = place(
        session,
        tight,
        dex,
        jupiter,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="sell",
            amount_usd=Decimal("100"),
            idempotency_key="choice-sell-50",
            sell_percent=Decimal("50"),
        ),
    )
    assert sell.status == "filled"
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == sell.id))
    assert fill is not None
    assert fill.quantity == Decimal("25")
