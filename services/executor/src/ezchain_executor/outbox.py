# SPDX-License-Identifier: AGPL-3.0-or-later
"""The broadcast outbox and the pass that reconciles it with the venue.

A fill can move money at the venue and leave no ledger entry if the process dies between
``submit`` and ``sink.append``. The ledger's one-write-path rule says nothing may write
``ledger_entries`` outside the sink, so the claim lives in a separate append-only outbox:
a row is written *before* the submit call, and a resolution is appended only after the
outcome is known. Adding a status column to a journal row would give the ledger two
lifecycles and let a reconciliation write accounting directly, which this boundary forbids.

The outbox is a protocol, not a database. :class:`FileAttemptLog` is the durable
implementation: one JSON object per line, flushed and fsynced before ``submit`` returns,
so a crash leaves a trace that a later process can read. :class:`MemoryAttemptLog` is the
in-memory equivalent for tests. Reconciliation reads the claim's persisted inputs, asks
the venue for the transaction's real state where it can answer, and either journals the
missing fill (idempotent on the group id) or leaves the claim pending for another pass.

Three rules keep a reconcile safe while a live pipeline is filling:

* Only claims older than ``min_age_seconds`` are read. A claim for an in-flight submit is
  younger than the pipeline's own deadline, so a live fill is never mistaken for a lost one.
* A journal group is checked before it is appended. A crash after the append but before
  the resolution must not book the same money twice.
* An unavailable or unknown venue answer leaves the claim pending with a typed reason.
  Only a venue that says it never filled resolves a claim as failed; a journal that fails
  to append stays pending too. Nothing invents a zero or a fill.
"""

from __future__ import annotations

import json
import os
import threading
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal, Protocol, cast, runtime_checkable

from ezchain_core import Fill, Journal, book_for_mode, exact_product, journal_from_fill, utcnow
from ezchain_core.filelock import exclusive_lock

from .journal import JournalSink
from .native import quantize_money

AttemptState = Literal["broadcast", "journaled", "failed"]
VenueState = Literal["filled", "not_found", "unknown"]
Outcome = Literal["journaled", "failed", "pending", "skipped", "unknown"]
# How old a broadcast is. ``in_flight`` is younger than the submit deadline; ``unconfirmed``
# has passed it but is still inside the stuck bound; ``stuck`` is past every bound and the
# transaction is unproven, so the wallet stays quarantined until a venue resolves it.
AttemptAge = Literal["in_flight", "unconfirmed", "stuck"]

# Both codes already own a taxonomy row; reconciliation is another emission site for them.
_NOT_FILLED = "VENUE_REJECTED"
_STATUS_UNKNOWN = "RECONCILIATION_FAILED"
_JOURNAL_FAILED = "JOURNAL_FAILED"
_UNPROVEN = "BROADCAST_UNKNOWN"


class AttemptConflict(ValueError):
    """A claim id is already recorded, and the payload it named cannot be replaced.

    A broadcast claim is the durable record that a key reached a venue. Reusing the key
    for a different payload after a restart would broadcast a second order under one
    claim, so it is refused as a conflict; a duplicate of the same payload is refused as
    a duplicate. Both are ``ValueError`` for callers that already catch the old refusal.
    """

    code = "IDEMPOTENCY_CONFLICT"


def _duplicate(attempt: BroadcastAttempt, existing: BroadcastAttempt) -> AttemptConflict:
    """The typed refusal for a claim id that is already on file."""
    if (
        attempt.payload_fingerprint is not None
        and existing.payload_fingerprint is not None
        and attempt.payload_fingerprint != existing.payload_fingerprint
    ):
        return AttemptConflict(f"attempt {attempt.id} is already recorded for a different payload")
    return AttemptConflict(f"attempt {attempt.id} is already recorded")


