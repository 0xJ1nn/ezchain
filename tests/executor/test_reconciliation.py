# SPDX-License-Identifier: AGPL-3.0-or-later
"""A crash between broadcast and journal is found and booked exactly once.

The outbox is written before the venue sees the order, so a process that dies before the
ledger append leaves a claim. A later pass asks the venue what actually happened and
books the receipt from the claim's persisted inputs. The tests here drive a real
file-backed outbox across a simulated restart, a venue that never filled, and a venue
whose answer is unavailable, and they check that a reconcile beside a live fill is inert.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from ezchain_core import (
    Fill,
    Intent,
    Journal,
    PairInfo,
    PositionState,
    RiskLimits,
    SourceRef,
    TokenSnapshot,
    utcnow,
)
from ezchain_executor import (
    AttemptConflict,
    AttemptLog,
    BroadcastAttempt,
    ExecutionPipeline,
    FakeVenue,
    FileAttemptLog,
    KillSwitch,
    MemoryAttemptLog,
    MemoryJournal,
    Reconciler,
    RefusedOrder,
    VenueTxStatus,
)

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"


class _BrokenSink:
    """The venue filled; the ledger append never completed."""

    def append(self, journal: Journal) -> None:
        raise RuntimeError("process died before the journal")


class _BlindAttemptLog:
    """An outbox that refuses the claim: no broadcast may happen."""

    def append(self, attempt: BroadcastAttempt) -> None:
        raise RuntimeError("the outbox is read-only")

    def pending(self, *, before: Any) -> tuple[BroadcastAttempt, ...]:
        return ()

    def resolve(self, attempt_id: str, *, state: str, reason: str | None = None) -> None:
        return None


class _ForgetfulAttemptLog(MemoryAttemptLog):
    """A pass that books but loses its resolution must not book twice."""

    def resolve(self, attempt_id: str, *, state: str, reason: str | None = None) -> None:
        return None


class _ObservedVenue(FakeVenue):
    """Checks the claim is durable at the moment submit is called."""

    def __init__(self, log: AttemptLog, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._log = log
        self.claim_at_submit = -1

    async def submit(self, order: Any, signed: Any = None) -> Fill:
        self.claim_at_submit = len(self._log.pending(before=utcnow() + timedelta(seconds=1)))
        return await super().submit(order, signed)


class _VagueVenue(FakeVenue):
    """A venue whose status read is unavailable, then recovers."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.status_mode = "unknown"

    async def transaction_status(
        self, *, order_id: str, transaction_digest: str | None
    ) -> VenueTxStatus:
        if self.status_mode == "unknown":
            return VenueTxStatus("unknown")
        return await super().transaction_status(
            order_id=order_id, transaction_digest=transaction_digest
        )


def buy(**overrides: object) -> Intent:
    values: dict[str, object] = {
        "side": "buy",
        "amount_usd": Decimal("100"),
        "chain": CHAIN,
        "token_address": TOKEN,
        "idempotency_key": "intent-1",
    }
    values.update(overrides)
    return Intent(**values)  # type: ignore[arg-type]


def sell(**overrides: object) -> Intent:
    values: dict[str, object] = {
        "side": "sell",
        "amount_usd": Decimal("0"),
        "chain": CHAIN,
        "token_address": TOKEN,
        "idempotency_key": "exit-1",
        "quantity": Decimal("10"),
        "reduce_only": True,
    }
    values.update(overrides)
    return Intent(**values)  # type: ignore[arg-type]


def snapshot(price: str = "2") -> TokenSnapshot:
    observed = utcnow()
    return TokenSnapshot(
        safety={"status": "verified", "reason": "TEST_ONLY"},
        chain=CHAIN,
        address=TOKEN,
        symbol="TEST",
        name="Test",
        price_usd=Decimal(price),
        liquidity_usd=Decimal("500000"),
        volume_24h_usd=Decimal("1000000"),
        price_change_m5=Decimal("0"),
        price_change_h1=Decimal("1"),
        price_change_h6=Decimal("0"),
        price_change_h24=Decimal("0"),
        pairs=(
            PairInfo(
                pair_address="pair-1",
                dex="raydium",
                quote_token="USDC",
                price_usd=Decimal(price),
                liquidity_usd=Decimal("500000"),
                volume_24h_usd=Decimal("1000000"),
                url=None,
            ),
        ),
        source=SourceRef("dexscreener", None, observed),
        pair_created_at=observed - timedelta(days=1),
    )


