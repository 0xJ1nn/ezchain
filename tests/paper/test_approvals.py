# SPDX-License-Identifier: AGPL-3.0-or-later
"""An agent's order waits for a person; approval is a gate on the one execution path.

The lifecycle is declared once: ``pending`` waits for a person, ``approved`` is the single
claim a decision takes, and it ends in ``executed`` or ``failed``; ``rejected``,
``expired`` and ``superseded`` are terminal refusals. Every test here exercises one of the
issue's acceptance criteria, including the failure paths: an unreadable queue and an
expired approval both refuse with a reason code rather than placing an order.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from ezchain_api.actor import ACTOR_AGENT, ACTOR_HUMAN, ACTOR_STRATEGY, OrderActor
from ezchain_api.models import (
    AutomationSettingRow,
    Base,
    LedgerEntryRow,
    OrderApprovalRow,
    PaperFillRow,
    PaperOrderRow,
    StrategyRow,
)
from ezchain_api.services import approvals, paper
from ezchain_core import OrderRequest, TakeProfitTarget

from .conftest import (
    FakeDexScreener,
    FakeJupiter,
    make_request,
    make_router,
    make_settings,
    make_snapshot,
    place,
)

AGENT = OrderActor(ACTOR_AGENT, "key-agent-1", owner="alice")
OTHER_AGENT = OrderActor(ACTOR_AGENT, "key-agent-2", owner="bob")
PERSON = OrderActor(ACTOR_HUMAN, "deployment", owner="deployment")
ALICE = OrderActor(ACTOR_HUMAN, "alice-user", owner="alice")


def _place_agent(
    session: Session,
    settings: Any,
    dex: FakeDexScreener,
    jupiter: FakeJupiter,
    request: Any,
    actor: OrderActor = AGENT,
) -> PaperOrderRow:
    import asyncio

    return asyncio.run(
        paper.place_order(
            session,
            request,
            settings,
            dex,
            make_router(dex, jupiter),
            actor=actor,  # type: ignore[arg-type]
        )
    )


def _strategy(
    session: Session,
    strategy_id: str,
    *,
    created_by: OrderActor | None,
) -> None:
    session.add(
        StrategyRow(
            id=strategy_id,
            name=strategy_id,
            chain="blast",
            token_address="0x0000000000000000000000000000000000000abc",
            token_symbol="TEST",
            kind="dca",
            params={"order_usd": 100, "interval_minutes": 60},
            status="active",
            created_by_kind=None if created_by is None else created_by.kind,
            created_by_id=None if created_by is None else created_by.id,
            created_by_owner=None if created_by is None else created_by.owner,
        )
    )
    session.commit()


def _approve(session: Session, settings: Any, approval_id: str) -> tuple[Any, Any]:
    import asyncio

    dex = FakeDexScreener(make_snapshot())
    jupiter = FakeJupiter()
    return asyncio.run(
        paper.approve_order(
            session,
            approval_id,
            settings,
            dex,  # type: ignore[arg-type]
            make_router(dex, jupiter),
            person=PERSON,
        )
    )


# ---------------------------------------------------------------------------
# Pending: an agent order does not execute on its own
# ---------------------------------------------------------------------------


def test_an_agent_order_lands_pending_and_does_not_fill(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-pending-1"))

    assert order.status == "pending_approval"
    assert order.reason == "AWAITING_APPROVAL"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0
    assert (
        session.scalar(select(LedgerEntryRow.id).where(LedgerEntryRow.group_id == order.id)) is None
    )
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    assert approval.status == "pending"
    assert approval.intent["idempotency_key"] == "appr-pending-1"
    assert (order.actor_kind, order.actor_id) == (ACTOR_AGENT, "key-agent-1")


def test_the_approver_sees_the_servers_risk_decision_and_quote(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """The evidence a person reads is the server's, recorded before the queue."""
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-evidence-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None

    decision = approval.risk_decision
    assert decision["stage"] == "post_quote"
    assert decision["allowed"] is True
    assert decision["reasons"] == []
    assert decision["quote"]["kind"] == "paper_mark"
    assert decision["cost_preview"]["fill_fee_usd"] == str(
        Decimal(decision["cost_preview"]["fill_fee_usd"])
    )
    # The stored intent is the agent's request; nothing in it came from a person.
    assert approval.decided_by_kind is None
    assert approval.decision_note is None