@dataclass(frozen=True)
class AttemptAgeBound:
    """When a claim is in flight, late, or unproven.

    ``timeout_seconds`` must match the pipeline's submit deadline, so a live submit is
    never classified as lost while it is still in flight. ``stuck_seconds`` is the longer
    bound after which the transaction is unproven and stays unknown: it is never resent,
    because the venue may have filled it and a second broadcast could spend twice.
    """

    timeout_seconds: float = 10.0
    stuck_seconds: float = 120.0

    def __post_init__(self) -> None:
        if self.timeout_seconds < 0 or self.stuck_seconds < 0:
            raise ValueError("an age bound cannot be negative")
        if self.stuck_seconds < self.timeout_seconds:
            raise ValueError("the stuck bound cannot be shorter than the submit deadline")

    def classify(self, attempt: BroadcastAttempt, *, now: datetime) -> AttemptAge:
        age = (now - attempt.created_at).total_seconds()
        if age < self.timeout_seconds:
            return "in_flight"
        if age < self.stuck_seconds:
            return "unconfirmed"
        return "stuck"


@dataclass(frozen=True)
class BroadcastAttempt:
    """The persisted inputs of one order at the moment it was broadcast."""

    id: str
    group_id: str
    chain: str
    token_address: str
    side: Literal["buy", "sell"]
    avg_cost_usd: Decimal
    position_cost_usd: Decimal
    transaction_digest: str | None
    created_at: datetime
    # The settlement wallet the order spends. ``None`` for a paper order with no wallet;
    # a live/testnet order always names it, so the quarantine guard can find its claims.
    wallet: str | None = None
    state: AttemptState = "broadcast"
    reason: str | None = None
    # The intent payload this claim id is bound to. A restart has no dedupe map, so this
    # is what lets the durable log tell a retry from a reused key with a changed order.
    payload_fingerprint: str | None = None
    # The chain height past which the signed transaction can never land (ADR-0060 §4).
    # ``None`` means it was not recorded, so expiry can never be proven and the claim
    # stays pending: unknown is not expired.
    last_valid_block_height: int | None = None


@dataclass(frozen=True)
class VenueTxStatus:
    """What the venue can prove about one broadcast transaction."""

    state: VenueState
    fill: Fill | None = None

    def __post_init__(self) -> None:
        if self.state == "filled" and self.fill is None:
            raise ValueError("a filled status must carry the venue's receipt")


@dataclass(frozen=True)
class Reconciliation:
    """One claim's disposition. ``pending``, ``skipped`` and ``unknown`` are not terminal."""

    attempt_id: str
    outcome: Outcome
    reason: str | None = None
    group_id: str | None = None


@runtime_checkable
class TransactionStatusVenue(Protocol):
    """A venue that can answer what happened to a broadcast transaction."""

    async def transaction_status(
        self, *, order_id: str, transaction_digest: str | None
    ) -> VenueTxStatus: ...


@runtime_checkable
class BlockHeightReader(Protocol):
    """A chain that can say its finalized height, for the blockhash-expiry rule."""

    async def finalized_block_height(self) -> int | None: ...


@runtime_checkable
class GroupAwareSink(Protocol):
    """A sink that can say whether a journal group is already booked."""

    def has_group(self, group_id: str) -> bool: ...


@dataclass(frozen=True)
class RefusedOrder:
    """Durable evidence that an order stopped before any broadcast.

    It is not a claim: nothing waits on it, no wallet is quarantined by it, and a retry
    with the same key is not blocked by it. It exists so a refusal still has a record
    after the process that made it is gone.
    """

    order_id: str
    payload_fingerprint: str | None
    reason: str
    refused_at: datetime


@runtime_checkable
class RefusalLog(Protocol):
    """Record one pre-broadcast refusal as append-only evidence."""

    def refuse(self, refusal: RefusedOrder) -> None: ...


@runtime_checkable
class AttemptLog(RefusalLog, Protocol):
    """Append a claim, then append its resolution. No row is ever edited or removed."""

    def append(self, attempt: BroadcastAttempt) -> None: ...

    def pending(self, *, before: datetime) -> tuple[BroadcastAttempt, ...]: ...

    def resolve(
        self, attempt_id: str, *, state: Literal["journaled", "failed"], reason: str | None = None
    ) -> None: ...

    def refusals(self, *, order_id: str | None = None) -> tuple[RefusedOrder, ...]: ...

    def outcome(self, attempt_id: str) -> AttemptOutcome | None: ...


