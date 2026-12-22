# SPDX-License-Identifier: AGPL-3.0-or-later
"""An exit armed while a fill is being written never costs the fill.

The fill looks for armed exits of the kinds its ticket asks for, then writes its own in
the same transaction. On PostgreSQL another request can arm the same kind in between, and
the one-armed-exit-per-kind index refuses the whole group at commit.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from ezchain_api.actor import OrderActor
from ezchain_api.models import LedgerEntryRow, PaperFillRow, PaperOrderRow, ProtectionArmRow
from ezchain_api.services import paper, protection

from .conftest import make_request, make_router

PERSON = OrderActor("human", "owner")


def _rival(request: Any, arm_id: str, kind: str = "stop_loss") -> ProtectionArmRow:
    return ProtectionArmRow(
        id=arm_id,
        chain=request.chain,
        token_address=request.token_address,
        token_symbol="RIVAL",
        kind=kind,
        status="armed",
        params={f"{kind}_pct": "5"},
    )


@pytest.mark.parametrize("claimed_first", [True, False], ids=["claimed", "unclaimed"])
def test_a_rival_exit_is_kept_and_the_fill_still_lands_once(
    session: Session,
    engine: Engine,
    settings: Any,
    dex: Any,
    jupiter: Any,
    monkeypatch: pytest.MonkeyPatch,
    claimed_first: bool,
) -> None:
    request = replace(make_request(amount_usd="50"), stop_loss_pct=Decimal("8"))
    real = protection.create_arm
    calls: list[str] = []

    def create_arm(db: Session, **kwargs: Any) -> ProtectionArmRow:
        calls.append(kwargs["kind"])
        # The rival's row reaches the same index as this fill's own arm, so the commit is
        # refused. Once the fill has rolled back, the rival's own commit stands.
        db.add(_rival(request, "rival-staged"))

        def rival_commits(_session: Session) -> None:
            with sessionmaker(bind=engine)() as other:
                other.add(_rival(request, "rival-arm"))
                other.commit()

        event.listen(db, "after_rollback", rival_commits, once=True)
        return real(db, **kwargs)

    monkeypatch.setattr(protection, "create_arm", create_arm)

    pending = paper.claim_pending(session, request, PERSON)[0] if claimed_first else None
    order = asyncio.run(
        paper.place_order(
            session,
            request,
            settings,
            dex,
            make_router(dex, jupiter),
            actor=PERSON,
            resume_order=pending,
        )
    )

    assert calls == ["stop_loss"], "the second pass must see the rival and arm nothing"
    assert order.status == "filled"
    warned = [warning["code"] for warning in (order.policy_json or {})["warnings"]]
    assert warned.count("ARM_ALREADY_ARMED") == 1
    session.expire_all()
    assert [row.id for row in session.scalars(select(PaperOrderRow))] == [order.id]
    assert len(list(session.scalars(select(PaperFillRow)))) == 1
    armed = select(ProtectionArmRow.id).where(ProtectionArmRow.status == "armed")
    assert list(session.scalars(armed)) == ["rival-arm"]
    legs = list(session.scalars(select(LedgerEntryRow).where(LedgerEntryRow.group_id == order.id)))
    assert legs and sum(Decimal(str(leg.usd_value)) for leg in legs) == 0


def test_a_rival_for_every_kind_still_leaves_one_fill(
    session: Session,
    engine: Engine,
    settings: Any,
    dex: Any,
    jupiter: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A ticket with two kinds of exit can lose the race once for each of them."""
    request = replace(
        make_request(amount_usd="50"), stop_loss_pct=Decimal("8"), take_profit_pct=Decimal("20")
    )
    real = protection.create_arm
    rivals = iter(["stop_loss", "take_profit"])
    raced: list[str] = []

    def create_arm(db: Session, **kwargs: Any) -> ProtectionArmRow:
        kind = next(rivals, None) if kwargs["kind"] not in raced else None
        if kind is not None:
            raced.append(kind)
            db.add(_rival(request, f"staged-{kind}", kind))

            def rival_commits(_session: Session) -> None:
                with sessionmaker(bind=engine)() as other:
                    other.add(_rival(request, f"rival-{kind}", kind))
                    other.commit()

            event.listen(db, "after_rollback", rival_commits, once=True)
        return real(db, **kwargs)

    # One rival per pass: the first pass must not already meet the second one.
    passes: list[int] = []
    fill = paper._fill_quoted

    def one_pass(*args: Any, **kwargs: Any) -> PaperOrderRow:
        passes.append(1)
        return fill(*args, **kwargs)

    def first_of_each_pass(db: Session, **kwargs: Any) -> ProtectionArmRow:
        return create_arm(db, **kwargs) if len(raced) < len(passes) else real(db, **kwargs)

    monkeypatch.setattr(paper, "_fill_quoted", one_pass)
    monkeypatch.setattr(protection, "create_arm", first_of_each_pass)
    pending = paper.claim_pending(session, request, PERSON)[0]
    order = asyncio.run(
        paper.place_order(
            session,
            request,
            settings,
            dex,
            make_router(dex, jupiter),
            actor=PERSON,
            resume_order=pending,
        )
    )

    assert raced == ["stop_loss", "take_profit"]
    assert len(passes) == 3
    assert order.status == "filled"
    session.expire_all()
    assert len(list(session.scalars(select(PaperFillRow)))) == 1
    armed = select(ProtectionArmRow.id).where(ProtectionArmRow.status == "armed")
    assert sorted(session.scalars(armed)) == ["rival-stop_loss", "rival-take_profit"]


def test_only_the_armed_kind_index_is_retried() -> None:
    def refusal(text: str) -> IntegrityError:
        return IntegrityError("INSERT", {}, Exception(text))

    assert paper._lost_the_arm_race(refusal('unique "uq_protection_arms_one_armed_kind"'))
    assert paper._lost_the_arm_race(refusal("UNIQUE constraint failed: protection_arms.kind"))
    assert not paper._lost_the_arm_race(refusal("UNIQUE constraint failed: ledger_entries.id"))
