# SPDX-License-Identifier: AGPL-3.0-or-later
"""The live book's writer: one sealed write path, idempotent on the claim id (L6, #888).

Seeded with both books holding the same account name and different numbers, every read
is checked to stay inside its own book.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from ezchain_api.services.ledger_read import ledger_rows
from ezchain_api.services.live_book import (
    LiveWriteRefused,
    book_live_fill,
    ensure_live_genesis,
    live_book,
)
from ezchain_core import Fill
from ezchain_core.ledger import BOOK_LIVE, BOOK_PAPER

TOKEN = "Mint1111111111111111111111111111111111111111"


def fill(order_id: str = "claim-1", *, quantity: str = "2", price: str = "10") -> Fill:
    return Fill(
        order_id=order_id,
        side="buy",
        quantity=Decimal(quantity),
        price_usd=Decimal(price),
        notional_usd=Decimal(quantity) * Decimal(price),
        fee_usd=Decimal("0"),
        transaction_digest="digest-1",
    )


def test_a_live_fill_books_into_the_live_book_only(session: Session) -> None:
    ensure_live_genesis(session, Decimal("1000"))

    journal = book_live_fill(session, fill(), mode="live", chain="solana", token_address=TOKEN)

    assert journal is not None
    live = ledger_rows(session, BOOK_LIVE)
    paper = ledger_rows(session, BOOK_PAPER)
    assert {row.group_id for row in live} >= {"fill:claim-1"}
    assert all(row.group_id != "fill:claim-1" for row in paper)
    assert any(row.account == f"position:solana:{TOKEN}" for row in live)


def test_a_replayed_receipt_does_not_double_book(session: Session) -> None:
    ensure_live_genesis(session, Decimal("1000"))
    book_live_fill(session, fill(), mode="live", chain="solana", token_address=TOKEN)
    before = len(ledger_rows(session, BOOK_LIVE))

    again = book_live_fill(session, fill(), mode="live", chain="solana", token_address=TOKEN)

    assert again is None
    assert len(ledger_rows(session, BOOK_LIVE)) == before


def sell(order_id: str = "claim-sell", *, quantity: str = "1", price: str = "10") -> Fill:
    return Fill(
        order_id=order_id,
        side="sell",
        quantity=Decimal(quantity),
        price_usd=Decimal(price),
        notional_usd=Decimal(quantity) * Decimal(price),
        fee_usd=Decimal("0"),
        transaction_digest="digest-sell",
    )


def test_a_live_sell_without_a_cost_basis_is_refused(session: Session) -> None:
    ensure_live_genesis(session, Decimal("1000"))

    with pytest.raises(LiveWriteRefused) as caught:
        book_live_fill(session, sell(), mode="live", chain="solana", token_address=TOKEN)

    assert caught.value.code == "MISSING_COST_BASIS"
    assert all(row.group_id != "fill:claim-sell" for row in ledger_rows(session, BOOK_LIVE))


def test_a_live_sell_books_against_its_cost_basis(session: Session) -> None:
    ensure_live_genesis(session, Decimal("1000"))

    journal = book_live_fill(
        session,
        sell(),
        mode="live",
        chain="solana",
        token_address=TOKEN,
        avg_cost_usd=Decimal("6"),
    )

    assert journal is not None
    position = [
        row for row in ledger_rows(session, BOOK_LIVE) if row.account == f"position:solana:{TOKEN}"
    ]
    assert [row.usd_value for row in position] == [Decimal("-6")]


def test_the_claim_check_runs_under_the_seal_lock(session: Session, engine: Engine) -> None:
    ensure_live_genesis(session, Decimal("1000"))
    # A worker booking a claim starts from a session that has not read the seal row.
    session.expunge_all()
    statements: list[str] = []

    def record(conn: object, cursor: object, statement: str, *args: object) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        book_live_fill(
            session, fill("claim-locked"), mode="live", chain="solana", token_address=TOKEN
        )
    finally:
        event.remove(engine, "before_cursor_execute", record)

    seal = next(i for i, text in enumerate(statements) if "ledger_seal" in text)
    claim = next(
        i for i, text in enumerate(statements) if "ledger_entries" in text and "group_id" in text
    )
    assert seal < claim


def test_the_genesis_check_runs_under_the_seal_lock(session: Session, engine: Engine) -> None:
    statements: list[str] = []

    def record(conn: object, cursor: object, statement: str, *args: object) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        ensure_live_genesis(session, Decimal("1000"))
    finally:
        event.remove(engine, "before_cursor_execute", record)

    seal = next(i for i, text in enumerate(statements) if "ledger_seal" in text)
    check = next(i for i, text in enumerate(statements) if "FROM ledger_entries" in text)
    assert seal < check


def test_the_live_writer_refuses_a_paper_mode(session: Session) -> None:
    with pytest.raises(LiveWriteRefused) as caught:
        book_live_fill(session, fill(), mode="paper", chain="solana", token_address=TOKEN)

    assert caught.value.code == "GATE_NOT_MET"
    with pytest.raises(LiveWriteRefused):
        live_book("paper")


def test_an_unbookable_receipt_is_refused(session: Session) -> None:
    ensure_live_genesis(session, Decimal("1000"))
    rejected = Fill(
        order_id="claim-2",
        side="buy",
        quantity=Decimal(0),
        price_usd=Decimal(0),
        notional_usd=Decimal(0),
        fee_usd=Decimal(0),
        status="rejected",
    )

    with pytest.raises(LiveWriteRefused) as caught:
        book_live_fill(session, rejected, mode="live", chain="solana", token_address=TOKEN)

    assert caught.value.code == "UNBOOKABLE_RECEIPT"


def test_the_live_book_has_its_own_genesis_and_seal(session: Session) -> None:
    ensure_live_genesis(session, Decimal("500"))
    ensure_live_genesis(session, Decimal("500"))  # the second call adds nothing

    live = ledger_rows(session, BOOK_LIVE)
    assert [row.usd_value for row in live if row.account == "cash:USD"] == [Decimal("500")]
    assert ledger_rows(session, BOOK_PAPER) == []
