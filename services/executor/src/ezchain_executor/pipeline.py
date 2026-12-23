# SPDX-License-Identifier: AGPL-3.0-or-later
"""The reference execution pipeline: Intent -> RiskDecision -> Quote -> Order -> Fill -> Journal.

This is the reference path for paper, testnet and live. The venue, the kill switch and
the journal sink are collaborators, so the only difference between modes is which venue
and which custodian are injected. The API's paper order service runs its orders through
this pipeline too, inside its own account lock. Rules this file keeps:

* Fail closed on money. A missing snapshot or stale quote refuses both sides at the
  re-risk stage; a missing or malformed quote, or an unknown risk verdict, produces no
  order. Entry-only gates never block a reduce-only exit.
* The kill switch is read before any venue contact, again after the quote, once more
  immediately before the signature, and finally before the submit, so an arm lands
  within the same intent rather than on the next one. The read before the signature is
  what makes the switch bind at sign time: building the transaction awaits, so an arm
  can land between the quote and the key, and a signature produced from that state would
  be an order the operator had already stopped. Every read gates new entries only: a sell
  is bounded by the held position and cannot open a short, so an armed switch refuses the
  buy and still settles a reduce-only exit. An unreadable switch refuses a new entry.
* The order is priced by the quote only when the quote's size is the risk-approved size;
  the journal is built from the venue's receipt, never from either.
* Idempotency is bound to the payload: the same key with a different order is a typed
  conflict, not a replay. Only order-producing results are cached, in a bounded map, so
  a retry after a pre-submit denial runs again.
* A reduce-only exit is sized to the held position, re-bounded against it before submit,
  and cannot be capped below it.
* With a signing boundary configured, the venue builds from an immutable approved intent
  and the executor decodes the bytes and checks them against it before the key is touched;
  a changed field refuses with a typed code. That check runs in the pipeline, not in the
  signer, so a signer that verifies nothing cannot disarm it; the boundary re-checks the
  signature it got back against the approved payload and approval it decoded. The signed
  payload's digest then travels through submit and a receipt that does not echo it is never
  journaled. Live refuses an unsigned submit before the venue; paper may run unsigned.
* Live needs custody, not only a boundary: the signer must carry a signable key handle
  owned by the user whose order it signs. A bare in-memory signer refuses with
  ``VAULT_BOUNDARY_REQUIRED`` in live, where the key would be nobody's. The principal is
  carried on the intent and copied into the approval, so the handle's owner is compared
  with the order's own attribution at this level before any signer runs: one executor
  instance cannot sign user B's order with user A's key (``CUSTODY_OWNER_MISMATCH``).
* An unattended (automation) intent needs the consent record for that same user and rule.
  A run with no matching ``AutomationSetting`` refuses with ``AUTOMATION_CONSENT_REQUIRED``
  before an order exists, so no automation path can skip the opt-in by not configuring it.
* Nothing here writes the ledger; the sink does, and only after a confirmed fill.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Any, Literal, Protocol, runtime_checkable

from ezchain_core import (
    AUTOMATION_CONSENT_REQUIRED,
    BROADCAST_UNKNOWN,
    BROADCAST_UNRESOLVED,
    CHOICE_REASON_CODES,
    CUSTODY_OWNER_MISMATCH,
    LIVE_SPEND_NOT_CONFIGURED,
    LIVE_VENUE_UNRECONCILABLE,
    SIGNING_BOUNDARY_REQUIRED,
    TRANSACTION_BUILD_FAILED,
    TRANSACTION_DIGEST_MISMATCH,
    TRANSACTION_NOT_APPROVABLE,
    TRANSACTION_SIGN_FAILED,
    VAULT_BOUNDARY_REQUIRED,
    ApprovedIntent,
    AutomationSetting,
    ChoicePolicy,
    ExecutionResult,
    ExecutionStatus,
    Fill,
    Intent,
    Journal,
    KeyHandle,
    LiveDayUsage,
    LiveSpendLimits,
    Mode,
    Order,
    PositionState,
    Quote,
    RiskDecision,
    RiskLimits,
    RiskReason,
    SignedTransaction,
    TokenSnapshot,
    TransactionDecodeError,
    VaultBackedSigner,
    VaultRefused,
    Venue,
    book_for_mode,
    classify_reasons,
    decode_transaction,
    exact_product,
    journal_from_fill,
    risk_decision_from_intent,
    utcnow,
    verify_prepared_transaction,
    verify_signed_transaction,
)
from ezchain_core.reason_codes import SIMULATION_FAILED

from .agent_scope import OrderScope, OrderScopeRefused
from .journal import JournalSink
from .kill_switch import KillSwitch, KillSwitchActive, KillSwitchUnavailable
from .native import quantize_money
from .outbox import (
    AttemptAgeBound,
    AttemptConflict,
    AttemptLog,
    BroadcastAttempt,
    MemoryAttemptLog,
    Reconciler,
    Reconciliation,
    RefusedOrder,
)
from .signing import SigningBoundary, SigningRefused
from .venue import VenueError

logger = logging.getLogger(__name__)

# A quote may differ from the approved size only by rounding. Anything larger than this
# is a different order, not the one risk approved.
_QUOTE_SIZE_TOLERANCE = Decimal("0.01")

# A refusal with one of these codes means the broadcast is definitively settled: the
# venue rejected it, or the receipt cannot be booked. Leaving such a claim pending would
# make a later reconcile book money the pipeline deliberately refused.
_DEFINITIVE_POST_BROADCAST = frozenset(
    {
        "VENUE_REJECTED",
        "UNBOOKABLE_RECEIPT",
        "RECEIPT_EXCEEDS_ORDER",
        "BROADCAST_EXPIRED",
        TRANSACTION_DIGEST_MISMATCH,
    }
)

# What a live venue adapter may say about a broadcast. Adapters cannot import this package,
# so their refusals carry a code instead of this package's exception type; any other code
# is an unnamed venue failure and leaves the claim open.
_LIVE_VENUE_CODES = frozenset(
    {"BROADCAST_EXPIRED", "RECEIPT_EXCEEDS_ORDER", "BROADCAST_UNRESOLVED"}
)


class IntentRejected(Exception):
    """Raised by :meth:`ExecutionPipeline.place` for a non-filled result."""

    def __init__(self, result: ExecutionResult) -> None:
        super().__init__(result.reason or result.status)
        self.result = result


@runtime_checkable
class PreSignSimulation(Protocol):
    """Read-only execution check on the built bytes, bound to the approval they encode.

    ``ChainSimulator`` satisfies it: the bytes are decoded with the chain's own decoder
    and compared with the approval before the RPC is trusted, and a non-executing
    transaction raises a typed refusal.
    """

    async def simulate(self, approved: ApprovedIntent, raw: bytes) -> object: ...


@runtime_checkable
class RiskGate(Protocol):
    """The risk decision for one intent, before and after its quote."""

    def __call__(
        self,
        *,
        intent: Intent,
        snapshot: TokenSnapshot | None = None,
        quote: Quote | None = None,
        position: PositionState | None = None,
        limits: RiskLimits | None = None,
        equity_usd: Decimal | None = None,
        open_positions: int = 0,
        daily_realized_pnl_usd: Decimal = Decimal(0),
    ) -> RiskDecision: ...


class UnreconcilableVenueError(ValueError):
    """A live pipeline was built on a venue whose claims can never be resolved.

    Without ``transaction_status`` a timed-out broadcast is unprovable forever, so the
    wallet quarantine would have no exit and one lost submit would block the wallet for
    good. Refusing at construction fails closed before any order can reach the venue,
    rather than discovering the dead end after real money has moved.
    """

    code = LIVE_VENUE_UNRECONCILABLE


class SimulationRequiredError(ValueError):
    """A live pipeline was built without the pre-sign simulation stage.

    Simulation is the integrity check that keeps a transaction which would revert away
    from the key. Trusting composition to supply it left a live pipeline able to sign and
    broadcast un-simulated bytes, so live refuses to exist without it, exactly as it
    refuses a venue that cannot prove a broadcast.
    """

    code = SIMULATION_FAILED


class DedupeStore:
    """Bounded idempotency map: key -> (payload fingerprint, cached result).

    Only order-producing results are stored (see ``_should_cache``), and the oldest
    entry is evicted when the bound is reached, so process memory cannot grow without
    limit. ``max_entries`` must be positive.
    """

    def __init__(self, max_entries: int = 4096) -> None:
        if max_entries < 1:
            raise ValueError("the idempotency store needs at least one entry")
        self._max_entries = max_entries
        self._entries: OrderedDict[str, tuple[str, ExecutionResult]] = OrderedDict()

    def get(self, key: str) -> tuple[str, ExecutionResult] | None:
        entry = self._entries.get(key)
        if entry is not None:
            self._entries.move_to_end(key)
        return entry

    def __setitem__(self, key: str, value: tuple[str, ExecutionResult]) -> None:
        self._entries[key] = value
        self._entries.move_to_end(key)
        while len(self._entries) > self._max_entries:
            self._entries.popitem(last=False)

    def __contains__(self, key: object) -> bool:
        return key in self._entries

    def __len__(self) -> int:
        return len(self._entries)


@dataclass
class ExecutionPipeline:
    """Run one intent through every stage against one venue.

    ``snapshot_source`` and ``position_source`` are per-intent readers (market data and
    the ledger-derived position), not caches: a reduce-only exit is bounded to what the
    ledger says is held at the moment the intent runs.
    """

    venue: Venue
    sink: JournalSink
    kill_switch: KillSwitch = field(default_factory=KillSwitch)
    limits: RiskLimits | None = None
    snapshot_source: Any = None
    position_source: Any = None
    timeout_seconds: float = 10.0
    # A signer that waits on a person (the device path) must not freeze the event loop for
    # longer than this, and no signer may hold a request without a bound. The default
    # matches the device relay's own 30 s; a local vault answers in microseconds.
    sign_timeout_seconds: float = 30.0
    idempotency_store: DedupeStore = field(default_factory=DedupeStore)
    # The broadcast outbox. Production injects a durable store; the default only keeps a
    # trace for the life of the process, so a real deployment must configure one.
    attempts: AttemptLog = field(default_factory=MemoryAttemptLog)
    # When set, every order is built from an immutable approved intent, decoded and
    # checked against it, then signed before the venue sees it. Paper may leave it unset;
    # a live pipeline without one refuses every submit instead of broadcasting unsigned.
    signing: SigningBoundary | None = None
    # The pre-sign simulation stage. When set, the built bytes are executed read-only
    # against the approval before the signer is touched; a transaction that would revert
    # is refused with its code and recorded, so it can never reach the key.
    simulation: PreSignSimulation | None = None
    mode: Mode = "paper"
    # The risk decision. Paper supplies its own gate because a person's own limits are
    # warnings there and it checks paper cash; every other mode runs the shared policy.
    risk: RiskGate = risk_decision_from_intent
    # The choice findings a person was shown and accepted for one intent. The shared policy
    # refuses on every finding; this lets a person pass the ones they saw, as
    # docs/risk/checks.md says. An integrity finding, one they were not shown, and an order
    # with no person in the loop still refuse. Unset, nothing passes.
    accepted_warnings: Callable[[Intent], frozenset[str]] | None = None
    # Resolves one user's automation setting. An intent that runs with no person in the
    # loop (``Intent.automation``) is refused unless this returns the setting for that
    # same actor and it carries the opt-in disclosure; ``None`` refuses every unattended
    # run rather than assuming consent nobody recorded.
    automation_settings: Callable[[str], AutomationSetting | None] | None = None
    # The session-key scope check for unattended orders. A person's own order needs no
    # session key; an agent or strategy order refuses outside the scope the user set.
    session_scope: OrderScope | None = None
    # The live budget and enable list. ``None`` refuses every live intent rather than
    # assuming a budget nobody configured; paper and testnet never read it.
    live_limits: LiveSpendLimits | None = None
    # What this wallet has already spent and lost today. ``None`` is unknown, never zero,
    # so a live intent refuses rather than spending past a cap the process cannot see.
    live_usage: Callable[[Intent], LiveDayUsage | None] | None = None
    # One live order at a time per wallet. The daily cap is read, compared and submitted
    # under this lock, so two concurrent buys cannot both pass the same pre-submit
    # snapshot and together overspend it. It serialises this process only; one process
    # owns the live outbox.
    _live_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # One order in flight per settlement wallet. A second intent waits for the first to
    # resolve instead of sharing a wallet with it, and an unresolved claim blocks every
    # new order on that wallet until a venue says what happened to it. The age bound owns
    # the stuck threshold the quarantine reads, so the number has one home.
    age_bound: AttemptAgeBound = field(default_factory=AttemptAgeBound)
    _wallet_locks: dict[str, asyncio.Lock] = field(default_factory=dict)
    _in_flight: dict[str, tuple[str, asyncio.Future[ExecutionResult]]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.mode != "paper" and self.risk is not risk_decision_from_intent:
            raise ValueError("only a paper pipeline may supply its own risk gate")
        # A live claim that times out can only close when the venue answers what happened.
        # Without the probe the quarantine would never release, so a live pipeline on such
        # a venue refuses to exist rather than brick its wallet on the first timeout.
        if self.mode == "live" and not callable(getattr(self.venue, "transaction_status", None)):
            raise UnreconcilableVenueError(
                "a live pipeline needs a venue that can answer transaction_status"
            )
        # No live order without a successful simulation: the stage is the integrity check
        # between the approved bytes and the key, so a live pipeline that cannot run it
        # refuses to exist rather than trusting its composition to supply one.
        if self.mode == "live" and self.simulation is None:
            raise SimulationRequiredError("a live pipeline needs the pre-sign simulation stage")

    @staticmethod
    def fingerprint(intent: Intent) -> str:
        """What a key is bound to: the exact trade it first named."""
        return _intent_fingerprint(intent)

    @property
    def busy(self) -> bool:
        """Whether an order is running here now; its claim is this process's to settle."""
        return bool(self._in_flight)

    async def reconcile(
        self, *, min_age_seconds: float | None = None
    ) -> tuple[Reconciliation, ...]:
        """The boot pass: resolve claims a previous process left before new work starts.

        The composition root must call this once after construction. The default
        grace is a little past this pipeline's own submit deadline, so a claim written by a process
        that is still alive is never mistaken for a lost one. A test that has just written
        a claim passes ``0`` to stand in for the restart interval.
        """
        grace = self.timeout_seconds + 1.0 if min_age_seconds is None else min_age_seconds
        return await Reconciler(
            attempts=self.attempts,
            sink=self.sink,
            venue=self.venue,
            mode=self.mode,
            min_age_seconds=grace,
        ).run()

    async def run(
        self,
        intent: Intent,
        *,
        snapshot: TokenSnapshot | None = None,
        position: PositionState | None = None,
        equity_usd: Decimal | None = None,
        open_positions: int = 0,
        daily_realized_pnl_usd: Decimal = Decimal(0),
        timeout_seconds: float | None = None,
    ) -> ExecutionResult:
        """Drive one intent through every stage. Never raises for a refused order."""
        fingerprint = _intent_fingerprint(intent)
        existing = self.idempotency_store.get(intent.key)
        if existing is not None:
            stored_fingerprint, cached = existing
            if stored_fingerprint != fingerprint:
                return _conflict(intent)
            return replace(cached, duplicate=True)
        inflight = self._in_flight.get(intent.key)
        if inflight is not None:
            inflight_fingerprint, inflight_claim = inflight
            if inflight_fingerprint != fingerprint:
                return _conflict(intent)
            return replace(await asyncio.shield(inflight_claim), duplicate=True)

        loop = asyncio.get_running_loop()
        claim: asyncio.Future[ExecutionResult] = loop.create_future()
        # A waiter may never arrive; consuming the exception prevents asyncio from logging
        # an unretrieved exception when this run itself raises.
        claim.add_done_callback(_consume_exception)
        self._in_flight[intent.key] = (fingerprint, claim)
        try:
            result = await self._run_locked(
                intent,
                snapshot=snapshot,
                position=position,
                equity_usd=equity_usd,
                open_positions=open_positions,
                daily_realized_pnl_usd=daily_realized_pnl_usd,
                timeout_seconds=timeout_seconds,
            )
        except BaseException as exc:
            if not claim.done():
                claim.set_exception(exc)
            raise
        else:
            # A refusal that never reached the venue is retryable; caching it would make
            # a fixed snapshot or a fresh quote return the stale denial forever.
            if _should_cache(result):
                self.idempotency_store[intent.key] = (fingerprint, result)
            if not claim.done():
                claim.set_result(result)
            return result
        finally:
            self._in_flight.pop(intent.key, None)

    async def place(self, intent: Intent, **kwargs: Any) -> ExecutionResult:
        """Run an intent and raise :class:`IntentRejected` unless it filled."""
        result = await self.run(intent, **kwargs)
        if result.status not in ("filled", "partially_filled"):
            raise IntentRejected(result)
        return result

    async def _run_locked(
        self,
        intent: Intent,
        *,
        snapshot: TokenSnapshot | None,
        position: PositionState | None,
        equity_usd: Decimal | None,
        open_positions: int,
        daily_realized_pnl_usd: Decimal,
        timeout_seconds: float | None,
    ) -> ExecutionResult:
        """Serialise one intent per settlement wallet, then run it.

        Two intents that share a wallet would otherwise sign and broadcast concurrently,
        which is how a nonce is reused or two orders race the same balance. A pipeline
        carries one signing boundary, so it serves exactly one settlement wallet; the lock
        keys on that boundary's ``recipient``, the owner wallet the order settles to. The
        lock is an in-process ``asyncio.Lock`` and does not span processes. A paper
        pipeline with no wallet has nothing to serialise.
        """
        wallet = self._wallet()
        if wallet is None:
            return await self._run_within_live_lock(
                intent,
                snapshot=snapshot,
                position=position,
                equity_usd=equity_usd,
                open_positions=open_positions,
                daily_realized_pnl_usd=daily_realized_pnl_usd,
                timeout_seconds=timeout_seconds,
            )
        lock = self._wallet_locks.setdefault(wallet, asyncio.Lock())
        async with lock:
            return await self._run_within_live_lock(
                intent,
                snapshot=snapshot,
                position=position,
                equity_usd=equity_usd,
                open_positions=open_positions,
                daily_realized_pnl_usd=daily_realized_pnl_usd,
                timeout_seconds=timeout_seconds,
            )

    async def _run_within_live_lock(
        self,
        intent: Intent,
        *,
        snapshot: TokenSnapshot | None,
        position: PositionState | None,
        equity_usd: Decimal | None,
        open_positions: int,
        daily_realized_pnl_usd: Decimal,
        timeout_seconds: float | None,
    ) -> ExecutionResult:
        """Run the live path under the live lock, then the shared stage sequence.

        The daily cap is read, compared and submitted inside this section, so two live
        intents cannot both pass the same pre-submit reading. The lock is in-process; one
        process owns the live outbox.
        """
        if self.mode != "live":
            return await self._run(
                intent,
                snapshot=snapshot,
                position=position,
                equity_usd=equity_usd,
                open_positions=open_positions,
                daily_realized_pnl_usd=daily_realized_pnl_usd,
                timeout_seconds=timeout_seconds,
            )
        async with self._live_lock:
            return await self._run(
                intent,
                snapshot=snapshot,
                position=position,
                equity_usd=equity_usd,
                open_positions=open_positions,
                daily_realized_pnl_usd=daily_realized_pnl_usd,
                timeout_seconds=timeout_seconds,
            )

    async def _run(
        self,
        intent: Intent,
        *,
        snapshot: TokenSnapshot | None,
        position: PositionState | None,
        equity_usd: Decimal | None,
        open_positions: int,
        daily_realized_pnl_usd: Decimal,
        timeout_seconds: float | None,
    ) -> ExecutionResult:
        blocked = self._unresolved_wallet_claim(intent)
        if blocked is not None:
            return blocked
        if snapshot is None and self.snapshot_source is not None:
            snapshot = await self.snapshot_source(intent)
        if position is None and self.position_source is not None:
            position = await self.position_source(intent)
        if position is None:
            position = _empty_position(intent)

        # 0. Consent, before anything is sized or priced. An unattended intent is an order
        # nobody will approve individually, so it needs the opt-in record for that same
        # user and rule; with no setting configured it is refused rather than assumed.
        consent = self._automation_denial(intent)
        if consent is not None:
            return consent

        # 0.5 Live spend and enable gates. A live intent has a second budget that paper
        # never sees; with no configured policy, no enabled chain or no readable daily
        # usage it is refused before anything is sized, quoted or signed.
        live_usage: LiveDayUsage | None = None
        if self.mode == "live":
            live_usage = self._read_live_usage(intent)
            denied = self._live_preflight(intent, live_usage)
            if denied is not None:
                return denied

        # 1. Size the request. A sell is bounded to the held position; a reduce-only exit
        # is never capped below it, so an entry limit cannot leave the intended exit
        # unsubmitted. Sizing first means risk sees the quantity the order will trade.
        sized = _size_request(intent, position, snapshot)
        if isinstance(sized, ExecutionResult):
            return sized
        intent = sized

        # 2. RiskDecision, before any venue call. Entry gates read the market snapshot; a
        # buy with no snapshot is denied here, never optimistically allowed.
        decision = self.risk(
            intent=intent,
            snapshot=snapshot,
            position=position,
            limits=self.limits,
            equity_usd=equity_usd,
            open_positions=open_positions,
            daily_realized_pnl_usd=daily_realized_pnl_usd,
        )
        decision = self._pass_accepted(intent, decision)
        if not decision.allowed:
            return _denied(intent, decision)

        # 3. A buy's kill switch is read after risk and before the venue, so an armed
        # switch cannot look like a venue rejection and the venue is never contacted for
        # new risk. An exit is not gated here: it only reduces the held position.
        blocked = self._kill_switch_denial(intent, decision)
        if blocked is not None:
            return blocked

        # 4. Quote. A sell is quoted for the exact quantity it closes.
        quoted = await self._quote(intent, decision, timeout_seconds)
        if isinstance(quoted, ExecutionResult):
            return quoted
        quote = quoted

        # 4.5 Re-read the switch for a buy after the venue round-trip: arming while the
        # quote was in flight must refuse the submit, not only the next intent.
        blocked = self._kill_switch_denial(intent, decision, quote=quote)
        if blocked is not None:
            return blocked

        # 5. Risk is re-evaluated against the quote it will trade: freshness and impact
        # are only knowable now. A denial leaves no order.
        quote_decision = self.risk(
            intent=intent,
            snapshot=snapshot,
            quote=quote,
            position=position,
            limits=self.limits,
            equity_usd=equity_usd,
            open_positions=open_positions,
            daily_realized_pnl_usd=daily_realized_pnl_usd,
        )
        quote_decision = self._pass_accepted(intent, quote_decision)
        if not quote_decision.allowed:
            return _denied(intent, quote_decision, quote=quote)

        # 6. Order, priced by the quote only when the quote is the approved size.
        order = _order_from_quote(intent, quote, quote_decision)
        if isinstance(order, ExecutionResult):
            return order

        # 6.1 The live spend caps, against the order that would actually be placed. The
        # figure is a price, not a request; an unreadable usage already refused above.
        if self.mode == "live":
            assert live_usage is not None  # preflight refuses an unreadable usage
            code = self.live_limits.check_order(  # type: ignore[union-attr]
                side=order.side,
                amount_usd=order.amount_usd,
                usage=live_usage,
                reduce_only=order.reduce_only,
            )
            if code is not None:
                return _refused_before_submit(intent, order, reason=code)

        # 6.5 A sell is re-bounded against the held position right before submit: the
        # ledger may have changed during the quote round-trip.
        if order.side == "sell":
            held = await self._held_position(intent, position)
            if held is None or order.quantity > held.quantity:
                return _refused_before_submit(intent, order, reason="POSITION_CHANGED")

        # 6.6 Scope. An unattended order has no wallet prompt: check it against the user's
        # session key now that the quote fixes the notional, before a venue sees it.
        if self.session_scope is not None:
            try:
                self.session_scope.check(intent, order, notional_usd=order.amount_usd, now=utcnow())
            except (VaultRefused, OrderScopeRefused) as exc:
                return _refused_before_submit(intent, order, reason=exc.code)

        # 6.7 Sign. The adapter sees only the approved intent, the decode is checked
        # against it here in the pipeline, and a signer that verifies nothing cannot
        # disarm that. Live has no unsigned path: without a boundary the submit refuses.
        signed: SignedTransaction | None = None
        if self.signing is None:
            if self.mode != "paper":
                return _refused_before_submit(intent, order, reason=SIGNING_BOUNDARY_REQUIRED)
        elif self.mode != "paper" and not _custody_backed(self.signing):
            # A non-paper pipeline needs a signing boundary that signs with the user's own
            # handle through the vault seam. An in-memory signer with no handle would spend
            # real money from a key nobody custodies, and a ``handle`` that is not a
            # ``KeyHandle`` has no owner to compare, so it is refused rather than
            # dereferenced.
            return _refused_before_submit(intent, order, reason=VAULT_BOUNDARY_REQUIRED)
        else:
            # With a custody-backed signer the handle's owner and the order's principal are
            # compared here, before any signer runs: the signer receives the approval, not
            # the caller's claim, so this is the check that stops one executor instance
            # from signing user B's order with user A's key.
            handle = _custody_handle(self.signing)
            if handle is not None and handle.owner != order.actor:
                return _refused_before_submit(intent, order, reason=CUSTODY_OWNER_MISMATCH)
            signed_result = await self._sign(order, intent)
            if isinstance(signed_result, ExecutionResult):
                return signed_result
            signed = signed_result

        # 6.8 The last gate for a buy is the submit boundary: an arm that landed during
        # the signing await above must refuse without the signed transaction reaching the
        # venue. Nothing awaits between this read and the submit call, so no stage can
        # outlive it. An exit is not recalled here: it only reduces the position and must
        # still settle.
        blocked = self._kill_switch_denial(intent, quote_decision, quote=quote)
        if blocked is not None:
            return blocked

        # 6.9. Claim the broadcast durably before the venue sees the order. A non-paper
        # pipeline on the in-memory log has no claim a restarted process can read, so a
        # fill could be sent and never journaled: refuse before the venue instead.
        if self.mode != "paper" and isinstance(self.attempts, MemoryAttemptLog):
            return _refused_before_submit(intent, order, reason="RECONCILIATION_FAILED")

        # 7.1 Claim the broadcast durably before the venue sees the order. A process that
        # dies after submit but before the journal must leave a trace another pass can
        # reconcile. An outbox that refuses the claim refuses the broadcast too: money
        # must never move without a record of what was sent.
        attempt = BroadcastAttempt(
            id=order.id,
            group_id=f"fill:{order.id}",
            chain=intent.chain,
            token_address=intent.token_address,
            side=order.side,
            avg_cost_usd=position.avg_cost_usd,
            position_cost_usd=position.cost_usd,
            transaction_digest=signed.receipt_digest if signed is not None else None,
            created_at=utcnow(),
            wallet=self._wallet(),
            last_valid_block_height=(
                signed.last_valid_block_height if signed is not None else None
            ),
            payload_fingerprint=_intent_fingerprint(intent),
        )
        try:
            self.attempts.append(attempt)
        except AttemptConflict:
            # The durable claim binds this key to an earlier payload. A restart has no
            # dedupe map, so this is the only record that refuses a second order.
            return _conflict(intent)
        except Exception:  # noqa: BLE001 - untraceable money is not safe money
            return _refused_before_submit(intent, order, reason="RECONCILIATION_FAILED")

        # 7.1 Fill from the venue receipt. A signature this process produced must come
        # back with the same payload digest, or the receipt is not for our transaction.
        submitted = await self._submit(order, signed, timeout_seconds)
        if isinstance(submitted, ExecutionResult):
            if submitted.reason in _DEFINITIVE_POST_BROADCAST and not (
                # Signed bytes that moved more than the approval did move: the claim stays
                # open for an operator instead of releasing the wallet (ADR-0060 §5).
                signed is not None and submitted.reason == "RECEIPT_EXCEEDS_ORDER"
            ):
                self._resolve_attempt(attempt.id, "failed", submitted.reason)
            return submitted
        fill = submitted
        if signed is not None and fill.transaction_digest != signed.receipt_digest:
            self._resolve_attempt(attempt.id, "failed", TRANSACTION_DIGEST_MISMATCH)
            return _order_failed(order, "rejected", TRANSACTION_DIGEST_MISMATCH, fill=fill)
        if signed is not None and self.signing is not None:
            # The fill records which public key signed it. The fingerprint comes from the
            # handle the signer carried, not from the receipt: a venue cannot claim a key
            # that never signed here.
            custody = _custody_handle(self.signing)
            if custody is not None:
                fill = replace(fill, signer_fingerprint=custody.fingerprint)

        # 8. Journal from the receipt, then append. The ledger is the only accountant.
        # Building the journal is inside the same guard as appending it: the money already
        # moved at the venue, so any failure to book it — a refusal, a sink error — must
        # surface as the documented journal error, never as a traceback that loses the
        # fill. ``journal_from_fill`` quantizes the receipt at the boundary, so a
        # repeating-decimal partial fill journals instead of raising.
        try:
            journal = _journal_from(intent, fill, position, book=book_for_mode(self.mode))
            # The write can wait on the database, so it runs off the event loop.
            await asyncio.to_thread(self.sink.append, journal)
        except Exception as exc:  # noqa: BLE001 - the fill happened; the journal did not
            # The claim stays open on purpose: reconciliation is what books the fill
            # from the venue's receipt when this process never completes the append.
            return ExecutionResult(
                intent=intent,
                status="journal_error",
                risk_decision=quote_decision,
                quote=quote,
                order=order,
                fill=fill,
                reason=f"JOURNAL_FAILED: {exc}",
            )
        self._resolve_attempt(attempt.id, "journaled")

        return ExecutionResult(
            intent=intent,
            status="partially_filled" if fill.is_partial else "filled",
            risk_decision=quote_decision,
            quote=quote,
            order=order,
            fill=fill,
            journal=journal,
        )

    async def _quote(
        self, intent: Intent, decision: RiskDecision, timeout_seconds: float | None
    ) -> Quote | ExecutionResult:
        timeout = self.timeout_seconds if timeout_seconds is None else timeout_seconds
        try:
            quote = await asyncio.wait_for(self.venue.quote(intent), timeout=timeout)
        except TimeoutError:
            return _denied(intent, decision, status="timeout", reason="QUOTE_TIMEOUT")
        except VenueError as exc:
            return _denied(intent, decision, status="rejected", reason=exc.code)
        except Exception:  # noqa: BLE001 - an adapter failure is a refusal, not a crash
            return _denied(intent, decision, status="rejected", reason="NO_QUOTE")
        if not _quote_is_executable(quote):
            return _denied(intent, decision, status="rejected", reason="NO_QUOTE")
        return quote

    async def _sign(self, order: Order, intent: Intent) -> SignedTransaction | ExecutionResult:
        """Build, decode, bind and sign one order; refuse before the key on any doubt.

        The binding is checked here, not delegated to the signer: whichever
        :class:`~ezchain_core.signing.TransactionSigner` the boundary carries, the decoded
        payload must reproduce the approved intent before it is handed over, and the
        signature that comes back must cover those exact bytes and that same approval.
        """
        boundary = self.signing
        assert boundary is not None  # narrowed by the caller
        try:
            approved = ApprovedIntent.from_order(
                order,
                cluster=boundary.cluster,
                recipient=boundary.recipient,
                program_id=boundary.program_id,
            )
        except ValueError:
            return _refused_before_submit(
                _intent_from_order(order), order, reason=TRANSACTION_NOT_APPROVABLE
            )
        try:
            raw = await boundary.adapter.prepare(approved)
        except Exception as exc:  # noqa: BLE001 - a builder failure is a refusal, not a crash
            # The type only: a provider's message can carry its URL, and that a key.
            logger.warning("could not build %s: %s", order.id, type(exc).__name__)
            return _refused_before_submit(
                _intent_from_order(order), order, reason=TRANSACTION_BUILD_FAILED
            )
        try:
            if boundary.decoder is None:
                prepared = decode_transaction(raw)
            else:
                prepared = boundary.decoder.decode(raw, approved)
        except TransactionDecodeError as exc:
            return _refused_before_submit(_intent_from_order(order), order, reason=exc.code)
        code = verify_prepared_transaction(prepared, approved)
        if code is not None:
            return _refused_before_submit(_intent_from_order(order), order, reason=code)
        # The simulation stage: the built bytes are executed read-only against the
        # approval before the key exists. A transaction that would revert refuses here,
        # and the refusal is recorded durably rather than living only in this result.
        if self.simulation is not None:
            try:
                await self.simulation.simulate(approved, prepared.raw)
            except Exception as exc:  # noqa: BLE001 - an unknown simulation is not success
                reason = getattr(exc, "code", None) or SIMULATION_FAILED
                self._record_refusal(order, approved=approved, reason=reason)
                return _refused_before_submit(intent, order, reason=reason)
        # The sign-time gate. Building the transaction awaits, so an arm can land between
        # the quote and here; reading the switch after the signature would already have
        # spent the key. The read sits immediately before the signer call, in the
        # pipeline, so a signer that consults nothing cannot outlive it. It is entry-only,
        # like every other read: a sell only reduces the held position.
        blocked = self._kill_switch_denial(
            _intent_from_order(order), order.risk_decision, quote=order.quote
        )
        if blocked is not None:
            return blocked
        try:
            # The signer contract is synchronous. A device waits on a human, so running it
            # inline would hold the whole event loop for the approval; run it off the loop
            # and bound it so no signer can hold a request indefinitely.
            signed = await asyncio.wait_for(
                asyncio.to_thread(boundary.signer.sign, prepared, approved),
                timeout=self.sign_timeout_seconds,
            )
        except SigningRefused as exc:
            return _refused_before_submit(_intent_from_order(order), order, reason=exc.code)
        except TimeoutError:
            return _refused_before_submit(
                _intent_from_order(order), order, reason=TRANSACTION_SIGN_FAILED
            )
        except Exception:  # noqa: BLE001 - an unverified signature is no signature
            return _refused_before_submit(
                _intent_from_order(order), order, reason=TRANSACTION_SIGN_FAILED
            )
        code = verify_signed_transaction(signed, prepared, approved)
        if code is not None:
            return _refused_before_submit(_intent_from_order(order), order, reason=code)
        if boundary.decoder is None:
            return signed
        # The chain's identifier comes from this process's decoder over the signature it
        # verified, so the claim can be looked up after a restart and a venue cannot name
        # another transaction.
        try:
            return replace(
                signed,
                transaction_id=boundary.decoder.transaction_id(signed.signature),
                last_valid_block_height=prepared.last_valid_block_height,
            )
        except ValueError:
            return _refused_before_submit(
                _intent_from_order(order), order, reason=TRANSACTION_SIGN_FAILED
            )

    async def _submit(
        self,
        order: Order,
        signed: SignedTransaction | None,
        timeout_seconds: float | None,
    ) -> Fill | ExecutionResult:
        timeout = self.timeout_seconds if timeout_seconds is None else timeout_seconds
        try:
            fill = await asyncio.wait_for(self.venue.submit(order, signed), timeout=timeout)
        except TimeoutError:
            return _order_failed(order, "timeout", "TIMEOUT")
        except VenueError as exc:
            return _order_failed(order, "rejected", exc.code)
        except Exception as exc:  # noqa: BLE001 - an adapter failure is a refusal, not a crash
            code = getattr(exc, "code", None)
            return _order_failed(
                order, "rejected", code if code in _LIVE_VENUE_CODES else "VENUE_ERROR"
            )
        if (
            signed is not None
            and fill.status == "rejected"
            and fill.transaction_digest == signed.receipt_digest
        ):
            # The chain settled exactly this transaction and it failed: nothing traded.
            return _order_failed(order, "rejected", "VENUE_REJECTED", fill=fill)
        if not fill.bookable:
            return _order_failed(order, "rejected", "UNBOOKABLE_RECEIPT", fill=fill)
        if _exceeds_order(order, fill, signed=signed is not None):
            return _order_failed(order, "rejected", "RECEIPT_EXCEEDS_ORDER", fill=fill)
        return fill

    def _read_live_usage(self, intent: Intent) -> LiveDayUsage | None:
        """The wallet's spend and realized loss for today, or ``None`` when unknown."""
        if self.live_usage is None:
            return None
        try:
            return self.live_usage(intent)
        except Exception:  # noqa: BLE001 - unreadable usage is unknown, never zero
            return None

    def _live_preflight(self, intent: Intent, usage: LiveDayUsage | None) -> ExecutionResult | None:
        """The live gates that need no quote: policy, chain, strategy record and usage."""
        if self.live_limits is None:
            return _denied(
                intent,
                RiskDecision(False, ()),
                reason=LIVE_SPEND_NOT_CONFIGURED,
            )
        code = self.live_limits.preflight(
            chain=intent.chain,
            strategy_id=intent.strategy_id,
            strategy_version=intent.strategy_version,
            usage=usage,
        )
        if code is None:
            return None
        return _denied(intent, RiskDecision(False, ()), reason=code)

    def _wallet(self) -> str | None:
        """The settlement wallet these orders belong to, when the pipeline has one.

        A pipeline carries one signing boundary, so this is the owner wallet by
        construction. The per-wallet guard below is intra-process; one process owns the
        outbox (see ``docs/LIVE-EXECUTION.md`` §6).
        """
        if self.signing is None:
            return None
        return self.signing.recipient or None

    def _unresolved_wallet_claim(self, intent: Intent) -> ExecutionResult | None:
        """Refuse a new order while an older one on this wallet is unproven.

        A claim that reached the venue and was never resolved may have filled. Sending
        another order from the same wallet would risk spending twice, so the wallet is
        quarantined by its own evidence: the claim stays open until a venue proves it
        filled or never existed. An unknown outbox refuses, because money that cannot be
        checked is not money that may be spent again.

        A reduce-only exit is exempt. It returns assets rather than reusing the wallet's
        cash, so it cannot double-spend the unproven buy, and ``SAFETY.md`` §4 says a stop
        is never blocked by an entry gate. Refusing it would cost the holder the one
        action that matters while a broadcast is unproven.
        """
        if intent.reduce_only:
            return None
        wallet = self._wallet()
        if wallet is None:
            return None
        try:
            pending = self.attempts.pending(before=utcnow())
        except Exception:  # noqa: BLE001 - an unreadable outbox is not an empty one
            return _denied(intent, RiskDecision(False, ()), reason="RECONCILIATION_FAILED")
        now = utcnow()
        for attempt in pending:
            if attempt.wallet != wallet or attempt.chain != intent.chain:
                continue
            if self.age_bound.classify(attempt, now=now) == "stuck":
                return _denied(intent, RiskDecision(False, ()), reason=BROADCAST_UNKNOWN)
            return _denied(intent, RiskDecision(False, ()), reason=BROADCAST_UNRESOLVED)
        return None

    def _automation_denial(self, intent: Intent) -> ExecutionResult | None:
        """``None`` when this intent may run unattended, else the refusal.

        An intent with no ``automation`` is placed by a person through the approval queue
        and needs no automation consent. One that names a rule runs without anyone reading
        it, so the user it runs for must have an ``AutomationSetting`` whose tier carries
        the opt-in disclosure for that same user: the setting itself refuses at
        construction without one, so a missing setting and a mismatched one are the two
        ways to arrive here without consent. Both refuse before an order exists.
        """
        if intent.automation is None:
            return None
        setting = None
        if intent.actor is not None and self.automation_settings is not None:
            setting = self.automation_settings(intent.actor)
        if setting is None or setting.user != intent.actor or setting.requires_approval:
            return _denied(
                intent,
                RiskDecision(False, (RiskReason(AUTOMATION_CONSENT_REQUIRED),)),
                reason=AUTOMATION_CONSENT_REQUIRED,
            )
        return None

    def _pass_accepted(self, intent: Intent, decision: RiskDecision) -> RiskDecision:
        """Turn the choice findings a person accepted into warnings, and nothing else."""
        if decision.allowed or self.accepted_warnings is None or intent.automation is not None:
            return decision
        accepted = self.accepted_warnings(intent)
        verdict = classify_reasons(
            decision.reasons,
            automated=not accepted,
            policy=ChoicePolicy(
                overrides={code: "stop" for code in CHOICE_REASON_CODES if code not in accepted}
            ),
        )
        return replace(
            decision,
            allowed=verdict.allowed,
            reasons=verdict.reasons,
            warnings=verdict.warnings,
        )

    def _kill_switch_denial(
        self,
        intent: Intent,
        decision: RiskDecision,
        *,
        quote: Quote | None = None,
    ) -> ExecutionResult | None:
        """A fresh switch read: ``None`` when execution may proceed.

        The switch halts new risk, never an exit. A sell is bounded by the held position
        and cannot open a short, so every read is buy-only: an entry is refused and a
        reduce-only exit still settles. An unreadable switch also only refuses an entry;
        it must not trap funds.
        """
        if intent.side != "buy":
            return None
        try:
            self.kill_switch.check()
        except KillSwitchUnavailable:
            return _denied(intent, decision, reason="KILL_SWITCH_UNAVAILABLE", quote=quote)
        except KillSwitchActive:
            return _denied(intent, decision, reason="KILL_SWITCH_ACTIVE", quote=quote)
        return None

    def _resolve_attempt(
        self, attempt_id: str, state: Literal["journaled", "failed"], reason: str | None = None
    ) -> None:
        """Close a broadcast claim when this run knows the outcome.

        A failure to write the resolution is not a failure of the order: the journal is
        already booked, or the venue has answered, and a later reconcile can close the
        claim from those facts. The result the caller sees is unchanged.
        """
        try:
            self.attempts.resolve(attempt_id, state=state, reason=reason)
        except Exception:  # noqa: BLE001 - the claim is evidence, not the order's result
            pass

    def _record_refusal(self, order: Order, *, approved: ApprovedIntent, reason: str) -> None:
        """Write the durable refusal record. A log failure never un-refuses the order.

        The order is already stopped. A record that cannot be written is a missing piece
        of evidence, not a reason to let it through, so the exception is logged and
        dropped exactly as a lost outbox resolution is. The identity is the one every
        writer uses: the order's key-prefixed id and the approval digest.
        """
        try:
            self.attempts.refuse(
                RefusedOrder(
                    order_id=order.id,
                    payload_fingerprint=approved.digest,
                    reason=reason,
                    refused_at=utcnow(),
                )
            )
        except Exception:  # noqa: BLE001 - the refusal stands without its record
            logger.warning("could not record the refusal of %s", order.id, exc_info=True)

    async def _held_position(self, intent: Intent, fallback: PositionState) -> PositionState | None:
        """The position right before submit; ``None`` means it could not be read."""
        if self.position_source is None:
            return fallback
        try:
            fresh: PositionState | None = await self.position_source(intent)
        except Exception:  # noqa: BLE001 - an unreadable position must fail closed
            return None
        return fresh


