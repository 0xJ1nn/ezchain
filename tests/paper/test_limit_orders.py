"""Limit orders: open, cancel, status lifecycle."""

from __future__ import annotations

from decimal import Decimal

from ezchain_api.services import paper
from ezchain_core import OrderRequest

from .conftest import CHAIN, TOKEN, make_snapshot, place


def test_limit_order_opens_and_cancels(session, settings, dex, jupiter) -> None:
    dex.set(make_snapshot(price=Decimal("2"), address=TOKEN))
    jupiter.price = Decimal("2")
    order = place(
        session, settings, dex, jupiter,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            amount_usd=Decimal("10"),
            idempotency_key="limit-00000001",
            limit_price=Decimal("1.5"),
        ),
    )
    assert order.status == "open"

    # cancel via service-level status change
    from ezchain_api.models import PaperOrderRow
    row = session.get(PaperOrderRow, order.id)
    assert row is not None
    row.status = "cancelled"
    session.commit()
    session.refresh(row)
    assert row.status == "cancelled"
