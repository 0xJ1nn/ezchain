"""A token that is not verified safe produces no new position, but an exit still settles."""

from __future__ import annotations

from sqlalchemy import func, select

from ezchain_api.models import PaperFillRow, PaperOrderRow

from .conftest import make_request, make_snapshot, place


def test_a_flagged_token_produces_no_buy(
    session, settings, dex, jupiter
) -> None:
    dex.set(make_snapshot(safety={"status": "flagged", "reason": "SELLS_BLOCKED"}))

    order = place(session, settings, dex, jupiter, make_request(amount_usd="100", key="flagged-buy"))

    assert order.status == "rejected"
    assert order.reason == "SAFETY_UNVERIFIED"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


def test_an_unknown_safety_verdict_produces_no_buy(
    session, settings, dex, jupiter
) -> None:
    dex.set(make_snapshot(safety={"status": "unknown", "reason": "SAFETY_NOT_IMPLEMENTED"}))

    order = place(session, settings, dex, jupiter, make_request(amount_usd="100", key="unknown-buy"))

    assert order.status == "rejected"
    assert order.reason == "SAFETY_UNVERIFIED"


def test_a_flagged_token_still_lets_a_position_exit(
    session, settings, dex, jupiter
) -> None:
    dex.set(make_snapshot())
    bought = place(session, settings, dex, jupiter, make_request(amount_usd="100", key="exit-buy"))
    assert bought.status == "filled"

    dex.set(make_snapshot(safety={"status": "flagged", "reason": "SELLS_BLOCKED"}))
    sold = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(
            side="sell",
            quantity="0.05",
            reduce_only=True,
            key="exit-sell",
        ),
    )

    assert sold.status == "filled"
    assert session.scalar(select(func.count()).select_from(PaperOrderRow)) == 2
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 2
