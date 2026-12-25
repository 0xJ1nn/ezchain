# SPDX-License-Identifier: AGPL-3.0-or-later
"""The price a paper order may fill at when a venue quotes far better than the market.

A paper order always fills, so it would book a gain no real order gets: a real one either
receives the quoted price or fails. A quote more than 1% better than a fresh, independent
market price is therefore booked at the market price (ADR-0063). A worse quote is never
improved, and with no fresh market price to compare, the quote stands. Live orders do not
use this: their signed minimum already decides.

When the two prices are not even close, one of them is wrong and neither says which. Booking
either would write a false number into an append-only ledger, so nothing is booked (ADR-0064).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import ROUND_FLOOR, Decimal, localcontext

from .money import exact_product
from .reason_codes import PAPER_PRICE_CAPPED, PRICE_SOURCES_DISAGREE
from .types import Quote, RiskReason, TokenSnapshot

#: The finest unit a token here has; used when the provider does not name the token's own.
MAX_DECIMALS = 18

#: How much better than the market a paper fill may be.
MAX_PAPER_IMPROVEMENT = Decimal("0.01")

#: How many times apart the quote and the market may be before neither is believed.
MAX_PRICE_RATIO = Decimal(2)


def _fresh_mark(
    quote: Quote, snapshot: TokenSnapshot | None, max_mark_age_seconds: float, now: datetime | None
) -> Decimal | None:
    """The market price a quote can be compared with, or ``None`` when there is not one."""
    mark = None if snapshot is None else snapshot.price_usd
    if (
        snapshot is None
        or mark is None
        or not mark.is_finite()
        or mark <= 0
        or snapshot.stale
        or snapshot.source is None
        or snapshot.source.is_stale(max_mark_age_seconds, now)
        or quote.price <= 0
        or quote.amount_out <= 0
    ):
        return None
    return mark


def price_conflict(
    quote: Quote,
    snapshot: TokenSnapshot | None,
    *,
    max_mark_age_seconds: float,
    now: datetime | None = None,
) -> RiskReason | None:
    """Why a paper order must not be booked: the quote and the market are far apart.

    A buy is refused in both directions. A sell is refused only when the quote is far
    *better* than the market. A far worse one is what a collapsing token looks like, and an
    exit must stay possible, so it fills at the quote and never at the higher market price.
    """
    mark = _fresh_mark(quote, snapshot, max_mark_age_seconds, now)
    if mark is None:
        return None
    above = quote.price > exact_product(mark, MAX_PRICE_RATIO)
    below = mark > exact_product(quote.price, MAX_PRICE_RATIO)
    if not (above or (below and quote.side == "buy")):
        return None
    return RiskReason(
        PRICE_SOURCES_DISAGREE,
        detail={"quoted_price": str(quote.price), "market_price": str(mark)},
    )


def cap_paper_quote(
    quote: Quote,
    snapshot: TokenSnapshot | None,
    *,
    max_mark_age_seconds: float,
    now: datetime | None = None,
) -> tuple[Quote, RiskReason | None]:
    """The quote a paper order trades at, and the note to record when it was capped."""
    mark = _fresh_mark(quote, snapshot, max_mark_age_seconds, now)
    if mark is None:
        return quote, None
    if quote.side == "sell":
        if quote.price <= exact_product(mark, 1 + MAX_PAPER_IMPROVEMENT):
            return quote, None
        amount_out = exact_product(quote.amount_in, mark)
    else:
        if quote.price >= exact_product(mark, 1 - MAX_PAPER_IMPROVEMENT):
            return quote, None
        # Rounded down to the token's own precision, so a full exit leaves no dust. The
        # quoted amount never shows that precision: a provider drops trailing zeros.
        places = quote.amount_out_decimals
        with localcontext() as context:
            context.prec = 60
            amount_out = (quote.amount_in / mark).quantize(
                Decimal(1).scaleb(-(MAX_DECIMALS if places is None else places)),
                rounding=ROUND_FLOOR,
            )
        if amount_out <= 0:
            return quote, None
    floor = quote.min_amount_out
    capped = replace(
        quote,
        amount_out=amount_out,
        price=mark,
        min_amount_out=None if floor is None else min(floor, amount_out),
    )
    return capped, RiskReason(
        PAPER_PRICE_CAPPED,
        detail={"quoted_price": str(quote.price), "market_price": str(mark)},
    )


__all__ = ["MAX_PAPER_IMPROVEMENT", "MAX_PRICE_RATIO", "cap_paper_quote", "price_conflict"]
