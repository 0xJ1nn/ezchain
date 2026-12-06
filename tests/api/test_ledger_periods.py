# SPDX-License-Identifier: AGPL-3.0-or-later
"""A locked period seals its tape, refuses a write inside it, and detects a changed row (GH-155).

The period is an operator's close record, not a balance: these tests pin the seal, the
write guard and the refusal to repair a changed row.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, func, select, update
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from tests.paper.conftest import (
    FakeDexScreener,
    FakeJupiter,
    make_request,
    make_settings,
    make_snapshot,
    place,
)

from ezchain_api.models import Base, LedgerEntryRow
from ezchain_api.services import ledger_periods, paper
from ezchain_core import utcnow

NOW = utcnow()
START = NOW - timedelta(hours=1)
END = NOW + timedelta(hours=1)


@pytest.fixture
def session() -> Session:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine, expire_on_commit=False) as db:
        yield db
    engine.dispose()


def _genesis(session: Session) -> None:
    paper.ensure_genesis(session, Decimal("10000"))


def test_locking_records_the_seal_and_verifying_it_twice_is_identical(session: Session) -> None:
    _genesis(session)
    period = ledger_periods.lock_period(
        session,
        book="paper",
        starts_at=START,
        ends_at=END,
        actor_kind="human",
        actor_id="human:operator",
    )

    assert period.entry_count == 2
    first = ledger_periods.verify_period(session, period)
    second = ledger_periods.verify_period(session, period)
    assert first == second
    assert first["head"] == period.seal_head
    assert first["ok"] is True


def test_a_changed_row_is_reported_and_never_repaired(session: Session) -> None:
    _genesis(session)
    period = ledger_periods.lock_period(
        session,
        book="paper",
        starts_at=START,
        ends_at=END,
        actor_kind="human",
        actor_id="human:operator",
    )
    tampered = session.scalar(
        select(LedgerEntryRow).where(LedgerEntryRow.account == "cash:USD").limit(1)
    )
    original = Decimal(str(tampered.usd_value))
    session.execute(
        update(LedgerEntryRow)
        .where(LedgerEntryRow.id == tampered.id)
        .values(usd_value=original + Decimal("1"))
    )
    session.commit()

    with pytest.raises(ledger_periods.PeriodTampered):
        ledger_periods.verify_period(session, period)
    session.expire_all()
    after = session.get(LedgerEntryRow, tampered.id)
    assert Decimal(str(after.usd_value)) == original + Decimal("1")


def test_a_write_dated_inside_a_locked_period_is_refused(session: Session) -> None:
    settings = make_settings()
    dex = FakeDexScreener(make_snapshot(price=Decimal("2000"), liquidity=Decimal("500000")))
    jupiter = FakeJupiter()
    _genesis(session)
    ledger_periods.lock_period(
        session,
        book="paper",
        starts_at=START,
        ends_at=END,
        actor_kind="human",
        actor_id="human:operator",
    )
    before = session.scalar(select(func.count()).select_from(LedgerEntryRow))

    order = place(session, settings, dex, jupiter, make_request(amount_usd="100", key="locked"))

    assert order.status == "rejected"
    assert order.reason == "PERIOD_LOCKED"
    assert session.scalar(select(func.count()).select_from(LedgerEntryRow)) == before


def test_the_guard_accepts_a_time_outside_every_lock(session: Session) -> None:
    _genesis(session)
    ledger_periods.lock_period(
        session,
        book="paper",
        starts_at=START,
        ends_at=END,
        actor_kind="human",
        actor_id="human:operator",
    )
    ledger_periods.assert_unlocked(session, book="paper", when=END + timedelta(seconds=1))
    with pytest.raises(ledger_periods.PeriodLocked):
        ledger_periods.assert_unlocked(session, book="paper", when=NOW)


def test_overlapping_and_malformed_periods_are_refused(session: Session) -> None:
    _genesis(session)
    ledger_periods.lock_period(
        session,
        book="paper",
        starts_at=START,
        ends_at=END,
        actor_kind="human",
        actor_id="human:operator",
    )
    with pytest.raises(ledger_periods.PeriodInvalid, match="overlap"):
        ledger_periods.lock_period(
            session,
            book="paper",
            starts_at=NOW,
            ends_at=END + timedelta(hours=1),
            actor_kind="human",
            actor_id="human:operator",
        )
    with pytest.raises(ledger_periods.PeriodInvalid, match="timezone"):
        ledger_periods.lock_period(
            session,
            book="paper",
            starts_at=datetime(2026, 1, 1),
            ends_at=datetime(2026, 1, 2),
            actor_kind="human",
            actor_id="human:operator",
        )
    with pytest.raises(ledger_periods.PeriodInvalid, match="precede"):
        ledger_periods.lock_period(
            session,
            book="paper",
            starts_at=END + timedelta(hours=2),
            ends_at=END + timedelta(hours=1),
            actor_kind="human",
            actor_id="human:operator",
        )
    assert [period.book for period in ledger_periods.periods(session)] == ["paper"]


def test_each_book_has_its_own_periods(session: Session) -> None:
    _genesis(session)
    live = ledger_periods.lock_period(
        session,
        book="live",
        starts_at=datetime(2026, 1, 1, tzinfo=UTC),
        ends_at=datetime(2026, 2, 1, tzinfo=UTC),
        actor_kind="human",
        actor_id="human:operator",
    )
    assert live.entry_count == 0
    ledger_periods.assert_unlocked(session, book="paper", when=datetime(2026, 1, 15, tzinfo=UTC))