def _consume_exception(future: asyncio.Future[ExecutionResult]) -> None:
    if not future.cancelled():
        future.exception()


def _size_request(
    intent: Intent, position: PositionState, snapshot: TokenSnapshot | None
) -> Intent | ExecutionResult:
    """Resolve a sell's token quantity from the position before it is quoted.

    A caller that knows the position sends the exact quantity. Without one, a normal sell
    converts its USD notional at the market mark and fails closed when the mark is
    unknown. A reduce-only exit with neither asks for the whole position: its executable
    sell quote is the exit's price, and a mark the platform cannot verify must not decide
    how much of the position to leave behind.
    """
    if intent.side == "buy":
        return intent
    held = position.quantity
    if held <= 0:
        return ExecutionResult(
            intent=intent,
            status="rejected",
            risk_decision=RiskDecision(True, ()),
            reason="INSUFFICIENT_POSITION",
        )
    if intent.quantity is not None:
        requested = intent.quantity
    elif intent.reduce_only:
        requested = held
    elif snapshot is not None and snapshot.price_usd is not None and snapshot.price_usd > 0:
        requested = intent.amount_usd / snapshot.price_usd
    else:
        return ExecutionResult(
            intent=intent,
            status="rejected",
            risk_decision=RiskDecision(True, ()),
            reason="PRICE_UNKNOWN",
        )
    quantity = min(requested, held)
    if quantity <= 0:
        return ExecutionResult(
            intent=intent,
            status="rejected",
            risk_decision=RiskDecision(True, ()),
            reason="INVALID_AMOUNT",
        )
    return intent.sized(amount_usd=intent.amount_usd, quantity=quantity)


