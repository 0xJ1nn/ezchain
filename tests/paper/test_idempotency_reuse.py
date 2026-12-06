# SPDX-License-Identifier: AGPL-3.0-or-later
"""Idempotency: retrying with the same key never double-submits."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import select

from ezchain_api.models import LedgerEntryRow, PaperFillRow, PaperOrderRow
from ezchain_api.services import paper

from .conftest import TOKEN, make_request, make_snapshot, place


def _counts(session) -> tuple[int, int, int]:
    orders = len(session.scalars(select(PaperOrderRow)).all())
    fills = len(session.scalars(select(PaperFillRow)).all())
    groups = len(set(session.scalars(select(LedgerEntryRow.group_id)).all()))
    return orders, fills, groups


def test_same_key_returns_same_order(session, settings, dex, jupiter) -> None:
    dex.set(make_snapshot(price=Decimal("2"), address=TOKEN))
    jupiter.price = Decimal("2")
    first = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(side="buy", amount_usd="10", key="idem-00000001"),
    )
    assert first.status == "filled"
    before = _counts(session)

    # Retry with the same key must not create a second order or fill.
    second = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(side="buy", amount_usd="10", key="idem-00000001"),
    )
    assert second.id == first.id
    assert second.status == first.status
    # One order, one fill, and only the genesis group plus the order's own group.
    assert _counts(session) == before
    assert before[0] == 1 and before[1] == 1 and before[2] == 2


def test_same_key_with_a_different_payload_is_a_conflict(session, settings, dex, jupiter) -> None:
    dex.set(make_snapshot(price=Decimal("2"), address=TOKEN))
    jupiter.price = Decimal("2")
    first = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(side="buy", amount_usd="10", key="idem-00000002"),
    )
    assert first.status == "filled"
    before = _counts(session)

    with pytest.raises(paper.IdempotencyConflict):
        place(
            session,
            settings,
            dex,
            jupiter,
            make_request(side="buy", amount_usd="20", key="idem-00000002"),
        )

    # The first order is untouched and the conflicting retry wrote nothing.
    session.expire_all()
    stored = session.get(PaperOrderRow, first.id)
    assert stored is not None and stored.amount_usd == Decimal("10")
    assert _counts(session) == before


def test_resuming_an_order_that_already_filled_refuses_a_second_fill(
    session, settings, dex, jupiter
) -> None:
    import asyncio

    from .conftest import make_router

    dex.set(make_snapshot(price=Decimal("2"), address=TOKEN))
    jupiter.price = Decimal("2")
    request = make_request(side="buy", amount_usd="10", key="idem-resume-filled")
    first = place(session, settings, dex, jupiter, request)
    assert first.status == "filled"

    # The background completion raced the retry: the resume must notice the row is no
    # longer pending and replay the outcome instead of entering the fill window again.
    resumed = asyncio.run(
        paper.place_order(
            session,
            request,
            settings,
            dex,
            make_router(dex, jupiter),
            resume_order=first,
        )
    )

    assert resumed.id == first.id
    assert resumed.status == "filled"
    assert _counts(session) == (1, 1, 2)