def limits() -> RiskLimits:
    return RiskLimits(
        max_order_usd=Decimal("1000"),
        max_position_usd=Decimal("2500"),
        max_open_positions=10,
        max_daily_loss_usd=Decimal("500"),
        max_quote_age_seconds=60,
        min_liquidity_usd=Decimal("10000"),
        paper_mark_max_order_usd=Decimal("250"),
        min_pair_age_minutes=10,
        max_price_impact_pct=Decimal("0.5"),
    )


def position(quantity: str = "0", cost: str = "0") -> PositionState:
    return PositionState(
        chain=CHAIN,
        token_address=TOKEN,
        symbol="TEST",
        quantity=Decimal(quantity),
        cost_usd=Decimal(cost),
    )


def make_pipe(venue: FakeVenue, sink: Any, log: AttemptLog) -> ExecutionPipeline:
    return ExecutionPipeline(
        venue=venue,
        mode="paper",
        sink=sink,
        limits=limits(),
        kill_switch=KillSwitch(read=lambda: False),
        timeout_seconds=0.2,
        attempts=log,
    )


@pytest.mark.asyncio
async def test_a_crash_after_broadcast_leaves_a_claim_a_new_process_can_book(
    tmp_path: Path,
) -> None:
    """A file-backed claim survives the process that wrote it, and the fill is booked once."""
    path = tmp_path / "attempts.jsonl"
    log = FileAttemptLog(path)
    venue = FakeVenue(fee_usd=Decimal("1"))
    result = await make_pipe(venue, _BrokenSink(), log).run(buy(), snapshot=snapshot())

    assert result.status == "journal_error"
    assert result.fill is not None
    assert len(log.pending(before=utcnow())) == 1

    # A new object, reading the file left on disk, stands in for a restarted process.
    recovered = FileAttemptLog(path)
    assert len(recovered.pending(before=utcnow())) == 1

    ledger = MemoryJournal()
    outcomes = await Reconciler(
        attempts=recovered, sink=ledger, venue=venue, mode="paper", min_age_seconds=0
    ).run()

    assert [item.outcome for item in outcomes] == ["journaled"]
    assert ledger.groups == (f"fill:{result.fill.order_id}",)
    assert sum(entry.usd_value for entry in ledger.entries) == Decimal("0")
    assert recovered.pending(before=utcnow()) == ()


@pytest.mark.asyncio
async def test_the_claim_is_written_before_the_venue_sees_the_order(tmp_path: Path) -> None:
    log = FileAttemptLog(tmp_path / "attempts.jsonl")
    venue = _ObservedVenue(log)

    result = await make_pipe(venue, MemoryJournal(), log).run(buy(), snapshot=snapshot())

    assert result.status == "filled"
    assert venue.claim_at_submit == 1, "submit saw no durable claim for its own order"


@pytest.mark.asyncio
async def test_an_outbox_that_refuses_the_claim_prevents_the_broadcast() -> None:
    venue = FakeVenue()
    result = await make_pipe(venue, MemoryJournal(), _BlindAttemptLog()).run(
        buy(), snapshot=snapshot()
    )

    assert result.status == "rejected"
    assert result.reason == "RECONCILIATION_FAILED"
    assert venue.submit_calls == 0
    assert result.fill is None


@pytest.mark.asyncio
async def test_a_reconcile_while_a_claim_is_still_live_touches_nothing() -> None:
    """A live submit's claim is younger than the grace window, so it is left alone."""
    log = MemoryAttemptLog()
    venue = FakeVenue()
    ledger = MemoryJournal()
    await make_pipe(venue, ledger, log).run(buy(), snapshot=snapshot())
    # The ordinary run resolves its claim; a fresh one stands for a fill in flight.
    fresh = BroadcastAttempt(
        id="order:in-flight",
        group_id="fill:order:in-flight",
        chain=CHAIN,
        token_address=TOKEN,
        side="buy",
        avg_cost_usd=Decimal("0"),
        position_cost_usd=Decimal("0"),
        transaction_digest=None,
        created_at=utcnow(),
    )
    log.append(fresh)

    outcomes = await Reconciler(attempts=log, sink=ledger, venue=venue, mode="paper").run()

    assert outcomes == ()
    assert len(ledger) == 1


@pytest.mark.asyncio
async def test_a_venue_that_never_filled_fails_the_claim_with_a_stable_code() -> None:
    log = MemoryAttemptLog()
    venue = FakeVenue()
    await make_pipe(venue, _BrokenSink(), log).run(buy(), snapshot=snapshot())
    venue.status_mode = "not_found"
    ledger = MemoryJournal()

    outcomes = await Reconciler(
        attempts=log, sink=ledger, venue=venue, mode="paper", min_age_seconds=0
    ).run()

    assert [(item.outcome, item.reason) for item in outcomes] == [("failed", "VENUE_REJECTED")]
    assert log.pending(before=utcnow()) == ()
    assert len(ledger) == 0