def _order_from_quote(
    intent: Intent, quote: Quote, decision: RiskDecision
) -> Order | ExecutionResult:
    """Price the order from the quote, only when the quote is the approved size.

    The quote's input amount is the side risk approved: USD for a buy, token quantity
    for a sell. A venue that returns a different size cannot silently replace the
    approved order with a larger one.
    """
    if intent.side == "buy":
        quantity, amount_usd = quote.amount_out, quote.amount_in
        approved: Decimal | None = intent.amount_usd
    else:
        quantity, amount_usd = quote.amount_in, quote.amount_out
        approved = intent.quantity
    if quantity <= 0 or amount_usd <= 0:
        return ExecutionResult(
            intent=intent,
            status="rejected",
            risk_decision=decision,
            quote=quote,
            reason="NO_ROUTE",
        )
    if approved is None or not _consistent_size(quote.amount_in, approved):
        return ExecutionResult(
            intent=intent,
            status="rejected",
            risk_decision=decision,
            quote=quote,
            reason="QUOTE_SIZE_MISMATCH",
        )
    return Order(
        id=f"order:{intent.key}",
        idempotency_key=intent.key,
        chain=intent.chain,
        token_address=intent.token_address,
        side=intent.side,
        amount_usd=amount_usd,
        quantity=quantity,
        quote=quote,
        risk_decision=decision,
        reduce_only=intent.reduce_only,
        actor=intent.actor,
    )


