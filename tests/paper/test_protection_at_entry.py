# SPDX-License-Identifier: AGPL-3.0-or-later
"""Protection arms created at entry are linked to the position/order."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from ezchain_api.models import ProtectionArmRow
from ezchain_core import OrderRequest, TakeProfitTarget

from .conftest import CHAIN, TOKEN, make_snapshot, place


def _buy(session, settings, dex, jupiter, **protection: object):
    dex.set(make_snapshot(price=Decimal("2"), address=TOKEN))
    jupiter.price = Decimal("2")
    return place(
        session,
        settings,
        dex,
        jupiter,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            amount_usd=Decimal("100"),
            idempotency_key=f"pae-{len(protection)}-{sorted(protection)}",
            **protection,  # type: ignore[arg-type]
        ),
    )


def test_stop_loss_arm_created_at_entry(session, settings, dex, jupiter) -> None:
    order = _buy(session, settings, dex, jupiter, stop_loss_pct=Decimal("8"))
    assert order.status == "filled"
    arms = session.scalars(
        select(ProtectionArmRow).where(ProtectionArmRow.token_address == TOKEN)
    ).all()
    assert [arm.kind for arm in arms] == ["stop_loss"]
    sl = arms[0]
    assert sl.order_id == order.id
    assert sl.params.get("loss_pct") == "8"


def test_laddered_take_profit_and_trailing_created_at_entry(
    session, settings, dex, jupiter
) -> None:
    order = _buy(
        session,
        settings,
        dex,
        jupiter,
        stop_loss_pct=Decimal("8"),
        take_profit_levels=(
            TakeProfitTarget(gain_pct=Decimal("4")),
            TakeProfitTarget(gain_pct=Decimal("7")),
            TakeProfitTarget(gain_pct=Decimal("10")),
        ),
        trailing_pct=Decimal("1.5"),
    )
    assert order.status == "filled"
    arms = {
        arm.kind: arm
        for arm in session.scalars(
            select(ProtectionArmRow).where(ProtectionArmRow.token_address == TOKEN)
        ).all()
    }
    assert sorted(arms) == ["stop_loss", "take_profit", "trailing_stop"]
    assert all(arm.order_id == order.id for arm in arms.values())
    assert all(arm.status == "armed" for arm in arms.values())

    levels = arms["take_profit"].params["levels"]
    assert [level["gain_pct"] for level in levels] == ["4", "7", "10"]
    assert sum(Decimal(level["fraction"]) for level in levels) == Decimal("1")
    assert arms["trailing_stop"].params == {"trailing_pct": "1.5"}


def test_ladder_over_three_targets_is_refused(session, settings, dex, jupiter) -> None:
    order = _buy(
        session,
        settings,
        dex,
        jupiter,
        take_profit_levels=tuple(
            TakeProfitTarget(gain_pct=Decimal(str(gain))) for gain in (4, 7, 10, 14)
        ),
    )
    assert order.status == "rejected"
    assert order.reason == "PROTECTION_PARAM_RANGE"
    assert session.scalars(select(ProtectionArmRow)).all() == []


def test_single_and_laddered_take_profit_are_exclusive(session, settings, dex, jupiter) -> None:
    order = _buy(
        session,
        settings,
        dex,
        jupiter,
        take_profit_pct=Decimal("10"),
        take_profit_levels=(TakeProfitTarget(gain_pct=Decimal("4")),),
    )
    assert order.status == "rejected"
    assert order.reason == "PROTECTION_CONFLICT"
    assert session.scalars(select(ProtectionArmRow)).all() == []