@pytest.mark.asyncio
async def test_an_unavailable_status_keeps_the_claim_open_until_it_can_be_answered() -> None:
    log = MemoryAttemptLog()
    venue = _VagueVenue()
    await make_pipe(venue, _BrokenSink(), log).run(buy(), snapshot=snapshot())
    ledger = MemoryJournal()

    first = await Reconciler(
        attempts=log, sink=ledger, venue=venue, mode="paper", min_age_seconds=0
    ).run()
    assert [(item.outcome, item.reason) for item in first] == [("pending", "RECONCILIATION_FAILED")]
    assert len(log.pending(before=utcnow())) == 1
    assert len(ledger) == 0

    venue.status_mode = "normal"
    second = await Reconciler(
        attempts=log, sink=ledger, venue=venue, mode="paper", min_age_seconds=0
    ).run()
    assert [item.outcome for item in second] == ["journaled"]
    assert len(ledger) == 1
    assert log.pending(before=utcnow()) == ()


@pytest.mark.asyncio
async def test_a_lost_resolution_does_not_book_the_same_fill_twice() -> None:
    """A pass that cannot record its resolution must not duplicate the journal."""
    log = _ForgetfulAttemptLog()
    venue = FakeVenue()
    await make_pipe(venue, _BrokenSink(), log).run(buy(), snapshot=snapshot())
    ledger = MemoryJournal()
    reconciler = Reconciler(attempts=log, sink=ledger, venue=venue, mode="paper", min_age_seconds=0)

    assert [item.outcome for item in await reconciler.run()] == ["journaled"]
    assert [item.outcome for item in await reconciler.run()] == ["journaled"]
    assert len(ledger) == 1


@pytest.mark.asyncio
async def test_a_partial_sell_is_reconciled_from_the_receipt_not_the_order() -> None:
    """The late journal uses the venue's fill quantity and its derived cost basis."""
    log = MemoryAttemptLog()
    venue = FakeVenue(mode="partial", partial_ratio=Decimal("0.5"), fee_usd=Decimal("1"))
    held = position(quantity="20", cost="40")
    pipe = make_pipe(venue, _BrokenSink(), log)
    result = await pipe.run(sell(), snapshot=snapshot(), position=held)
    assert result.status == "journal_error"
    assert result.fill is not None
    assert result.fill.quantity == Decimal("5")

    ledger = MemoryJournal()
    outcomes = await Reconciler(
        attempts=log, sink=ledger, venue=venue, mode="paper", min_age_seconds=0
    ).run()

    assert [item.outcome for item in outcomes] == ["journaled"]
    booked = ledger.entries
    position_leg = next(entry for entry in booked if entry.account.startswith("position:"))
    assert position_leg.amount == -result.fill.quantity
    assert next(entry for entry in booked if entry.account == "cash:USD").usd_value == Decimal(
        "10"
    )  # 5 tokens at $2, from the receipt
    assert sum(entry.usd_value for entry in booked) == Decimal("0")


def test_a_reconciler_has_no_default_mode() -> None:
    """A live reconciler built without a mode would book a live fill into paper."""
    with pytest.raises(TypeError):
        Reconciler(attempts=MemoryAttemptLog(), sink=MemoryJournal(), venue=FakeVenue())


# --- Age bounds and unproven broadcasts (#462) -------------------------------


def test_an_attempt_is_in_flight_late_or_stuck_by_its_age() -> None:
    from datetime import datetime

    from ezchain_executor import AttemptAgeBound

    now = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
    bound = AttemptAgeBound(timeout_seconds=10, stuck_seconds=60)

    def at(seconds: float):  # type: ignore[no-untyped-def]
        return BroadcastAttempt(
            id="order:1",
            group_id="fill:order:1",
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            avg_cost_usd=Decimal("2"),
            position_cost_usd=Decimal("0"),
            transaction_digest=None,
            created_at=now - timedelta(seconds=seconds),
            wallet="Wallet11111111111111111111111111111111111111",
        )

    assert bound.classify(at(5), now=now) == "in_flight"
    assert bound.classify(at(30), now=now) == "unconfirmed"
    assert bound.classify(at(120), now=now) == "stuck"


def test_the_stuck_bound_cannot_be_shorter_than_the_submit_deadline() -> None:
    from ezchain_executor import AttemptAgeBound

    with pytest.raises(ValueError):
        AttemptAgeBound(timeout_seconds=10, stuck_seconds=5)