@dataclass(frozen=True)
class AttemptOutcome:
    """One claim and what was later established about it. ``pending`` is not an answer."""

    attempt: BroadcastAttempt
    state: Literal["pending", "journaled", "failed"]
    reason: str | None = None


class MemoryAttemptLog:
    """An append-only attempt log for tests and for in-process deployments."""

    def __init__(self) -> None:
        self._attempts: dict[str, BroadcastAttempt] = {}
        self._resolutions: list[tuple[str, Literal["journaled", "failed"], str | None]] = []
        self._refusals: list[RefusedOrder] = []
        self._lock = threading.Lock()

    def append(self, attempt: BroadcastAttempt) -> None:
        with self._lock:
            existing = self._attempts.get(attempt.id)
            if existing is not None:
                raise _duplicate(attempt, existing)
            self._attempts[attempt.id] = attempt

    def pending(self, *, before: datetime) -> tuple[BroadcastAttempt, ...]:
        with self._lock:
            resolved = {attempt_id for attempt_id, _, _ in self._resolutions}
            return tuple(
                attempt
                for attempt in self._attempts.values()
                if attempt.id not in resolved and attempt.created_at <= before
            )

    def outcome(self, attempt_id: str) -> AttemptOutcome | None:
        with self._lock:
            attempt = self._attempts.get(attempt_id)
            if attempt is None:
                return None
            for closed_id, state, reason in self._resolutions:
                if closed_id == attempt_id:
                    return AttemptOutcome(attempt, state, reason)
            return AttemptOutcome(attempt, "pending")

    def resolve(
        self, attempt_id: str, *, state: Literal["journaled", "failed"], reason: str | None = None
    ) -> None:
        with self._lock:
            if attempt_id not in self._attempts:
                raise KeyError(attempt_id)
            if any(existing == attempt_id for existing, _, _ in self._resolutions):
                raise ValueError(f"attempt {attempt_id} is already resolved")
            self._resolutions.append((attempt_id, state, reason))

    def refuse(self, refusal: RefusedOrder) -> None:
        with self._lock:
            self._refusals.append(refusal)

    def refusals(self, *, order_id: str | None = None) -> tuple[RefusedOrder, ...]:
        with self._lock:
            return tuple(
                row for row in self._refusals if order_id is None or row.order_id == order_id
            )


def _encode(attempt: BroadcastAttempt) -> dict[str, Any]:
    row = asdict(attempt)
    row["avg_cost_usd"] = str(attempt.avg_cost_usd)
    row["position_cost_usd"] = str(attempt.position_cost_usd)
    row["created_at"] = attempt.created_at.isoformat()
    return row


def _decode(row: dict[str, Any]) -> BroadcastAttempt:
    return BroadcastAttempt(
        id=row["id"],
        group_id=row["group_id"],
        chain=row["chain"],
        token_address=row["token_address"],
        side=row["side"],
        avg_cost_usd=Decimal(row["avg_cost_usd"]),
        position_cost_usd=Decimal(row["position_cost_usd"]),
        transaction_digest=row["transaction_digest"],
        created_at=datetime.fromisoformat(row["created_at"]),
        wallet=row.get("wallet"),
        state=row.get("state", "broadcast"),
        reason=row.get("reason"),
        payload_fingerprint=row.get("payload_fingerprint"),
        last_valid_block_height=row.get("last_valid_block_height"),
    )


def _encode_refusal(refusal: RefusedOrder) -> dict[str, Any]:
    row = asdict(refusal)
    row["refused_at"] = refusal.refused_at.isoformat()
    return row


def _decode_refusal(row: dict[str, Any]) -> RefusedOrder:
    return RefusedOrder(
        order_id=row["order_id"],
        payload_fingerprint=row.get("payload_fingerprint"),
        reason=row["reason"],
        refused_at=datetime.fromisoformat(row["refused_at"]),
    )