def _exceeds_order(order: Order, fill: Fill, *, signed: bool) -> bool:
    """True when the receipt moved more than the order approved.

    The approved side is what the order spends. A signed buy is bounded by its USD: more
    tokens than quoted for the same spend is a better price, not a larger order. An
    unsigned fill keeps the stricter bound, because its receipt is the quote itself.
    """
    if signed and order.side == "buy":
        return fill.notional_usd > order.amount_usd
    return fill.quantity > order.quantity


def _consistent_size(quoted: Decimal, approved: Decimal) -> bool:
    """True when ``quoted`` is ``approved`` up to rounding."""
    if approved <= 0:
        return False
    return abs(quoted - approved) <= approved * _QUOTE_SIZE_TOLERANCE


def _journal_from(intent: Intent, fill: Fill, position: PositionState, *, book: str) -> Journal:
    avg_cost = position.avg_cost_usd
    cost_basis = None
    if fill.side == "sell":
        # Closing the whole position releases exactly what it cost. A partial exit's basis
        # is a computed value: multiply exactly, quantize once.
        cost_basis = (
            position.cost_usd
            if fill.quantity == position.quantity
            else min(position.cost_usd, quantize_money(exact_product(fill.quantity, avg_cost)))
        )
    return journal_from_fill(
        fill,
        chain=intent.chain,
        token_address=intent.token_address,
        avg_cost_usd=avg_cost,
        cost_basis_usd=cost_basis,
        book=book,
    )