@pytest.mark.asyncio
async def test_an_unanswered_claim_past_its_bound_is_unknown_and_stays_open() -> None:
    log = MemoryAttemptLog()
    venue = _VagueVenue()
    await make_pipe(venue, _BrokenSink(), log).run(buy(), snapshot=snapshot())
    ledger = MemoryJournal()
    submitted = venue.submit_calls

    outcomes = await Reconciler(
        attempts=log,
        sink=ledger,
        venue=venue,
        mode="paper",
        min_age_seconds=0,
        unknown_after_seconds=0,
    ).run()

    assert [(item.outcome, item.reason) for item in outcomes] == [("unknown", "BROADCAST_UNKNOWN")]
    assert len(log.pending(before=utcnow())) == 1, "unknown is not a resolution"
    assert len(ledger) == 0
    assert venue.submit_calls == submitted, "an unproven claim is never resent"


@pytest.mark.asyncio
async def test_an_unanswered_claim_inside_its_bound_stays_pending_not_unknown() -> None:
    log = MemoryAttemptLog()
    venue = _VagueVenue()
    await make_pipe(venue, _BrokenSink(), log).run(buy(), snapshot=snapshot())

    outcomes = await Reconciler(
        attempts=log,
        sink=MemoryJournal(),
        venue=venue,
        mode="paper",
        min_age_seconds=0,
        unknown_after_seconds=3600,
    ).run()

    assert [item.outcome for item in outcomes] == ["pending"]


@pytest.mark.asyncio
async def test_the_wallet_survives_a_file_backed_restart_with_the_claim(tmp_path: Path) -> None:
    path = tmp_path / "attempts.jsonl"
    log = FileAttemptLog(path)
    log.append(
        BroadcastAttempt(
            id="order:1",
            group_id="fill:order:1",
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            avg_cost_usd=Decimal("2"),
            position_cost_usd=Decimal("0"),
            transaction_digest=None,
            created_at=utcnow(),
            wallet="Wallet11111111111111111111111111111111111111",
        )
    )

    recovered = FileAttemptLog(path).pending(before=utcnow())

    assert [attempt.wallet for attempt in recovered] == [
        "Wallet11111111111111111111111111111111111111"
    ]


@pytest.mark.asyncio
async def test_the_boot_pass_books_a_crashed_claim_once(tmp_path: Path) -> None:
    """A restarted process resolves the claim on boot: one fill, one ledger group."""
    path = tmp_path / "attempts.jsonl"
    venue = FakeVenue(fee_usd=Decimal("1"))
    crashed = await make_pipe(venue, _BrokenSink(), FileAttemptLog(path)).run(
        buy(), snapshot=snapshot()
    )
    assert crashed.status == "journal_error"
    assert crashed.fill is not None

    # A new pipeline over the same outbox and a fresh ledger stands in for the restart.
    ledger = MemoryJournal()
    restarted = make_pipe(venue, ledger, FileAttemptLog(path))

    first = await restarted.reconcile(min_age_seconds=0)

    assert [item.outcome for item in first] == ["journaled"]
    assert ledger.groups == (f"fill:{crashed.fill.order_id}",)
    assert len(ledger) == 1
    # The boot pass is idempotent: the resolution it wrote is what the next boot reads.
    assert await restarted.reconcile(min_age_seconds=0) == ()
    assert len(ledger) == 1


@pytest.mark.asyncio
async def test_a_partial_claim_write_does_not_make_the_outbox_unreadable(
    tmp_path: Path,
) -> None:
    """A short write leaves a fragment; the boot pass must still read the whole claims.

    ENOSPC during an append leaves the prefix of one line on disk. That fragment can never
    resolve, but it must not stop the reader: the claim written before it is still the
    evidence the boot pass reconciles.
    """
    path = tmp_path / "attempts.jsonl"
    attempt = BroadcastAttempt(
        id="order:before-the-short-write",
        group_id="fill:order:before-the-short-write",
        chain=CHAIN,
        token_address=TOKEN,
        side="buy",
        avg_cost_usd=Decimal("0"),
        position_cost_usd=Decimal("0"),
        transaction_digest=None,
        created_at=utcnow() - timedelta(minutes=5),
    )
    log = FileAttemptLog(path)
    log.append(attempt)
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"type":"attempt","id":"order:half-writ')

    # Reading, appending after the fragment, and the boot pass all work.
    assert [row.id for row in log.pending(before=utcnow())] == [attempt.id]
    later = BroadcastAttempt(
        id="order:after-the-short-write",
        group_id="fill:order:after-the-short-write",
        chain=CHAIN,
        token_address=TOKEN,
        side="buy",
        avg_cost_usd=Decimal("0"),
        position_cost_usd=Decimal("0"),
        transaction_digest=None,
        created_at=utcnow(),
    )
    log.append(later)
    assert {row.id for row in log.pending(before=utcnow())} == {attempt.id, later.id}

    # The boot pass reads both whole claims; neither is lost to the fragment between them.
    ledger = MemoryJournal()
    pipe = make_pipe(FakeVenue(), ledger, FileAttemptLog(path))
    reconciled = await pipe.reconcile(min_age_seconds=0)
    assert {item.attempt_id for item in reconciled} == {attempt.id, later.id}


