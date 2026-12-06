# SPDX-License-Identifier: AGPL-3.0-or-later
"""Idempotency: retrying with the same key never double-submits."""

from __future__ import annotations

from decimal import Decimal

from ezchain_api.services import paper
from ezchain_core import OrderRequest

from .conftest import CHAIN, TOKEN, make_request, make_snapshot, place


def test_same_key_returns_same_order(session, settings, dex, jupiter) -> None:
    dex.set(make_snapshot(price=Decimal("2"), address=TOKEN))
    jupiter.price = Decimal("2")
    first = place(
        session, settings, dex, jupiter,
        make_request(side="buy", amount_usd="10", key="idem-00000001"),
    )
    assert first.status == "filled"

    # Retry with the same key must not create a second order or fill.
    second = place(
        session, settings, dex, jupiter,
        make_request(side="buy", amount_usd="10", key="idem-00000001"),
    )
    assert second.id == first.id
    assert second.status == first.status
