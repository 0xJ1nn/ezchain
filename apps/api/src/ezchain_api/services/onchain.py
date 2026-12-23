# SPDX-License-Identifier: AGPL-3.0-or-later
"""Verify tracked balances and positions against the chain, and quarantine a drift.

This is the chain-side half of reconciliation. ``reconciliation.py`` re-derives every
journal group, fill and position from the persisted ledger; this module asks the chain what
it actually holds and compares, per book, exactly. It never corrects a row: a disagreement
opens a quarantine that blocks new risk on that chain until an operator clears it, and an
unreadable balance is reported as unverified rather than treated as zero.

The reader is injected, one capability per chain. No code here branches on a chain name:
a chain that cannot answer is a chain with no reader, which is a typed "unknown".
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ezchain_core import utcnow
from ezchain_core.ledger import (
    BOOK_PAPER,
    LedgerEntry,
    position_account,
    replay_position,
)
from ezchain_core.reason_codes import reason

from ..models import LedgerQuarantineRow, TrackedAccountRow
from ..offload import on_worker
from .ledger_read import ledger_rows

DRIFT = "RECONCILE_DRIFT"
UNVERIFIED = "RECONCILE_UNVERIFIED"
POSITION_PREFIX = "position:"
# A token quantity is an 18-decimal number, not money: a chain balance can differ by
# dust from transfers outside this deployment. Eight decimals is the ledger's own unit.
QUANTITY_TOLERANCE = Decimal("0.00000001")


@runtime_checkable
class ChainBalanceReader(Protocol):
    """What a chain must answer to be verified. ``None`` means the read failed."""

    async def token_balance(
        self, *, chain: str, address: str, token_address: str
    ) -> Decimal | None: ...


@dataclass(frozen=True)
class Drift:
    """One account whose chain balance disagrees with the ledger."""

    chain: str
    account: str
    expected: str
    observed: str | None
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "chain": self.chain,
            "account": self.account,
            "expected": self.expected,
            "observed": self.observed,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class Verification:
    """The result of one verification pass. ``checked`` is positions compared."""

    book: str
    checked: int
    drifts: tuple[Drift, ...]
    unverified: tuple[Drift, ...]

    @property
    def ok(self) -> bool:
        return not self.drifts and not self.unverified

    def to_dict(self) -> dict[str, Any]:
        return {
            "book": self.book,
            "checked": self.checked,
            "ok": self.ok,
            "drifts": [item.to_dict() for item in self.drifts],
            "unverified": [item.to_dict() for item in self.unverified],
        }


def _positions(session: Session, book: str) -> dict[tuple[str, str], Decimal]:
    """Every held position in one book, replayed from that book's rows only."""
    grouped: dict[str, list[Any]] = {}
    for row in ledger_rows(session, book):
        if row.account.startswith(POSITION_PREFIX):
            grouped.setdefault(row.account, []).append(row)
    holds: dict[tuple[str, str], Decimal] = {}
    for account, rows in grouped.items():
        entries = [
            LedgerEntry(
                account=row.account,
                asset=row.asset,
                amount=Decimal(str(row.amount)),
                usd_value=Decimal(str(row.usd_value)),
                kind=row.kind,
            )
            for row in rows
        ]
        quantity, _cost = replay_position(entries)
        if quantity == 0:
            continue
        chain, token_address = account[len(POSITION_PREFIX) :].split(":", 1)
        holds[(chain, token_address)] = quantity
    return holds


def _tracked(session: Session, book: str) -> dict[str, str]:
    rows = session.scalars(
        select(TrackedAccountRow)
        .where(TrackedAccountRow.book == book)
        .order_by(TrackedAccountRow.created_at, TrackedAccountRow.id)
    ).all()
    return {row.chain: row.address for row in rows}


def track_account(session: Session, *, book: str, chain: str, address: str) -> None:
    """Record the wallet a book trades from, so its positions can be checked on chain.

    A book follows one wallet on each chain: the one recorded last. Changing the wallet
    while positions are open is a drift the next pass reports, never a silent reset.
    """
    if _tracked(session, book).get(chain) == address:
        return
    row = session.scalar(
        select(TrackedAccountRow).where(
            TrackedAccountRow.book == book,
            TrackedAccountRow.chain == chain,
            TrackedAccountRow.address == address,
        )
    )
    if row is None:
        session.add(TrackedAccountRow(book=book, chain=chain, address=address))
    else:
        row.created_at = utcnow()
    session.commit()


def _open(session: Session, *, book: str, chain: str, account: str, drift: Drift) -> bool:
    """Open one quarantine for ``account``; an active one is left as the evidence it is."""
    existing = session.scalar(
        select(LedgerQuarantineRow.id).where(
            LedgerQuarantineRow.book == book,
            LedgerQuarantineRow.chain == chain,
            LedgerQuarantineRow.account == account,
            LedgerQuarantineRow.cleared_at.is_(None),
        )
    )
    if existing is not None:
        return False
    session.add(
        LedgerQuarantineRow(
            book=book,
            chain=chain,
            account=account,
            reason=drift.reason,
            detail=drift.to_dict(),
            opened_at=utcnow(),
        )
    )
    return True