def test_a_person_can_still_trade_without_an_approval(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = place(session, settings, dex, jupiter, make_request(key="appr-human-1"))

    assert order.status == "filled"
    assert approvals.by_order(session, order.id) is None


def test_a_strategy_created_by_an_agent_is_gated(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """The previous test asserted every strategy order bypasses the queue; that was false.

    ``resolve_actor`` mapped any ``strategy_id`` to ``ACTOR_STRATEGY``, so an agent key
    holding only ``trade`` could create a strategy and run it unattended. The gate now
    keys on the automation's creating principal, which an agent-created strategy carries.
    """
    _strategy(session, "strategy-agent", created_by=AGENT)

    order = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(key="appr-strategy-agent-1", strategy_id="strategy-agent"),
    )

    assert order.status == "pending_approval"
    assert order.reason == "AWAITING_APPROVAL"
    assert (order.actor_kind, order.actor_id) == (ACTOR_STRATEGY, "strategy-agent")
    assert approvals.by_order(session, order.id) is not None
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


def test_a_strategy_created_by_a_person_is_not_gated(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """A person's own automation is not an agent order; they already chose to run it."""
    _strategy(session, "strategy-human", created_by=PERSON)

    order = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(key="appr-strategy-human-1", strategy_id="strategy-human"),
    )

    assert order.status == "filled"
    assert (order.actor_kind, order.actor_id) == (ACTOR_STRATEGY, "strategy-human")
    assert approvals.by_order(session, order.id) is None


def test_a_strategy_of_unknown_provenance_is_gated(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """A strategy that cannot say who wrote it must not run unattended by default."""
    _strategy(session, "strategy-legacy", created_by=None)

    order = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(key="appr-strategy-legacy-1", strategy_id="strategy-legacy"),
    )

    assert order.status == "pending_approval"
    assert approvals.by_order(session, order.id) is not None


def test_a_consented_full_auto_owner_gets_agent_orders_that_fill(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    approvals.set_tier(
        session,
        tier="full_auto",
        actor=ALICE,
        settings=settings,
        acknowledge_risk=True,
    )

    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-fullauto-1"))

    assert order.status == "filled"
    assert approvals.by_order(session, order.id) is None


def test_full_auto_does_not_authorize_another_users_agent_orders(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """The tier belongs to the ordering principal's owner, not the deployment workspace."""
    approvals.set_tier(
        session,
        tier="full_auto",
        actor=ALICE,
        settings=settings,
        acknowledge_risk=True,
    )

    alice = _place_agent(
        session,
        settings,
        dex,
        jupiter,
        make_request(key="appr-cross-a-1"),
        actor=AGENT,
    )
    bob = _place_agent(
        session,
        settings,
        dex,
        jupiter,
        make_request(key="appr-cross-b-1"),
        actor=OTHER_AGENT,
    )

    assert alice.status == "filled"
    assert bob.status == "pending_approval"
    assert approvals.by_order(session, bob.id) is not None


def test_a_strategy_created_by_an_agent_honours_its_owners_full_auto(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    _strategy(session, "strategy-agent-auto", created_by=AGENT)
    approvals.set_tier(
        session,
        tier="full_auto",
        actor=ALICE,
        settings=settings,
        acknowledge_risk=True,
    )

    order = place(
        session,
        settings,
        dex,
        jupiter,
        make_request(key="appr-strategy-auto-1", strategy_id="strategy-agent-auto"),
    )

    assert order.status == "filled"
    assert approvals.by_order(session, order.id) is None


def test_a_full_auto_setting_without_consent_refuses_the_order(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """An opt-in whose acknowledgement is missing must refuse, not quietly queue."""
    session.add(AutomationSettingRow(user_id="alice", tier="full_auto"))
    session.commit()

    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-no-consent-1"))

    assert order.status == "rejected"
    assert order.reason == "AUTOMATION_CONSENT_REQUIRED"
    assert approvals.by_order(session, order.id) is None
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


def test_an_agent_retry_returns_the_same_pending_order(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    request = make_request(key="appr-retry-1")
    first = _place_agent(session, settings, dex, jupiter, request)
    second = _place_agent(session, settings, dex, jupiter, request)

    assert second.id == first.id
    assert session.scalar(select(func.count()).select_from(OrderApprovalRow)) == 1


# ---------------------------------------------------------------------------
# Approve: it executes, through the standard path, once
# ---------------------------------------------------------------------------


def test_approving_executes_the_stored_order_through_the_standard_path(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-exec-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None

    row, placed = _approve(session, settings, approval.id)

    assert placed.id == order.id
    assert placed.status == "filled"
    assert row.status == "executed"
    assert row.decided_by_kind == ACTOR_HUMAN
    assert row.decided_by_id == "deployment"
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == order.id))
    assert fill is not None
    assert fill.notional_usd == Decimal("100")
    legs = list(session.scalars(select(LedgerEntryRow).where(LedgerEntryRow.group_id == order.id)))
    assert legs
    # The fill is attributed to the agent that proposed it, not the person who approved it.
    assert {(leg.actor_kind, leg.actor_id) for leg in legs} == {(ACTOR_AGENT, "key-agent-1")}


def test_the_approved_order_keeps_its_stored_idempotency_key_and_one_fill(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-once-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None

    _approve(session, settings, approval.id)

    assert session.scalar(select(func.count()).select_from(PaperOrderRow)) == 1
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 1
    stored = session.scalar(select(PaperOrderRow))
    assert stored is not None
    assert stored.idempotency_key == "appr-once-1"


def test_a_second_approval_is_refused_as_not_pending(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-twice-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    _approve(session, settings, approval.id)

    with pytest.raises(approvals.ApprovalError) as caught:
        _approve(session, settings, approval.id)

    assert caught.value.code == "APPROVAL_NOT_PENDING"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 1


def test_an_agent_cannot_approve_its_own_proposal(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """The rule is the principal, not a scope: no agent principal may decide."""
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-self-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None

    with pytest.raises(approvals.ApprovalRequiresPerson) as caught:
        reject_person = OrderActor(ACTOR_AGENT, "key-agent-2")
        paper.reject_order(
            session, approval.id, person=reject_person, note="I approve my own trade"
        )

    assert caught.value.code == "APPROVAL_REQUIRES_PERSON"
    assert approvals.get(session, approval.id).status == "pending"  # type: ignore[union-attr]


def test_an_approved_order_the_risk_gate_refuses_is_recorded_failed(
    session: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """Approval is not a bypass: the stored order still runs the real gate at execution.

    The proposal passes risk when the agent makes it; the cash is spent before a person
    decides. Approving then re-runs the same path, which refuses the buy for
    ``INSUFFICIENT_CASH`` — and the approval records that outcome, not a fill.
    """
    settings = make_settings(paper_starting_cash_usd=Decimal("400"))
    order = _place_agent(
        session, settings, dex, jupiter, make_request(key="appr-refused-1", amount_usd="200")
    )
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    assert approval.status == "pending"

    import asyncio

    drained = asyncio.run(
        paper.place_order(
            session,
            make_request(key="appr-drain-1", amount_usd="200"),
            settings,
            dex,
            make_router(dex, jupiter),
            actor=OrderActor(ACTOR_HUMAN, "deployment"),
        )
    )
    assert drained.status == "filled"

    row, placed = _approve(session, settings, approval.id)

    assert placed.status == "rejected"
    assert placed.reason == "INSUFFICIENT_CASH"
    assert row.status == "failed"
    assert row.execution_reason == "INSUFFICIENT_CASH"
    assert (
        session.scalar(
            select(func.count()).select_from(PaperFillRow).where(PaperFillRow.order_id == order.id)
        )
        == 0
    )


def test_approving_an_unknown_approval_is_a_typed_404(session: Session, settings: Any) -> None:
    import asyncio

    with pytest.raises(approvals.ApprovalNotFound):
        asyncio.run(
            paper.approve_order(
                session,
                "missing-approval",
                settings,
                FakeDexScreener(make_snapshot()),  # type: ignore[arg-type]
                make_router(FakeDexScreener(make_snapshot()), FakeJupiter()),
                person=PERSON,
            )
        )


# ---------------------------------------------------------------------------
# Reject: refused with the person's reason
# ---------------------------------------------------------------------------


def test_rejecting_refuses_the_order_with_the_persons_reason(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-reject-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None

    row = paper.reject_order(
        session, approval.id, person=PERSON, note="liquidity too thin for $100"
    )

    assert row.status == "rejected"
    assert row.decision_note == "liquidity too thin for $100"
    assert row.decided_by_kind == ACTOR_HUMAN
    refreshed = session.get(PaperOrderRow, order.id)
    assert refreshed is not None
    assert refreshed.status == "rejected"
    assert refreshed.reason == "APPROVAL_REJECTED"
    assert refreshed.reasons is not None
    assert refreshed.reasons[0]["detail"]["note"] == "liquidity too thin for $100"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


def test_a_rejection_needs_a_reason(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-noreason-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None

    with pytest.raises(approvals.ApprovalError) as caught:
        paper.reject_order(session, approval.id, person=PERSON, note="   ")

    assert caught.value.code == "APPROVAL_DECISION_NOTE_INVALID"
    assert approvals.get(session, approval.id).status == "pending"  # type: ignore[union-attr]


def test_a_rejected_approval_cannot_be_approved_afterwards(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-reject-then-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    paper.reject_order(session, approval.id, person=PERSON, note="no")

    with pytest.raises(approvals.ApprovalError) as caught:
        _approve(session, settings, approval.id)

    assert caught.value.code == "APPROVAL_NOT_PENDING"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


# ---------------------------------------------------------------------------
# Expiry: five minutes, then fail closed
# ---------------------------------------------------------------------------


def test_a_pending_approval_expires_after_the_configured_window(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-expire-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    created = paper._aware(approval.created_at)
    expires = paper._aware(approval.expires_at)
    assert created is not None and expires is not None
    assert (expires - created).total_seconds() == float(settings.approval_ttl_seconds)


def test_an_expired_approval_refuses_with_a_reason_code(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-expired-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    approval.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()

    with pytest.raises(approvals.ApprovalError) as caught:
        _approve(session, settings, approval.id)

    assert caught.value.code == "APPROVAL_EXPIRED"
    refreshed = approvals.get(session, approval.id)
    assert refreshed is not None
    assert refreshed.status == "expired"
    stored = session.get(PaperOrderRow, order.id)
    assert stored is not None
    assert stored.status == "rejected"
    assert stored.reason == "APPROVAL_EXPIRED"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


def test_expiry_is_computed_on_read_without_writing(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-expire-read-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    approval.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()

    assert approvals.effective_status(approval) == "expired"
    # The read did not mutate the stored row.
    assert (
        session.scalar(select(OrderApprovalRow.status).where(OrderApprovalRow.id == approval.id))
        == "pending"
    )


def test_a_new_proposal_expires_the_old_pending_one(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    first = _place_agent(session, settings, dex, jupiter, make_request(key="appr-sweep-1"))
    older = approvals.by_order(session, first.id)
    assert older is not None
    older.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    session.commit()

    _place_agent(session, settings, dex, jupiter, make_request(key="appr-sweep-2"))

    session.refresh(older)
    assert older.status == "expired"
    first_refreshed = session.get(PaperOrderRow, first.id)
    assert first_refreshed is not None
    assert first_refreshed.reason == "APPROVAL_EXPIRED"


# ---------------------------------------------------------------------------
# Durability: the queue survives a restart
# ---------------------------------------------------------------------------


def test_a_pending_approval_survives_a_restart(tmp_path: Path) -> None:
    url = f"sqlite+pysqlite:///{tmp_path / 'approvals.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    settings = make_settings()
    maker = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with maker() as session:
            order = _place_agent(
                session,
                settings,
                FakeDexScreener(make_snapshot()),
                FakeJupiter(),
                make_request(key="appr-durable-1"),
            )
            approval_id = approvals.by_order(session, order.id).id  # type: ignore[union-attr]
        engine.dispose()

        # A fresh process, a fresh engine: the queue and its order are still there.
        engine = create_engine(url)
        with Session(engine, expire_on_commit=False) as session:
            row = approvals.get(session, approval_id)
            assert row is not None
            assert row.status == "pending"
            assert approvals.effective_status(row) == "pending"
            stored = session.get(PaperOrderRow, row.order_id)
            assert stored is not None
            assert stored.status == "pending_approval"
    finally:
        engine.dispose()


# ---------------------------------------------------------------------------
# Fail closed: an unreadable queue refuses
# ---------------------------------------------------------------------------


def test_an_unreadable_queue_refuses_the_order_closed(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter, monkeypatch: Any
) -> None:
    """A queue that cannot be read must never let an agent order through.

    The failure is a real poisoned transaction, not a clean Python raise: the probe's
    read fails on the database (a duplicate primary key at flush), SQLAlchemy marks the
    session rollback-only, and only ``session.rollback()`` in the handler lets the
    caller's ``_mark_rejected`` commit the typed refusal afterwards. Without the
    rollback this would raise ``PendingRollbackError`` out of the order service.
    """

    def poison(*_: Any, **__: Any) -> Any:
        for index in range(2):
            session.add(
                PaperOrderRow(
                    id="poison-duplicate",
                    idempotency_key=f"poison-{index}",
                    chain="blast",
                    token_address="0x0000000000000000000000000000000000000abc",
                    side="buy",
                    amount_usd=Decimal("1"),
                )
            )
        session.flush()
        return approvals.MANUAL

    monkeypatch.setattr(approvals, "read_tier", poison)

    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-broken-1"))

    assert order.status == "rejected"
    assert order.reason == "APPROVAL_STATE_UNREADABLE"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


def test_an_unreadable_approval_intent_refuses_to_execute(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-badintent-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    approval.intent = {"chain": "blast"}
    session.commit()

    with pytest.raises(approvals.ApprovalIntentInvalid) as caught:
        _approve(session, settings, approval.id)

    assert caught.value.code == "APPROVAL_INTENT_INVALID"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


@pytest.mark.parametrize(
    "exit_request",
    [
        replace(make_request(side="sell", amount_usd="0"), sell_percent=Decimal("25")),
        replace(make_request(side="sell", amount_usd="0"), sell_initials=True),
    ],
)
def test_a_server_sized_exit_round_trips_through_the_stored_intent(
    exit_request: Any,
) -> None:
    """A percent or initials exit is sized at execution, so its stored USD amount is 0."""
    rebuilt = approvals.intent_from_dict(approvals.intent_to_dict(exit_request))

    assert rebuilt.amount_usd == 0
    assert rebuilt.sell_percent == exit_request.sell_percent
    assert rebuilt.sell_initials == exit_request.sell_initials


def test_a_legacy_intent_without_the_exit_fields_still_reads() -> None:
    stored = approvals.intent_to_dict(make_request())
    stored.pop("sell_percent")
    stored.pop("sell_initials")

    rebuilt = approvals.intent_from_dict(stored)

    assert rebuilt.sell_percent is None
    assert rebuilt.sell_initials is False


def test_a_zero_amount_intent_with_no_size_field_still_fails_closed() -> None:
    with pytest.raises(approvals.ApprovalIntentInvalid):
        approvals.intent_from_dict(approvals.intent_to_dict(make_request(amount_usd="0")))


def test_a_queued_percent_exit_keeps_its_size_and_executes(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """A queued reduce-only exit must still be executable after approval."""
    dex.set(make_snapshot(price=Decimal("2")))
    jupiter.price = Decimal("2")
    opened = place(session, settings, dex, jupiter, make_request(key="pct-appr-buy"))
    assert opened.status == "filled"

    exit_request = replace(
        make_request(side="sell", key="pct-appr-sell"),
        amount_usd=Decimal("0"),
        sell_percent=Decimal("100"),
        reduce_only=True,
    )
    order = _place_agent(session, settings, dex, jupiter, exit_request)
    assert order.status == "pending_approval"
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    assert approval.intent["sell_percent"] == "100"

    row, placed = _approve(session, settings, approval.id)

    assert row.status == "executed"
    assert placed.status == "filled"
    fill = session.scalar(select(PaperFillRow).where(PaperFillRow.order_id == order.id))
    assert fill is not None
    assert fill.quantity == Decimal("50")


# ---------------------------------------------------------------------------
# The lifecycle and its next action
# ---------------------------------------------------------------------------


def test_every_state_names_its_next_action() -> None:
    assert approvals.NEXT_ACTIONS == {
        "pending": "approve_or_reject",
        "approved": "execute",
        "rejected": "none",
        "expired": "none",
        "superseded": "none",
        "executed": "none",
        "failed": "none",
    }
    assert set(approvals.APPROVAL_STATUSES) == set(approvals.NEXT_ACTIONS)


def test_an_unrecognised_stored_status_reads_as_failed(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-unknown-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    approval.status = "something-else"
    session.commit()

    assert approvals.effective_status(approval) == "failed"
    assert approvals.next_action("something-else") == "none"


def test_a_recorded_approval_reports_the_person_who_decided(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-who-1"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    row = paper.reject_order(session, approval.id, person=PERSON, note="not today")

    payload = approvals.to_dict(row)
    assert payload["decided_by"] == {"kind": ACTOR_HUMAN, "id": "deployment"}
    assert payload["status"] == "rejected"
    assert payload["next_action"] == "none"


def test_an_approval_with_no_expiry_is_expired_not_unbounded(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """A pending row with no recorded bound must not wait forever."""
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-null-expiry"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    approval.expires_at = None
    session.commit()

    assert approvals.effective_status(approval) == "expired"
    with pytest.raises(approvals.ApprovalError) as caught:
        _approve(session, settings, approval.id)

    assert caught.value.code == "APPROVAL_EXPIRED"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


def test_an_approval_older_than_the_window_is_refused_with_a_future_expiry(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """The record's age bounds it even when the stored ``expires_at`` was moved forward."""
    order = _place_agent(session, settings, dex, jupiter, make_request(key="appr-aged"))
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    now = datetime.now(UTC)
    approval.created_at = now - timedelta(seconds=settings.approval_ttl_seconds + 1)
    approval.expires_at = now + timedelta(hours=1)
    session.commit()

    with pytest.raises(approvals.ApprovalError) as caught:
        _approve(session, settings, approval.id)

    assert caught.value.code == "APPROVAL_EXPIRED"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


def test_the_stored_intent_round_trips_every_protection_field() -> None:
    """The stored intent is exactly what the person approves: no field may drop."""
    ladder = OrderRequest(
        chain="blast",
        token_address="0x0000000000000000000000000000000000000abc",
        side="buy",
        amount_usd=Decimal("100"),
        idempotency_key="intent-round-trip",
        stop_loss_pct=Decimal("8"),
        take_profit_levels=(
            TakeProfitTarget(gain_pct=Decimal("4")),
            TakeProfitTarget(gain_pct=Decimal("7"), fraction=Decimal("0.25")),
        ),
        trailing_pct=Decimal("1.5"),
    )
    assert approvals.intent_from_dict(approvals.intent_to_dict(ladder)) == ladder
    single = replace(ladder, take_profit_levels=(), take_profit_pct=Decimal("6"))
    assert approvals.intent_from_dict(approvals.intent_to_dict(single)) == single


def test_a_retry_with_different_protection_conflicts(
    session: Session, settings: Any, dex: FakeDexScreener, jupiter: FakeJupiter
) -> None:
    """One key names one payload: changed protection is a conflict, not a replay."""
    first = _place_agent(
        session,
        settings,
        dex,
        jupiter,
        replace(make_request(key="appr-protection"), stop_loss_pct=Decimal("8")),
    )
    assert first.status == "pending_approval"
    with pytest.raises(paper.IdempotencyConflict):
        _place_agent(
            session,
            settings,
            dex,
            jupiter,
            replace(make_request(key="appr-protection"), stop_loss_pct=Decimal("10")),
        )
