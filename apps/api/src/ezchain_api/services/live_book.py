# SPDX-License-Identifier: AGPL-3.0-or-later
"""The live book's writer: a receipt-derived Fill becomes sealed live ledger rows.

It is the paper writer's path with the book as a parameter, not a second accountant:
the same ``ledger_seal.commit`` in the same transaction as the legs it covers, the same
``LedgerEntryRow`` table, and the same read models filtered by ``book``. It never runs
while the server's mode is not live, and it never creates a key, a gate record or a
spend budget: those are the owner's, and this module refuses rather than guessing.

Idempotency is the broadcast claim id. A Fill carries its ``order_id``, which is the
claim id the executor wrote before the venue saw the order, so a replayed receipt finds
its group already booked and appends nothing. The claim check runs under the ledger's
seal lock, so two workers cannot both pass it for the same claim.
"""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ezchain_core import Fill, Journal, book_for_mode, journal_from_fill, utcnow
from ezchain_core.ledger import BOOK_LIVE, LedgerEntry, cash_account

from ..models import LedgerEntryRow
from . import ledger_seal
from .paper import GENESIS_GROUP, ensure_wallets

LIVE_GENESIS_GROUP = GENESIS_GROUP


class LiveWriteRefused(RuntimeError):
    """A live write that the book, the mode or the receipt does not allow."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def live_book(mode: str) -> str:
    """The live book for a server mode, or a refusal when the mode is not live."""
    book = book_for_mode(mode)
    if book != BOOK_LIVE:
        raise LiveWriteRefused("GATE_NOT_MET", f"the server mode is {mode!r}, not live")
    return book


def ensure_live_genesis(session: Session, starting_cash_usd: Decimal) -> None:
    """The live book's own genesis journal, exactly once, with its own seal head."""
    if starting_cash_usd <= 0:
        raise LiveWriteRefused("INVALID_AMOUNT", "live starting cash must be positive")
    ensure_wallets(session)
    existing = session.scalar(
        select(LedgerEntryRow.id)
        .where(LedgerEntryRow.group_id == LIVE_GENESIS_GROUP, LedgerEntryRow.book == BOOK_LIVE)
        .limit(1)
    )
    if existing is not None:
        return
    entries: tuple[LedgerEntry, ...] = (
        LedgerEntry(
            cash_account(), "USD", starting_cash_usd, starting_cash_usd, "genesis", book=BOOK_LIVE
        ),
        LedgerEntry(
            "equity:genesis",
            "USD",
            -starting_cash_usd,
            -starting_cash_usd,
            "genesis",
            book=BOOK_LIVE,
        ),
    )
    for entry in entries:
        session.add(LedgerEntryRow(**entry.to_row(LIVE_GENESIS_GROUP)))
    ledger_seal.commit(session)


def book_live_fill(
    session: Session,
    fill: Fill,
    *,
    mode: str,
    chain: str,
    token_address: str,
    avg_cost_usd: Decimal = Decimal(0),
    cost_basis_usd: Decimal | None = None,
) -> Journal | None:
    """Book one live fill, or return ``None`` when its claim is already journaled.

    The journal is built from the receipt (the Fill), never from a quote. The group id is
    ``fill:<claim id>``, so a replay is recognised by the same group the executor wrote.
    """
    book = live_book(mode)
    if fill.order_id == "":
        raise LiveWriteRefused("JOURNAL_FAILED", "a fill without an order id cannot be booked")
    group_id = f"fill:{fill.order_id}"
    # The claim check and the append are one critical section: on PostgreSQL a second
    # worker would otherwise pass the same check before either commits, and the seal lock
    # it then waits on would serialize two appends of the same claim.
    ledger_seal.lock(session)
    existing = session.scalar(
        select(LedgerEntryRow.id)
        .where(LedgerEntryRow.group_id == group_id, LedgerEntryRow.book == book)
        .limit(1)
    )
    if existing is not None:
        return None
    if not fill.bookable:
        raise LiveWriteRefused("UNBOOKABLE_RECEIPT", "the receipt is rejected or unsized")
    if fill.side == "sell" and cost_basis_usd is None and avg_cost_usd <= Decimal(0):
        # A sell removes the sold quantity at its cost basis and books the difference as
        # realized PnL; a missing basis would book the whole proceeds as profit.
        raise LiveWriteRefused(
            "MISSING_COST_BASIS",
            "a live sell needs the position's average cost or its explicit cost basis",
        )
    journal = journal_from_fill(
        fill,
        chain=chain,
        token_address=token_address,
        avg_cost_usd=avg_cost_usd,
        cost_basis_usd=cost_basis_usd,
        book=book,
    )
    stamp = utcnow()
    for entry in journal.entries:
        stamped = replace(entry, group_id=group_id, created_at=stamp, book=book)
        session.add(LedgerEntryRow(**stamped.to_row(group_id)))
    # The seal covers the new rows in the same transaction, exactly as the paper path does.
    ledger_seal.commit(session)
    return journal


def read_book(session: Session, book: str) -> list[Any]:
    """One book's rows, through the one read helper. An unknown book refuses."""
    from .ledger_read import ledger_rows

    return ledger_rows(session, book)


def position_book(mode: str) -> str:
    """The book a ``PositionView`` read is computed in: the server's mode, never a request."""
    return book_for_mode(mode)


__all__ = [
    "LIVE_GENESIS_GROUP",
    "LiveWriteRefused",
    "book_live_fill",
    "ensure_live_genesis",
    "live_book",
    "position_book",
    "read_book",
]
