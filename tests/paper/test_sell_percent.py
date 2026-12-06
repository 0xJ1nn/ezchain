"""Sell percent and sell initials: the server sizes the exit from the live position."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from ezchain_api.models import PaperFillRow
from ezchain_api.services import paper
from ezchain_core import OrderRequest, utcnow

from .conftest import CHAIN, TOKEN, make_request, make_snapshot, place


def test_sell_percent_sizes_from_position(session, settings, dex, jupiter) -> None:
    dex.set(make_snapshot(price=Decimal("2"), chain=CHAIN, address=TOKEN))
    jupiter.price = Decimal("2")
    opened = place(
        session, settings, dex, jupiter,
        make_request(side="buy", amount_usd="100", key="sp-buy"),
    )
    assert opened.status == "filled"

    sell = place(
        session, settings, dex, jupiter,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="sell",
            amount_usd=Decimal("100"),
            idempotency_key="sp-sell-50",
            sell_percent=Decimal("50"),
        ),
    )
    assert sell.status == "filled"
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == sell.id))
    assert fill is not None
    assert fill.quantity == Decimal("25")


def test_sell_initials_keeps_profit(session, settings, dex, jupiter) -> None:
    dex.set(make_snapshot(price=Decimal("2"), chain=CHAIN, address=TOKEN))
    jupiter.price = Decimal("2")
    opened = place(
        session, settings, dex, jupiter,
        make_request(side="buy", amount_usd="100", key="si-buy"),
    )
    assert opened.status == "filled"

    sell = place(
        session, settings, dex, jupiter,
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
    assert fill.quantity <= Decimal("50")