async def _compare(
    session: Session, readers: Mapping[str, ChainBalanceReader], book: str
) -> tuple[int, list[Drift], list[Drift]]:
    """Positions compared, those that disagree and those that could not be read."""
    holds = _positions(session, book)
    accounts = _tracked(session, book)
    # A chain read can take seconds; no transaction stays open across it.
    session.rollback()
    drifts: list[Drift] = []
    unverified: list[Drift] = []
    for (chain, token_address), expected in sorted(holds.items()):
        account = position_account(chain, token_address)
        reader = readers.get(chain)
        address = accounts.get(chain)
        observed: Decimal | None = None
        if reader is not None and address is not None:
            observed = await reader.token_balance(
                chain=chain, address=address, token_address=token_address
            )
        differs = observed is not None and abs(expected - observed) > QUANTITY_TOLERANCE
        if observed is None or differs:
            (drifts if differs else unverified).append(
                Drift(
                    chain=chain,
                    account=account,
                    expected=str(expected),
                    observed=None if observed is None else str(observed),
                    reason=DRIFT if differs else UNVERIFIED,
                )
            )
    return len(holds), drifts, unverified


async def verify_book(
    session: Session,
    *,
    readers: Mapping[str, ChainBalanceReader],
    book: str = BOOK_PAPER,
    settling: Callable[[], frozenset[str]] = frozenset,
    recheck_seconds: float = 0.0,
) -> Verification:
    """Compare every held position in ``book`` with the chain and quarantine a drift.

    The ledger is read, never written. A reader that is absent or answers ``None`` makes
    the position unverified: it is reported with its typed reason, and no number is
    invented to stand in for the chain's answer.

    A trade reaches the chain before the ledger can book it. ``settling`` names the chains
    with an order still out, and with ``recheck_seconds`` a drift must read the same twice:
    one that is only a trade in motion is reported as unverified, because a quarantine
    stops new buys until a person clears it.
    """
    moving = settling()
    checked, drifts, unverified = await _compare(session, readers, book)
    if drifts and recheck_seconds > 0:
        await asyncio.sleep(recheck_seconds)
        checked, again, unverified = await _compare(session, readers, book)
        unverified += [replace(d, reason=UNVERIFIED) for d in again if d not in drifts]
        drifts = [d for d in again if d in drifts]
    moving |= settling()
    unverified += [replace(d, reason=UNVERIFIED) for d in drifts if d.chain in moving]
    drifts = [d for d in drifts if d.chain not in moving]

    def record() -> None:
        # After every chain has answered, in one transaction on a worker: a write held
        # open across a network read would keep every other writer waiting for it.
        for drift in drifts:
            _open(session, book=book, chain=drift.chain, account=drift.account, drift=drift)
        session.commit()

    await on_worker(record)
    return Verification(
        book=book, checked=checked, drifts=tuple(drifts), unverified=tuple(unverified)
    )


def active_quarantines(session: Session, *, book: str | None = None) -> list[LedgerQuarantineRow]:
    query = select(LedgerQuarantineRow).where(LedgerQuarantineRow.cleared_at.is_(None))
    if book is not None:
        query = query.where(LedgerQuarantineRow.book == book)
    return list(
        session.scalars(query.order_by(LedgerQuarantineRow.opened_at, LedgerQuarantineRow.id))
    )


def active_quarantine(session: Session, *, book: str, chain: str) -> LedgerQuarantineRow | None:
    """The open quarantine that blocks new risk on ``chain`` in ``book``, if any."""
    return session.scalar(
        select(LedgerQuarantineRow)
        .where(
            LedgerQuarantineRow.book == book,
            LedgerQuarantineRow.chain == chain,
            LedgerQuarantineRow.cleared_at.is_(None),
        )
        .order_by(LedgerQuarantineRow.opened_at, LedgerQuarantineRow.id)
        .limit(1)
    )


@dataclass(frozen=True)
class Cleared:
    id: str
    cleared_at: datetime
    actor_kind: str
    actor_id: str


class QuarantineError(ValueError):
    """The quarantine cannot be cleared as asked."""


def clear_quarantine(
    session: Session, quarantine_id: str, *, actor_kind: str, actor_id: str, note: str | None = None
) -> Cleared:
    """An operator explains the drift. The row is kept; it just stops blocking risk."""
    row = session.get(LedgerQuarantineRow, quarantine_id)
    if row is None:
        raise QuarantineError(f"quarantine {quarantine_id!r} does not exist")
    if row.cleared_at is not None:
        raise QuarantineError(f"quarantine {quarantine_id!r} is already cleared")
    if not actor_id:
        raise QuarantineError("clearing a quarantine needs the operator's id")
    row.cleared_at = utcnow()
    row.cleared_by_kind = actor_kind
    row.cleared_by_id = actor_id
    row.note = note
    session.commit()
    return Cleared(id=row.id, cleared_at=row.cleared_at, actor_kind=actor_kind, actor_id=actor_id)


def quarantine_reason(code: str) -> str:
    """The taxonomy message, so a refusal and an alert say the same thing."""
    return reason(code).message


__all__ = [
    "DRIFT",
    "UNVERIFIED",
    "ChainBalanceReader",
    "Cleared",
    "Drift",
    "QuarantineError",
    "Verification",
    "active_quarantine",
    "active_quarantines",
    "clear_quarantine",
    "verify_book",
]
