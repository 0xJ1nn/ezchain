"""Protection arms created at entry are linked to the position/order."""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy import select

from ezchain_api.models import ProtectionArmRow
from ezchain_api.services import paper
from ezchain_core import OrderRequest

from .conftest import CHAIN, TOKEN, make_request, make_snapshot, place


def test_stop_loss_arm_created_at_entry(session, settings, dex, jupiter) -> None:
    dex.set(make_snapshot(price=Decimal("2"), address=TOKEN))
    jupiter.price = Decimal("2")
    order = place(
        session, settings, dex, jupiter,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            amount_usd=Decimal("100"),
            idempotency_key="pae-buy",
            stop_loss_pct=Decimal("8"),
        ),
    )
    assert order.status == "filled"
    arms = session.scalars(
        select(ProtectionArmRow).where(ProtectionArmRow.token_address == TOKEN)
    ).all()
    assert any(a.kind == "stop_loss" for a in arms)
    sl = next(a for a in arms if a.kind == "stop_loss")
    assert sl.order_id == order.id
    assert sl.params.get("loss_pct") == "8"