class FileAttemptLog:
    """A durable JSONL outbox. Each row is fsynced before the caller broadcasts.

    Resolution rows are appended, never written over an attempt row, so the file is the
    evidence a post-mortem needs: what was sent, when, and what was later established.
    """

    def __init__(self, path: str | Path) -> None:
        self._path = Path(path)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._thread_lock = threading.Lock()

    @contextmanager
    def _exclusive(self) -> Any:
        """Serialize claim/resolution appends across threads and processes.

        The JSONL file is the durable store, so the uniqueness check and the append that
        follows it must be one critical section: two processes that both read "no claim"
        and both append would create two claims for one order. A sibling ``.lock`` file
        carries an exclusive advisory lock (``fcntl`` on POSIX, ``msvcrt`` on Windows),
        and threads are serialized in-process.
        """
        with self._thread_lock:
            lock_path = self._path.with_name(self._path.name + ".lock")
            with exclusive_lock(lock_path):
                yield

    def _append(self, row: dict[str, Any]) -> None:
        line = json.dumps(row, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._path.open("a+", encoding="utf-8") as handle:
            # A previous write may have stopped mid-line. Cut that fragment back to the
            # last whole row before appending, or this row would be concatenated onto it
            # and the file would stay unreadable for every later claim.
            handle.seek(0)
            existing = handle.read()
            if existing and not existing.endswith("\n"):
                handle.seek(existing.rfind("\n") + 1)
                handle.truncate()
            handle.seek(0, os.SEEK_END)
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def _rows(self) -> list[dict[str, Any]]:
        """Every complete row. An unterminated tail is a claim that never landed.

        A write interrupted partway — ``ENOSPC`` is the ordinary way — leaves the prefix
        of a line on disk with no newline. That prefix cannot be a whole claim, so it is
        skipped: otherwise one short write makes the outbox unreadable for every later
        claim, and the boot pass this log exists for raises instead of reconciling. A
        malformed row anywhere before the tail is real corruption and still raises.
        """
        if not self._path.exists():
            return []
        text = self._path.read_text(encoding="utf-8")
        # Only a newline-terminated segment is a finished row; a trailing fragment is a
        # partial write from a process that stopped mid-append.
        complete = text[: text.rfind("\n") + 1] if "\n" in text else ""
        rows: list[dict[str, Any]] = []
        for line in complete.splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows

    def append(self, attempt: BroadcastAttempt) -> None:
        with self._exclusive():
            for row in self._rows():
                if row["type"] == "attempt" and row["id"] == attempt.id:
                    raise _duplicate(attempt, _decode(row))
            self._append({"type": "attempt", **_encode(attempt)})

    def pending(self, *, before: datetime) -> tuple[BroadcastAttempt, ...]:
        with self._thread_lock:
            rows = self._rows()
        resolved = {row["id"] for row in rows if row["type"] == "resolution"}
        return tuple(
            _decode(row)
            for row in rows
            if row["type"] == "attempt"
            and row["id"] not in resolved
            and datetime.fromisoformat(row["created_at"]) <= before
        )

    def resolve(
        self, attempt_id: str, *, state: Literal["journaled", "failed"], reason: str | None = None
    ) -> None:
        with self._exclusive():
            rows = self._rows()
            if not any(row["type"] == "attempt" and row["id"] == attempt_id for row in rows):
                raise KeyError(attempt_id)
            if any(row["type"] == "resolution" and row["id"] == attempt_id for row in rows):
                raise ValueError(f"attempt {attempt_id} is already resolved")
            self._append(
                {
                    "type": "resolution",
                    "id": attempt_id,
                    "state": state,
                    "reason": reason,
                    "resolved_at": utcnow().isoformat(),
                }
            )

    def outcome(self, attempt_id: str) -> AttemptOutcome | None:
        """The claim with this id and its resolution, or ``None`` when none was made."""
        with self._thread_lock:
            rows = [row for row in self._rows() if row.get("id") == attempt_id]
        attempt = next((row for row in rows if row["type"] == "attempt"), None)
        if attempt is None:
            return None
        closed = next((row for row in rows if row["type"] == "resolution"), None)
        if closed is None:
            return AttemptOutcome(_decode(attempt), "pending")
        return AttemptOutcome(_decode(attempt), closed["state"], closed["reason"])

    def refuse(self, refusal: RefusedOrder) -> None:
        """Append a refusal row, fsynced like a claim. It never joins ``pending``."""
        with self._exclusive():
            self._append({"type": "refusal", **_encode_refusal(refusal)})

    def refusals(self, *, order_id: str | None = None) -> tuple[RefusedOrder, ...]:
        with self._thread_lock:
            rows = self._rows()
        return tuple(
            _decode_refusal(row)
            for row in rows
            if row["type"] == "refusal" and (order_id is None or row["order_id"] == order_id)
        )


@dataclass
class Reconciler:
    """Resolve old claims against the venue, one at a time.

    ``min_age_seconds`` must exceed the pipeline's submit timeout, or a reconcile running
    beside a live fill could ask about a transaction the venue has not settled yet.
    """

    attempts: AttemptLog
    sink: JournalSink
    venue: object
    # The server's mode decides the book a recovered fill is booked to, exactly as it does
    # for a fill the pipeline books itself. It has no default: a live reconciler built
    # without one would book a recovered live fill into the paper book.
    mode: str
    min_age_seconds: float = 60.0
    # After this age an unanswered claim is reported ``unknown`` instead of ``pending``:
    # the transaction is unproven and the wallet stays blocked until a venue resolves it.
    # ``None`` keeps the pre-#462 behaviour of reporting it pending forever.
    unknown_after_seconds: float | None = None
    clock: Any = None

    async def run(self) -> tuple[Reconciliation, ...]:
        now = (self.clock or utcnow)()
        cutoff = now - timedelta(seconds=self.min_age_seconds)
        returns: list[Reconciliation] = []
        for attempt in self.attempts.pending(before=cutoff):
            returns.append(await self._one(attempt, now=now))
        return tuple(returns)

    async def _one(
        self, attempt: BroadcastAttempt, *, now: datetime | None = None
    ) -> Reconciliation:
        now = now or (self.clock or utcnow)()
        if not isinstance(self.venue, TransactionStatusVenue):
            return self._unproven_or_pending(attempt, now)
        try:
            status = await self.venue.transaction_status(
                order_id=attempt.id, transaction_digest=attempt.transaction_digest
            )
        except Exception:  # noqa: BLE001 - an unreadable venue is not a 'not filled'
            return self._unproven_or_pending(attempt, now)
        if status.state == "unknown":
            return await self._expired_or_unproven(attempt, now)
        if status.state == "not_found":
            if attempt.last_valid_block_height is not None:
                # A transaction that can still land is not proven absent by one empty
                # answer. Only the expiry rule below may turn it into a failure.
                return await self._expired_or_unproven(attempt, now)
            self._resolve(attempt.id, "failed", _NOT_FILLED)
            return Reconciliation(attempt.id, "failed", _NOT_FILLED)

        fill = status.fill
        if fill is None:
            return Reconciliation(attempt.id, "pending", "UNBOOKABLE_RECEIPT")
        return await self._book(attempt, fill)

    async def _expired_or_unproven(
        self, attempt: BroadcastAttempt, now: datetime
    ) -> Reconciliation:
        """A claim past its blockhash expiry is definitively failed; anything else is not.

        ADR-0060 §4: only when the finalized block height has passed the claim's recorded
        ``last_valid_block_height`` *and* the status read after that height answers an
        explicit not-found can the transaction never land, so "no answer" becomes proof.
        The height alone is not proof: a transaction that landed in the last valid block
        still has a status, and resolving it as expired would release the claim for a
        retry that spends twice. A claim with no recorded height, a chain that cannot read
        its height, an RPC failure or an ambiguous answer stays pending: unknown is never
        turned into a failure.
        """
        expiry = attempt.last_valid_block_height
        height: int | None = None
        if expiry is not None and isinstance(self.venue, BlockHeightReader):
            try:
                height = await self.venue.finalized_block_height()
            except Exception:  # noqa: BLE001 - an unreadable height is not an expiry
                height = None
        if expiry is not None and height is not None and height > expiry:
            venue = cast(TransactionStatusVenue, self.venue)
            try:
                again = await venue.transaction_status(
                    order_id=attempt.id, transaction_digest=attempt.transaction_digest
                )
            except Exception:  # noqa: BLE001 - an RPC error is not a not-found answer
                return self._unproven_or_pending(attempt, now)
            if again.state == "not_found":
                self._resolve(attempt.id, "failed", reason="BROADCAST_EXPIRED")
                return Reconciliation(attempt.id, "failed", "BROADCAST_EXPIRED")
            if again.state == "filled" and again.fill is not None:
                return await self._book(attempt, again.fill)
        return self._unproven_or_pending(attempt, now)

    async def _book(self, attempt: BroadcastAttempt, fill: Fill) -> Reconciliation:
        """Journal a proven fill from the claim's persisted inputs, exactly once."""
        if (
            fill.status == "rejected"
            and fill.order_id == attempt.id
            and attempt.transaction_digest is not None
            and fill.transaction_digest == attempt.transaction_digest
        ):
            # The venue settled exactly this transaction and it failed: nothing traded.
            self._resolve(attempt.id, "failed", _NOT_FILLED)
            return Reconciliation(attempt.id, "failed", _NOT_FILLED)
        if not fill.bookable:
            return Reconciliation(attempt.id, "pending", "UNBOOKABLE_RECEIPT")
        if fill.order_id != attempt.id or f"fill:{fill.order_id}" != attempt.group_id:
            return Reconciliation(attempt.id, "pending", _STATUS_UNKNOWN)
        if fill.side != attempt.side:
            return Reconciliation(attempt.id, "pending", _STATUS_UNKNOWN)
        journal = _journal_from_attempt(attempt, fill, book=book_for_mode(self.mode))
        if isinstance(self.sink, GroupAwareSink) and self.sink.has_group(attempt.group_id):
            self._resolve(attempt.id, "journaled")
            return Reconciliation(attempt.id, "journaled", group_id=attempt.group_id)
        try:
            self.sink.append(journal)
        except Exception:  # noqa: BLE001 - the claim stays pending; a later pass retries
            return Reconciliation(attempt.id, "pending", _JOURNAL_FAILED)
        self._resolve(attempt.id, "journaled")
        return Reconciliation(attempt.id, "journaled", group_id=attempt.group_id)

    def _unproven_or_pending(self, attempt: BroadcastAttempt, now: datetime) -> Reconciliation:
        """An unanswered claim is ``unknown`` once it is past its bound, else pending.

        Unknown is not a resolution: no row is closed, so a later pass asks the venue
        again. It is a classification the operator and the wallet guard act on.
        """
        if self.unknown_after_seconds is not None:
            age = (now - attempt.created_at).total_seconds()
            if age >= self.unknown_after_seconds:
                return Reconciliation(attempt.id, "unknown", reason=_UNPROVEN)
        return Reconciliation(attempt.id, "pending", _STATUS_UNKNOWN)

    def _resolve(
        self, attempt_id: str, state: Literal["journaled", "failed"], reason: str | None = None
    ) -> None:
        """A resolution that cannot be written is not a reason to lose the outcome.

        The group check makes a second pass idempotent, so a missing resolution only
        costs another reconcile; it must not turn a booked fill into a duplicate one.
        """
        try:
            self.attempts.resolve(attempt_id, state=state, reason=reason)
        except Exception:  # noqa: BLE001 - the ledger, not the outbox, owns the result
            pass


def _journal_from_attempt(attempt: BroadcastAttempt, fill: Fill, *, book: str) -> Journal:
    # The cost basis is derived from the receipt's quantity, not the order's: a partial
    # fill removes only the cost of the tokens that actually moved.
    cost_basis = None
    if fill.side == "sell":
        cost_basis = min(
            attempt.position_cost_usd,
            quantize_money(exact_product(fill.quantity, attempt.avg_cost_usd)),
        )
    return journal_from_fill(
        fill,
        chain=attempt.chain,
        token_address=attempt.token_address,
        avg_cost_usd=attempt.avg_cost_usd,
        cost_basis_usd=cost_basis,
        book=book,
    )


__all__ = [
    "AttemptConflict",
    "AttemptLog",
    "BlockHeightReader",
    "BroadcastAttempt",
    "FileAttemptLog",
    "GroupAwareSink",
    "MemoryAttemptLog",
    "Reconciler",
    "Reconciliation",
    "RefusalLog",
    "RefusedOrder",
    "TransactionStatusVenue",
    "VenueTxStatus",
]
