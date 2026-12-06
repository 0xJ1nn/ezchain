# SPDX-License-Identifier: AGPL-3.0-or-later
"""The one place a ledger read chooses a book.

There is one accountant (CONTRACT I1) and two partitions of it: ``paper`` and ``live``.
Every read model goes through :func:`ledger_query` or :func:`ledger_rows`, so a paper read
cannot sum a live row even when both books share an account name. The book is never a
request parameter: it is the server's mode mapped by
:func:`ezchain_core.ledger.book_for_mode`, and a read names the book it was computed in.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from ezchain_core.ledger import BOOK_PAPER, BOOKS

from ..models import LedgerEntryRow


def ledger_query(book: str = BOOK_PAPER) -> Select[Any]:
    """A select over one book. An unknown book refuses rather than reading paper."""
    if book not in BOOKS:
        raise ValueError(f"unknown book {book!r}; expected one of {BOOKS}")
    return select(LedgerEntryRow).where(LedgerEntryRow.book == book)


def ledger_rows(session: Session, book: str = BOOK_PAPER) -> list[LedgerEntryRow]:
    """One book's entries in journal order, the only order a replay accepts."""
    return list(session.scalars(ledger_query(book).order_by(LedgerEntryRow.seq)))


__all__ = ["ledger_query", "ledger_rows"]