def _quote_is_executable(quote: Quote) -> bool:
    return (
        quote.price > 0
        and quote.amount_in > 0
        and quote.amount_out > 0
        and quote.source is not None
    )


def _empty_position(intent: Intent) -> PositionState:
    return PositionState(
        chain=intent.chain,
        token_address=intent.token_address,
        symbol="",
        quantity=Decimal(0),
        cost_usd=Decimal(0),
    )


def _denied(
    intent: Intent,
    decision: RiskDecision,
    *,
    status: ExecutionStatus = "denied",
    reason: str | None = None,
    quote: Quote | None = None,
) -> ExecutionResult:
    if reason is None:
        reason = ",".join(str(code) for code in decision.reasons) or "RISK_DENIED"
    return ExecutionResult(
        intent=intent,
        status=status,
        risk_decision=decision,
        quote=quote,
        reason=reason,
    )


def _order_failed(
    order: Order,
    status: ExecutionStatus,
    reason: str,
    *,
    fill: Fill | None = None,
) -> ExecutionResult:
    return ExecutionResult(
        intent=_intent_from_order(order),
        status=status,
        risk_decision=order.risk_decision,
        quote=order.quote,
        order=order,
        fill=fill,
        reason=reason,
    )


def _intent_from_order(order: Order) -> Intent:
    return Intent(
        side=order.side,
        amount_usd=order.amount_usd,
        chain=order.chain,
        token_address=order.token_address,
        idempotency_key=order.idempotency_key,
        quantity=order.quantity,
        reduce_only=order.reduce_only,
        actor=order.actor,
    )


