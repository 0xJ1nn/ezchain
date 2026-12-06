# SPDX-License-Identifier: AGPL-3.0-or-later
"""The ledger's paper and live books are one accountant with two partitions (GH-461).

The schema test is on SQLite because it is the suite's ordinary database; the seal and the
partition are dialect-independent. A live genesis is written directly here because no live
writer exists yet, which is exactly the state the split must already handle.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from ezchain_api.models import Base, LedgerEntryRow
from ezchain_api.services import account_read, paper
from ezchain_api.services.ledger_read import ledger_query, ledger_rows
from ezchain_core.ledger import BOOK_LIVE, BOOK_PAPER, cash_account, genesis_entries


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


def _seed_both_books(session: Session) -> None:
    paper.ensure_genesis(session, Decimal("100"))
    for entry in genesis_entries(Decimal("250")):
        row = entry.to_row("genesis")
        row["book"] = BOOK_LIVE
        session.add(LedgerEntryRow(**row))
    session.commit()


def _cash_minor(rows: list[LedgerEntryRow]) -> int:
    return sum(
        int(Decimal(str(row.usd_value)) * Decimal(10**8))
        for row in rows
        if row.account == cash_account()
    )


def test_a_paper_read_never_sums_a_live_row(session: Session) -> None:
    _seed_both_books(session)

    paper_rows = ledger_rows(session)
    live_rows = ledger_rows(session, BOOK_LIVE)

    assert {row.book for row in paper_rows} == {BOOK_PAPER}
    assert {row.book for row in live_rows} == {BOOK_LIVE}
    assert _cash_minor(paper_rows) == 100 * 10**8
    assert _cash_minor(live_rows) == 250 * 10**8
    assert _cash_minor(paper_rows + live_rows) == 350 * 10**8

    # The endpoint's own projection is scoped the same way; it does not see the live row.
    entries = account_read.ledger(session)
    assert entries
    assert {entry["kind"] for entry in entries} == {"genesis"}
    assert (
        sum(
            int(Decimal(entry["usd_value"]) * Decimal(10**8))
            for entry in entries
            if entry["account"] == cash_account()
        )
        == 100 * 10**8
    )


def test_an_unknown_book_is_refused_not_read_as_paper(session: Session) -> None:
    with pytest.raises(ValueError, match="unknown book"):
        ledger_query("both")
    with pytest.raises(ValueError, match="unknown book"):
        ledger_rows(session, "testnet")


def test_each_book_has_its_own_genesis_single_writer(session: Session) -> None:
    """The unique index is per book: the live genesis is not the paper one's duplicate."""
    _seed_both_books(session)
    for entry in genesis_entries(Decimal("1")):
        row = entry.to_row("genesis")
        row["book"] = BOOK_PAPER
        session.add(LedgerEntryRow(**row))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
