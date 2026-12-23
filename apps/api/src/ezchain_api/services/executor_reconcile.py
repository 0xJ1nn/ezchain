# SPDX-License-Identifier: AGPL-3.0-or-later
"""The boot pass over the executor's durable broadcast outbox.

The executor writes a claim before a venue sees an order and fsyncs it, so a process
that dies between the broadcast and the journal leaves durable evidence of what it sent.
A restarted process must reconcile that evidence before it places anything new: a claim
that reached the venue may have filled, and sending another order from the same wallet
would risk spending twice.

``Reconciler`` does the per-claim work. This module is the product composition that was
missing: it reads the configured outbox, asks the configured chain what happened to each
transaction, and books a recovered receipt through the ledger's one write path. A chain
that cannot answer leaves its claim pending: nothing invents a fill, and nothing closes
a claim to make room for a new order.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ezchain_core import Journal, book_for_mode, utcnow
from ezchain_executor import (
    AttemptLog,
    AttemptOutcome,
    BroadcastAttempt,
    ChainConfirmationVenue,
    FileAttemptLog,
    Reconciler,
    Reconciliation,
    RefusedOrder,
)

from ..config import Settings
from ..models import LedgerEntryRow
from . import ledger_seal


class LedgerJournalSink:
    """Append a reconciled journal to the ledger, idempotent on its group id.

    The outbox knows what the venue did; the ledger is the only accountant. This sink is
    the one place a recovered receipt becomes ledger rows, and it keeps the journal's own
    group id, so a second pass sees the group and appends nothing. Attribution the claim
    does not carry (an agent bucket) is left empty rather than guessed.
    """

    def __init__(self, session_factory: Callable[[], Session], *, book: str) -> None:
        self._session_factory = session_factory
        self._book = book

    def has_group(self, group_id: str) -> bool:
        with self._session_factory() as session:
            query = (
                select(LedgerEntryRow.id)
                .where(LedgerEntryRow.book == self._book, LedgerEntryRow.group_id == group_id)
                .limit(1)
            )
            return session.scalar(query) is not None

    def append(self, journal: Journal) -> None:
        with self._session_factory() as session:
            existing = session.scalar(
                select(LedgerEntryRow.id)
                .where(
                    LedgerEntryRow.book == self._book,
                    LedgerEntryRow.group_id == journal.group_id,
                )
                .limit(1)
            )
            if existing is not None:
                return
            stamp = utcnow()
            for entry in journal.entries:
                stamped = replace(
                    entry, group_id=journal.group_id, created_at=stamp, book=self._book
                )
                session.add(LedgerEntryRow(**stamped.to_row(journal.group_id)))
            # The seal is written in the same transaction as the legs it covers.
            ledger_seal.commit(session)


class ChainScopedAttemptLog:
    """One chain's view of the shared outbox.

    A status venue speaks one chain, and the venue protocol receives only the order id,
    so the reconcile runs once per chain over the claims that name it. Resolution goes to
    the shared log: a claim is closed once, for every chain.
    """

    def __init__(self, inner: AttemptLog, chain: str) -> None:
        self._inner = inner
        self._chain = chain

    def append(self, attempt: BroadcastAttempt) -> None:
        self._inner.append(attempt)

    def pending(self, *, before: datetime) -> tuple[BroadcastAttempt, ...]:
        return tuple(
            attempt
            for attempt in self._inner.pending(before=before)
            if attempt.chain == self._chain
        )

    def resolve(
        self, attempt_id: str, *, state: Literal["journaled", "failed"], reason: str | None = None
    ) -> None:
        self._inner.resolve(attempt_id, state=state, reason=reason)

    def refuse(self, refusal: RefusedOrder) -> None:
        # A refusal names no chain, so the chain filter has nothing to say about it: the
        # shared log is the one writer, and this view stays the same log for its methods.
        self._inner.refuse(refusal)

    def refusals(self, *, order_id: str | None = None) -> tuple[RefusedOrder, ...]:
        return self._inner.refusals(order_id=order_id)

    def outcome(self, attempt_id: str) -> AttemptOutcome | None:
        return self._inner.outcome(attempt_id)


async def reconcile_outbox(
    *,
    attempts: AttemptLog,
    readers: Mapping[str, object],
    sink: LedgerJournalSink,
    mode: str,
    min_age_seconds: float | None = None,
) -> tuple[Reconciliation, ...]:
    """Reconcile every chain the deployment can read, one chain at a time.

    A chain with no reader is skipped, not assumed: its claims stay pending and its
    wallet stays quarantined, which is the fail-closed answer to an unreadable chain.
    """
    rows: list[Reconciliation] = []
    for chain in sorted(readers):
        reconciler = Reconciler(
            attempts=ChainScopedAttemptLog(attempts, chain),
            sink=sink,
            venue=ChainConfirmationVenue(readers[chain]),  # type: ignore[arg-type]
            mode=mode,
            **({} if min_age_seconds is None else {"min_age_seconds": min_age_seconds}),
        )
        rows.extend(await reconciler.run())
    return tuple(rows)


async def reconcile_outbox_on_boot(
    settings: Settings, session_factory: Callable[[], Session], readers: Mapping[str, object]
) -> tuple[Reconciliation, ...]:
    """Run the configured boot pass, or nothing when the deployment configured neither."""
    path = (settings.executor_outbox_path or "").strip()
    if not path or not readers:
        return ()
    return await reconcile_outbox(
        attempts=FileAttemptLog(path),
        readers=readers,
        sink=LedgerJournalSink(session_factory, book=book_for_mode(settings.execution_mode)),
        mode=settings.execution_mode,
    )


__all__ = [
    "ChainScopedAttemptLog",
    "LedgerJournalSink",
    "reconcile_outbox",
    "reconcile_outbox_on_boot",
]