@pytest.mark.asyncio
async def test_a_second_claim_for_the_same_id_is_refused_across_instances(
    tmp_path: Path,
) -> None:
    """The durable store is the uniqueness constraint: two processes cannot both claim."""
    path = tmp_path / "attempts.jsonl"
    attempt = BroadcastAttempt(
        id="order:one",
        group_id="fill:order:one",
        chain=CHAIN,
        token_address=TOKEN,
        side="buy",
        avg_cost_usd=Decimal("0"),
        position_cost_usd=Decimal("0"),
        transaction_digest=None,
        created_at=utcnow(),
    )
    FileAttemptLog(path).append(attempt)

    with pytest.raises(ValueError, match="already recorded"):
        FileAttemptLog(path).append(attempt)


def test_a_refusal_is_durable_evidence_and_never_a_pending_claim(tmp_path: Path) -> None:
    """A pre-broadcast refusal is recorded, survives a restart, and blocks nothing."""
    path = tmp_path / "attempts.jsonl"
    refusal = RefusedOrder(
        order_id="order:reverted",
        payload_fingerprint="payload-a",
        reason="SIMULATION_FAILED",
        refused_at=utcnow(),
    )
    FileAttemptLog(path).refuse(refusal)

    reopened = FileAttemptLog(path)

    assert reopened.refusals() == (refusal,)
    assert reopened.refusals(order_id="order:reverted") == (refusal,)
    assert reopened.refusals(order_id="order:other") == ()
    # A refusal is not a broadcast: nothing waits on it and no wallet is quarantined.
    assert reopened.pending(before=utcnow()) == ()


@pytest.mark.parametrize("store", ["file", "memory"])
def test_a_reused_claim_with_a_changed_payload_is_a_conflict(store: str, tmp_path: Path) -> None:
    """The key is bound to the payload it claimed: a changed one is a typed conflict.

    A restart loses the in-memory dedupe map, so the durable claim is the only record
    that a key already named an order. Reusing it for a different size, chain or side
    must be refused as a conflict rather than broadcast as a second order.
    """
    log: AttemptLog = (
        FileAttemptLog(tmp_path / "attempts.jsonl") if store == "file" else MemoryAttemptLog()
    )
    attempt = BroadcastAttempt(
        id="order:bound",
        group_id="fill:order:bound",
        chain=CHAIN,
        token_address=TOKEN,
        side="buy",
        avg_cost_usd=Decimal("0"),
        position_cost_usd=Decimal("0"),
        transaction_digest=None,
        created_at=utcnow(),
        payload_fingerprint="payload-a",
    )
    log.append(attempt)

    with pytest.raises(AttemptConflict, match="different payload"):
        log.append(
            replace(attempt, position_cost_usd=Decimal("1"), payload_fingerprint="payload-b")
        )

    # The same payload is still one claim: a duplicate, never a second row.
    with pytest.raises(AttemptConflict, match="already recorded"):
        log.append(attempt)
    assert len(log.pending(before=utcnow() + timedelta(seconds=1))) == 1


@pytest.mark.asyncio
async def test_a_restarted_pipeline_refuses_a_key_reused_for_a_changed_order(
    tmp_path: Path,
) -> None:
    """The pipeline reads the durable claim, not only its in-memory dedupe map."""
    path = tmp_path / "attempts.jsonl"
    first_venue = FakeVenue()
    first = await make_pipe(first_venue, MemoryJournal(), FileAttemptLog(path)).run(
        buy(), snapshot=snapshot()
    )
    assert first.status == "filled"

    # A restart: a new pipeline with an empty dedupe store, the same durable outbox.
    second_venue = FakeVenue()
    conflict = await make_pipe(second_venue, MemoryJournal(), FileAttemptLog(path)).run(
        buy(amount_usd=Decimal("101")), snapshot=snapshot()
    )

    assert conflict.status == "rejected"
    assert conflict.reason == "IDEMPOTENCY_CONFLICT"
    assert second_venue.submit_calls == 0
