# SPDX-License-Identifier: AGPL-3.0-or-later
"""The persisted ledger's tamper-evidence, checked on the write path and on read.

The seal is a chained SHA-256 over the ordered tape, computed by the Rust kernel and
served through :mod:`ezchain_api.native`; the Python implementation in
:mod:`ezchain_core.ledger` remains the oracle and is never a fallback.
Computing it is not enough: it only proves tamper-evidence when a tape is compared against a
head that was recorded earlier and is outside the tape's own rows. This module keeps that head
in ``ledger_seal`` and verifies it in three places:

* before a journal commit, so a row edited behind the ledger's back refuses the next write;
* after the new legs are flushed and in the same transaction, so the recorded head always
  describes exactly the tape that was committed (CONTRACT I1);
* on the reconciliation read, so an operator sees the mismatch instead of a clean report.

There is no repair path. A mismatch is evidence, not something the reader fixes in place: the
write is refused, the reconciliation check fails, and both page the operator with the
``LEDGER_SEAL_MISMATCH`` code (SAFETY.md §4, LEDGER.md §4).

A deployment that predates the seal table has no recorded head. The first journal commit
records one over the tape as it stands; that one-time trust-on-first-use is unavoidable because
the earlier tape was never sealed. Every commit after it is checked.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from ezchain_core.ledger import (
    LedgerEntry,
    LedgerSeal,
    LedgerTamperedError,
    entry_from_row,
)

from ..models import LedgerEntryRow, LedgerSealRow
from ..native import seal_entries, verify_seal

LOGGER = logging.getLogger("ezchain.ledger.seal")
SEAL_ID = "ledger"
# The kernel reports Python's full `LedgerTamperedError` text; the stored reason keeps the
# positional part only, so the operator-facing detail stays as it was.
_MISMATCH_PREFIX = "ledger seal mismatch: "


class LedgerSealError(LedgerTamperedError):
    """The persisted tape no longer matches the head recorded for it."""

    code = "LEDGER_SEAL_MISMATCH"


def _page(reason: str) -> None:
    """Emit the operator alert for a tape that failed verification."""
    LOGGER.critical("ledger_seal_mismatch reason=%s", reason)


def read_tape(session: Session, *, include_pending: bool) -> tuple[LedgerEntry, ...]:
    """The sealed projection of the persisted tape, in journal order.

    ``include_pending`` decides whether rows that are staged but not flushed are part of the
    tape. The pre-commit check must see only committed rows, so it disables autoflush; the
    post-flush check sees the new legs because they are now in the transaction.
    """
    query = select(LedgerEntryRow).order_by(LedgerEntryRow.seq)
    if include_pending:
        rows = session.scalars(query).all()
    else:
        with session.no_autoflush:
            rows = session.scalars(query).all()
    return tuple(entry_from_row(row) for row in rows)


def recorded_seal(session: Session) -> LedgerSeal | None:
    """The head recorded for the persisted tape, or ``None`` before the first seal."""
    with session.no_autoflush:
        row = session.get(LedgerSealRow, SEAL_ID)
    if row is None:
        return None
    return LedgerSeal(count=row.count, head=row.head)


def mismatch(session: Session) -> str | None:
    """Why the committed tape disagrees with its recorded head, or ``None`` when it agrees.

    ``None`` also covers an unsealed deployment: there is no head to disagree with yet.
    """
    recorded = recorded_seal(session)
    if recorded is None:
        return None
    try:
        verify_seal(read_tape(session, include_pending=False), recorded)
    except LedgerTamperedError as exc:
        return str(exc).removeprefix(_MISMATCH_PREFIX)
    return None


def verify(session: Session) -> None:
    """Refuse when the committed tape no longer matches its recorded head.

    Raises :class:`LedgerSealError` (a :class:`LedgerTamperedError`) and pages the operator.
    An unsealed deployment passes once, and the caller records the first head.
    """
    reason = mismatch(session)
    if reason is not None:
        _page(reason)
        raise LedgerSealError(f"ledger seal mismatch: {reason}")


def lock(session: Session) -> None:
    """Take the seal row's lock before a caller checks what it is about to append.

    A claim check and the append it guards are two steps. On PostgreSQL a second worker
    can pass the same check before either commits, and then the seal lock serializes two
    appends of the same claim; taking the lock first makes the check and the append one
    critical section. The select is explicit so a session that already holds the row
    still reads and locks its current state.
    """
    with session.no_autoflush:
        session.execute(select(LedgerSealRow).where(LedgerSealRow.id == SEAL_ID).with_for_update())


def commit(session: Session) -> None:
    """Verify the committed tape, commit the staged journal, and record its new head.

    The verification runs first, so a tampered row refuses the write before anything is
    flushed. The new head is written in the same transaction as the legs it covers, so a
    crash can never leave the head ahead of or behind the tape.

    The seal row is locked before the tape is read. Two writers that both verify head H
    could otherwise commit in an order that leaves the stored head covering only one of
    the two new groups, and the next journal would refuse a false
    ``LEDGER_SEAL_MISMATCH`` until an operator intervened. SQLite serializes writers, so
    there the lock is a no-op and the single writer is the engine's own assumption; on
    PostgreSQL ``SELECT … FOR UPDATE`` serializes the verify-and-seal step.

    ``Session.get()`` hands back a row the session already holds without reading it
    again, so a lock taken after ``recorded_seal()`` or ``mismatch()`` in the same open
    transaction verifies the head as it was cached, not as it is. Every caller must
    start from a session that has not read the seal row, or refresh it first.
    """
    with session.no_autoflush:
        row = session.get(LedgerSealRow, SEAL_ID, with_for_update=True)
    verify(session)
    session.flush()
    seal = seal_entries(read_tape(session, include_pending=True))
    if row is None:
        session.add(LedgerSealRow(id=SEAL_ID, count=seal.count, head=seal.head))
    else:
        row.count = seal.count
        row.head = seal.head
    session.commit()


__all__ = [
    "SEAL_ID",
    "LedgerSealError",
    "commit",
    "lock",
    "mismatch",
    "read_tape",
    "recorded_seal",
    "verify",
]
