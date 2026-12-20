# SPDX-License-Identifier: AGPL-3.0-or-later
"""Accounting periods: a locked window, its seal, and a verifier that re-derives it.

Closing a period is an operator act, not an inference from a timestamp. ``lock_period``
records the entry count and the chained head of every ledger row in ``[start, end)`` for
one book. From then on a journal leg dated inside that window is refused, and
``verify_period`` re-derives the digest from the persisted rows: the same tape always
produces the same digest, and a changed row is reported as a difference rather than
repaired. Nothing here writes a ledger row.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ezchain_core import utcnow
from ezchain_core.ledger import (
    BOOKS,
    LedgerSeal,
    LedgerTamperedError,
    entry_from_row,
)
from ezchain_core.money import to_minor_units

from ..models import LedgerEntryRow, LedgerPeriodRow
from ..native import replay_balances, seal_entries
from .ledger_read import ledger_query


class PeriodError(ValueError):
    """The period request is malformed or conflicts with an existing lock."""


class PeriodInvalid(PeriodError):
    pass


class PeriodLocked(PeriodError):
    """A write is dated inside a closed period."""

    def __init__(self, period: LedgerPeriodRow) -> None:
        self.period_id = period.id
        self.starts_at = _aware(period.starts_at)
        self.ends_at = _aware(period.ends_at)
        super().__init__(f"period {period.id} is locked ({self.starts_at} .. {self.ends_at})")


class PeriodTampered(LedgerTamperedError):
    """The persisted tape no longer re-derives the seal recorded at lock time."""


def _aware(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _validate(book: str, starts_at: datetime, ends_at: datetime) -> tuple[datetime, datetime]:
    if book not in BOOKS:
        raise PeriodInvalid(f"unknown book {book!r}; expected one of {BOOKS}")
    if starts_at.tzinfo is None or ends_at.tzinfo is None:
        raise PeriodInvalid("period bounds must be timezone-aware")
    start, end = _aware(starts_at), _aware(ends_at)
    if start >= end:
        raise PeriodInvalid("period start must precede its end")
    return start, end


def _rows_between(
    session: Session, book: str, starts_at: datetime, ends_at: datetime
) -> list[LedgerEntryRow]:
    return list(
        session.scalars(
            ledger_query(book)
            .where(LedgerEntryRow.created_at >= starts_at, LedgerEntryRow.created_at < ends_at)
            .order_by(LedgerEntryRow.seq)
        )
    )


def _seal(rows: list[LedgerEntryRow]) -> LedgerSeal:
    return seal_entries(entry_from_row(row) for row in rows)


def locked_period(session: Session, *, book: str, when: datetime) -> LedgerPeriodRow | None:
    """The lock covering ``when`` in ``book``, if any."""
    return session.scalar(
        select(LedgerPeriodRow)
        .where(
            LedgerPeriodRow.book == book,
            LedgerPeriodRow.starts_at <= when,
            LedgerPeriodRow.ends_at > when,
        )
        .order_by(LedgerPeriodRow.starts_at)
        .limit(1)
    )


def assert_unlocked(session: Session, *, book: str, when: datetime) -> None:
    """Refuse a journal leg dated inside a closed period."""
    period = locked_period(session, book=book, when=when)
    if period is not None:
        raise PeriodLocked(period)


def periods(session: Session, *, book: str | None = None) -> list[LedgerPeriodRow]:
    query = select(LedgerPeriodRow)
    if book is not None:
        query = query.where(LedgerPeriodRow.book == book)
    return list(session.scalars(query.order_by(LedgerPeriodRow.starts_at, LedgerPeriodRow.id)))


def lock_period(
    session: Session,
    *,
    book: str,
    starts_at: datetime,
    ends_at: datetime,
    actor_kind: str,
    actor_id: str,
) -> LedgerPeriodRow:
    """Close a window: record its seal, then refuse any new leg dated inside it."""
    start, end = _validate(book, starts_at, ends_at)
    if not actor_id:
        raise PeriodInvalid("closing a period needs the operator's id")
    overlap = session.scalar(
        select(LedgerPeriodRow.id).where(
            LedgerPeriodRow.book == book,
            LedgerPeriodRow.starts_at < end,
            LedgerPeriodRow.ends_at > start,
        )
    )
    if overlap is not None:
        raise PeriodInvalid(f"periods overlap an existing lock ({overlap})")
    rows = _rows_between(session, book, start, end)
    seal = _seal(rows)
    period = LedgerPeriodRow(
        book=book,
        starts_at=start,
        ends_at=end,
        entry_count=seal.count,
        seal_head=seal.head,
        locked_at=utcnow(),
        locked_by_kind=actor_kind,
        locked_by_id=actor_id,
    )
    session.add(period)
    session.commit()
    return period


def verify_range(
    session: Session, *, book: str, starts_at: datetime, ends_at: datetime
) -> dict[str, Any]:
    """Re-derive one window end to end: its seal, its group balance and its end balances."""
    start, end = _validate(book, starts_at, ends_at)
    rows = _rows_between(session, book, start, end)
    seal = _seal(rows)

    groups: dict[str, list[LedgerEntryRow]] = {}
    for row in rows:
        groups.setdefault(row.group_id, []).append(row)
    interleaved: list[str] = []
    for group_id, group_rows in groups.items():
        total = session.scalar(
            select(LedgerEntryRow.id)
            .where(
                LedgerEntryRow.book == book,
                LedgerEntryRow.group_id == group_id,
                (LedgerEntryRow.created_at < start) | (LedgerEntryRow.created_at >= end),
            )
            .limit(1)
        )
        if total is not None:
            interleaved.append(group_id)
        elif sum(to_minor_units(Decimal(str(row.usd_value))) for row in group_rows) != 0:
            interleaved.append(group_id)

    # The end state of the book is derived from every row before the window's end.
    tape = (
        entry_from_row(row)
        for row in session.scalars(
            ledger_query(book).where(LedgerEntryRow.created_at < end).order_by(LedgerEntryRow.seq)
        )
    )
    balances = [
        {"account": item.account, "amount": str(item.amount), "usd_minor": item.usd_minor}
        for item in replay_balances(tape)
    ]

    locked = locked_period(session, book=book, when=start)
    differences: list[str] = []
    recorded: dict[str, Any] | None = None
    if locked is not None and _aware(locked.starts_at) == start and _aware(locked.ends_at) == end:
        recorded = {"period_id": locked.id, "entry_count": locked.entry_count}
        if locked.entry_count != seal.count:
            differences.append(
                f"entry count {seal.count} does not match locked {locked.entry_count}"
            )
        if locked.seal_head != seal.head:
            differences.append("seal head does not match the locked head")
    if interleaved:
        differences.append(f"{len(interleaved)} group(s) are split across the window")

    return {
        "book": book,
        "from": start.isoformat(),
        "to": end.isoformat(),
        "entries": seal.count,
        "head": seal.head,
        "groups": len(groups),
        "interleaved_groups": sorted(interleaved),
        "balances": balances,
        "locked": recorded,
        "ok": not differences,
        "differences": differences,
    }


def verify_period(session: Session, period: LedgerPeriodRow) -> dict[str, Any]:
    """Re-verify a locked period; raise when the persisted tape no longer matches it."""
    report = verify_range(
        session,
        book=period.book,
        starts_at=_aware(period.starts_at),
        ends_at=_aware(period.ends_at),
    )
    if report["head"] != period.seal_head or report["entries"] != period.entry_count:
        raise PeriodTampered(
            f"period {period.id} no longer re-derives its seal: "
            f"recorded {period.entry_count}/{period.seal_head}, "
            f"found {report['entries']}/{report['head']}"
        )
    if not report["ok"]:
        raise PeriodTampered(f"period {period.id} has differences: {report['differences']}")
    return report


__all__ = [
    "PeriodError",
    "PeriodInvalid",
    "PeriodLocked",
    "PeriodTampered",
    "assert_unlocked",
    "lock_period",
    "locked_period",
    "periods",
    "verify_period",
    "verify_range",
]
