# SPDX-License-Identifier: AGPL-3.0-or-later
"""Limit orders: open, partially filled, filled, cancelled and rejected, in paper."""

from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import select

from ezchain_api.models import PaperFillRow, PaperOrderRow
from ezchain_api.services import paper
from ezchain_core import OrderRequest

from .conftest import CHAIN, TOKEN, make_request, make_router, make_snapshot, place


def _set_mark(dex, jupiter, price: str) -> None:
    dex.set(make_snapshot(price=Decimal(price), chain=CHAIN, address=TOKEN))
    jupiter.price = Decimal(price)


def _open(session, settings, dex, jupiter, *, amount: str = "100", key: str = "open") -> None:
    _set_mark(dex, jupiter, "2")
    opened = place(
        session, settings, dex, jupiter, make_request(side="buy", amount_usd=amount, key=key)
    )
    assert opened.status == "filled"


def _match(session, settings, dex, jupiter, order_id: str | None = None) -> list[PaperOrderRow]:
    return asyncio.run(
        paper.match_open_orders(
            session,
            settings,
            dex,  # type: ignore[arg-type]
            make_router(dex, jupiter),
            order_id=order_id,
        )
    )


def _limit(
    *,
    side: str = "buy",
    limit: str,
    amount: str = "10",
    key: str = "limit-00000001",
    quantity: str | None = None,
    reduce_only: bool = False,
) -> OrderRequest:
    return OrderRequest(
        chain=CHAIN,
        token_address=TOKEN,
        side=side,  # type: ignore[arg-type]
        amount_usd=Decimal(amount),
        idempotency_key=key,
        quantity=None if quantity is None else Decimal(quantity),
        reduce_only=reduce_only,
        limit_price=Decimal(limit),
    )


def test_an_uncrossed_limit_buy_opens_then_fills_when_the_mark_crosses(
    session, settings, dex, jupiter
) -> None:
    _set_mark(dex, jupiter, "2")
    order = place(session, settings, dex, jupiter, _limit(limit="1.5"))

    assert order.status == "open"
    assert order.quote_json is not None
    assert order.quote_json["limit"]["price"] == "1.5"
    assert session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == order.id)) is None

    _set_mark(dex, jupiter, "1.4")
    [matched] = _match(session, settings, dex, jupiter, order.id)

    assert matched.status == "filled"
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == order.id))
    assert fill is not None
    # The fill is at the market, which is better than the limit, never worse.
    assert fill.price_usd == Decimal("1.4")


def test_a_marketable_limit_buy_fills_at_once(session, settings, dex, jupiter) -> None:
    _set_mark(dex, jupiter, "2")
    order = place(session, settings, dex, jupiter, _limit(limit="2.5"))

    assert order.status == "filled"
    assert session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == order.id)) is not None


def test_an_uncrossed_limit_sell_opens_then_fills_when_the_mark_crosses(
    session, settings, dex, jupiter
) -> None:
    _open(session, settings, dex, jupiter, key="sell-buy")
    order = place(
        session,
        settings,
        dex,
        jupiter,
        _limit(side="sell", limit="2.5", quantity="10", reduce_only=True, key="sell-limit"),
    )
    assert order.status == "open"

    _set_mark(dex, jupiter, "2.6")
    [matched] = _match(session, settings, dex, jupiter, order.id)

    assert matched.status == "filled"
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == order.id))
    assert fill is not None
    assert fill.quantity == Decimal("10")


def test_a_reduce_only_limit_exit_is_never_blocked_by_a_choice_check(
    session, settings, dex, jupiter
) -> None:
    _open(session, settings, dex, jupiter, key="choice-buy")
    tight = settings.model_copy(
        update={
            "max_order_usd": Decimal("5"),
            "choice_limit_modes": {"SIZE_ABOVE_MAX": "stop"},
        }
    )
    blocked = place(
        session, tight, dex, jupiter, make_request(side="buy", amount_usd="100", key="blocked")
    )
    assert blocked.status == "rejected"

    sell = place(
        session,
        tight,
        dex,
        jupiter,
        _limit(side="sell", limit="1.5", quantity="10", reduce_only=True, key="exit"),
    )
    assert sell.status == "filled"
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == sell.id))
    assert fill is not None
    assert fill.quantity == Decimal("10")


def test_a_limit_exit_clamped_to_the_position_is_partially_filled(
    session, settings, dex, jupiter
) -> None:
    _open(session, settings, dex, jupiter, amount="10", key="small-buy")  # 5 tokens at 2
    order = place(
        session,
        settings,
        dex,
        jupiter,
        _limit(side="sell", limit="3", quantity="10", reduce_only=True, key="too-big"),
    )
    assert order.status == "open"

    _set_mark(dex, jupiter, "3")
    [matched] = _match(session, settings, dex, jupiter, order.id)

    assert matched.status == "partially_filled"
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == order.id))
    assert fill is not None
    assert fill.quantity == Decimal("5")


def test_a_limit_order_rejects_when_the_position_is_gone(session, settings, dex, jupiter) -> None:
    _open(session, settings, dex, jupiter, amount="10", key="gone-buy")  # 5 tokens
    order = place(
        session,
        settings,
        dex,
        jupiter,
        _limit(side="sell", limit="3", quantity="5", reduce_only=True, key="gone-sell"),
    )
    assert order.status == "open"

    # A market exit spends the position before the resting order is matched.
    sold = place(
        session, settings, dex, jupiter, make_request(side="sell", quantity="5", key="market")
    )
    assert sold.status == "filled"

    _set_mark(dex, jupiter, "3")
    [matched] = _match(session, settings, dex, jupiter, order.id)

    assert matched.status == "rejected"
    assert matched.reason == "INSUFFICIENT_POSITION"


def test_cancel_only_closes_an_open_order(session, settings, dex, jupiter) -> None:
    _set_mark(dex, jupiter, "2")
    order = place(session, settings, dex, jupiter, _limit(limit="1.5", key="cancel-me"))

    cancelled = paper.cancel_open_order(session, order.id)
    assert cancelled.status == "cancelled"
    with pytest.raises(paper.OrderNotCancellable):
        paper.cancel_open_order(session, order.id)
    with pytest.raises(paper.OrderNotFound):
        paper.cancel_open_order(session, "missing-order")

    filled = place(session, settings, dex, jupiter, _limit(limit="2.5", key="already-filled"))
    assert filled.status == "filled"
    with pytest.raises(paper.OrderNotCancellable):
        paper.cancel_open_order(session, filled.id)


def test_an_unreadable_intent_is_rejected(session, settings, dex, jupiter) -> None:
    _set_mark(dex, jupiter, "2")
    order = place(session, settings, dex, jupiter, _limit(limit="1.5", key="corrupt"))
    order.quote_json = {"limit": {"price": "1.5"}}  # the stored request is gone
    session.commit()

    [matched] = _match(session, settings, dex, jupiter, order.id)

    assert matched.status == "rejected"
    assert matched.reason == "APPROVAL_INTENT_INVALID"