def _refused_before_submit(intent: Intent, order: Order, *, reason: str) -> ExecutionResult:
    """A refusal after pricing but before the venue saw the order (never cached)."""
    return ExecutionResult(
        intent=intent,
        status="rejected",
        risk_decision=order.risk_decision,
        quote=order.quote,
        reason=reason,
    )


def _custody_backed(boundary: SigningBoundary) -> bool:
    """True when the boundary signs through a signable per-user key handle.

    A signer that carries no handle signs with a key nobody owns, which is not custody. A
    ``handle`` that is not a :class:`~ezchain_core.vault.KeyHandle` has no owner and no
    fingerprint, so it is not custody either; checking the type here keeps a signer whose
    ``handle`` is merely present from raising ``AttributeError`` later. A watch-only handle
    cannot sign. All of them refuse in live.
    """
    return _custody_handle(boundary) is not None


def _custody_handle(boundary: SigningBoundary) -> KeyHandle | None:
    """The boundary's signable handle, or ``None`` when it is not a custody path."""
    signer = boundary.signer
    if not isinstance(signer, VaultBackedSigner):
        return None
    handle = signer.handle
    if not isinstance(handle, KeyHandle) or not handle.signable:
        return None
    return handle


def _conflict(intent: Intent) -> ExecutionResult:
    """A reused idempotency key that names a different order payload."""
    reason = RiskReason("IDEMPOTENCY_CONFLICT")
    return ExecutionResult(
        intent=intent,
        status="rejected",
        risk_decision=RiskDecision(False, (reason,)),
        reason=reason.code,
    )


