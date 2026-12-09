# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sell percent and sell initials: the server sizes the exit from the live position."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from ezchain_api.models import PaperFillRow
from ezchain_api.services import paper
from ezchain_core import OrderRequest

from .conftest import (
    CHAIN,
    TOKEN,
    FakeDexScreener,
    FakeJupiter,
    make_request,
    make_router,
    make_snapshot,
    place,
)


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


def test_full_percent_of_a_dust_position_is_not_rounded_to_zero() -> None:
    # Quantities are stored at the ledger's 18 decimals. A dust position must survive a
    # 100% exit: quantizing to 8 decimals used to round 0.000000005 to zero and refuse it.
    from ezchain_api.services.paper import _sell_quantity

    snapshot = make_snapshot(price=Decimal("2"), chain=CHAIN, address=TOKEN)
    req = OrderRequest(
        chain=CHAIN,
        token_address=TOKEN,
        side="sell",
        amount_usd=Decimal("0"),
        idempotency_key="dust-100",
        sell_percent=Decimal("100"),
    )
    qty = _sell_quantity(
        req,
        snapshot,
        Decimal("0.000000005"),
        Decimal("0.00000001"),
        mark_usable=True,
    )
    assert qty == Decimal("0.000000005")


class _ThinLiquidityJupiter(FakeJupiter):
    """A sell quote that can only fill half of the requested quantity."""

    async def quote_paper(
        self,
        *,
        token_address,
        side,
        amount_usd,
        quantity=None,
        slippage_bps=50,
    ):
        quote, token_in, token_out = await super().quote_paper(
            token_address=token_address,
            side=side,
            amount_usd=amount_usd,
            quantity=quantity,
            slippage_bps=slippage_bps,
        )
        if side == "sell" and quantity is not None:
            filled = quantity / 2
            quote = replace(quote, amount_in=filled, amount_out=filled * self.price)
        return quote, token_in, token_out


SOLANA = "solana"
MINT = "So11111111111111111111111111111111111111112"


def test_partial_fill_of_a_percent_exit(session, settings, dex) -> None:
    # A percent exit whose route can only fill part of the size books the executable
    # quantity and leaves the rest of the position held; it never pretends to be whole.
    dex.set(make_snapshot(price=Decimal("2"), chain=SOLANA, address=MINT))
    opened = place(
        session,
        settings,
        dex,
        FakeJupiter(price=Decimal("2")),
        make_request(side="buy", amount_usd="100", key="partial-buy", chain=SOLANA, token=MINT),
    )
    assert opened.status == "filled"
    sell = place(
        session,
        settings,
        dex,
        _ThinLiquidityJupiter(price=Decimal("2")),
        OrderRequest(
            chain=SOLANA,
            token_address=MINT,
            side="sell",
            amount_usd=Decimal("0"),
            idempotency_key="partial-sell",
            sell_percent=Decimal("100"),
        ),
    )
    assert sell.status == "filled"
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == sell.id))
    assert fill is not None
    assert fill.quantity == Decimal("25")
    held = paper._replay(paper._ledger_rows(session)).positions[
        paper.position_account(SOLANA, MINT)
    ][0]
    assert held == Decimal("25")


class _GrowingDex(FakeDexScreener):
    """Runs a position change once, between the exit's size read and its fill."""

    def __init__(self, snapshot, grow) -> None:
        super().__init__(snapshot)
        self._grow = grow
        self._grown = False

    async def get_token(self, chain, address, *, max_age_seconds=None):
        if not self._grown:
            self._grown = True
            await self._grow()
        return await super().get_token(chain, address, max_age_seconds=max_age_seconds)


def test_percent_exit_refuses_when_the_position_moves_before_the_fill(
    session, settings, jupiter
) -> None:
    # The exit is sized as a share of the position before the quote. If another order
    # grows the position in between, the quoted quantity no longer expresses the
    # request; the exit is refused POSITION_CHANGED instead of leaving a remainder.
    dex = FakeDexScreener(make_snapshot(price=Decimal("2"), chain=CHAIN, address=TOKEN))
    jupiter.price = Decimal("2")
    _open(session, settings, dex, jupiter, key="grow-buy")

    async def grow() -> None:
        inner = OrmSession(bind=session.get_bind(), expire_on_commit=False)
        try:
            inner_dex = FakeDexScreener(
                make_snapshot(price=Decimal("2"), chain=CHAIN, address=TOKEN)
            )
            inner_jupiter = FakeJupiter(price=Decimal("2"))
            await paper.place_order(
                inner,
                make_request(side="buy", amount_usd="10", key="grow-second-buy"),
                settings,
                inner_dex,
                make_router(inner_dex, inner_jupiter),
            )
        finally:
            inner.close()

    growing = _GrowingDex(make_snapshot(price=Decimal("2"), chain=CHAIN, address=TOKEN), grow)
    sell = place(
        session,
        settings,
        growing,
        jupiter,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="sell",
            amount_usd=Decimal("0"),
            idempotency_key="grow-sell",
            sell_percent=Decimal("100"),
        ),
    )
    assert sell.status == "rejected"
    assert sell.reason == "POSITION_CHANGED"


@pytest.mark.parametrize(
    "changed",
    [
        pytest.param({"sell_percent": Decimal("100")}, id="percent"),
        pytest.param({"sell_initials": True}, id="initials"),
    ],
)
def test_same_key_with_a_different_exit_conflicts(session, settings, dex, jupiter, changed) -> None:
    # One idempotency key names one payload: a retry that changes how much of the
    # position is sold must raise a conflict, never silently replay the first exit.
    _open(session, settings, dex, jupiter, key="fp-buy")
    first = place(
        session,
        settings,
        dex,
        jupiter,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="sell",
            amount_usd=Decimal("0"),
            idempotency_key="fp-sell",
            sell_percent=Decimal("25"),
        ),
    )
    assert first.status == "filled"
    retry = {
        "chain": CHAIN,
        "token_address": TOKEN,
        "side": "sell",
        "amount_usd": Decimal("0"),
        "idempotency_key": "fp-sell",
        "sell_percent": Decimal("25"),
        **changed,
    }
    with pytest.raises(paper.IdempotencyConflict):
        place(session, settings, dex, jupiter, OrderRequest(**retry))