def _should_cache(result: ExecutionResult) -> bool:
    """Cache only results that may have reached the venue.

    A pre-submit refusal carries no order, so it is retryable: a missing snapshot can be
    fixed and the same intent re-run. An order means the venue may have executed it, so
    the result is replayed rather than risked twice.
    """
    return result.order is not None


_FINGERPRINT_FIELDS = (
    "chain",
    "token_address",
    "side",
    "amount_usd",
    "quantity",
    "reduce_only",
    "strategy_id",
    "strategy_version",
    "risk_profile",
    # The principal is part of the payload: one user's intent and another's that happen to
    # share an idempotency key are two different requests, never a replay of one.
    "actor",
)


def _canonical_decimal(value: Decimal) -> str:
    """One spelling per value, so ``50``, ``50.0`` and ``50.00`` hash alike."""
    if not value.is_finite():
        raise ValueError("a fingerprint cannot be built from a non-finite decimal")
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def _intent_fingerprint(intent: Intent) -> str:
    """SHA-256 of the intent payload the idempotency key is bound to."""
    values = {name: getattr(intent, name) for name in _FINGERPRINT_FIELDS}
    canonical = {
        name: _canonical_decimal(value) if isinstance(value, Decimal) else value
        for name, value in values.items()
        if value is not None
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


__all__ = ["DedupeStore", "ExecutionPipeline", "IntentRejected", "RiskGate"]
