# SPDX-License-Identifier: AGPL-3.0-or-later
"""The outbox's blockhash-expiry rule: an expired claim is failed, everything else pends.

ADR-0060 §4: a claim is expired only when the finalized height has passed its recorded
``last_valid_block_height`` *and* the status re-read after that height answers an
explicit not-found. The height alone proves the transaction can no longer land, not that
it did not: one that landed in the last valid block still has a status. Every other
unknown stays pending and quarantines the wallet.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from ezchain_core import Fill, utcnow
from ezchain_executor import (
    BroadcastAttempt,
    FileAttemptLog,
    MemoryJournal,
    Reconciler,
    VenueTxStatus,
)


class NoStatusVenue:
    """A venue that answers unknown, then not-found once the height has passed.

    The second answer stands for the chain's explicit "no such signature": only that
    resolves a claim as expired.
    """

    def __init__(self, height: int | None, answers: list[VenueTxStatus] | None = None) -> None:
        self.height = height
        self.answers = answers or [VenueTxStatus("unknown"), VenueTxStatus("not_found")]
        self.calls = 0

    async def transaction_status(
        self, *, order_id: str, transaction_digest: str | None
    ) -> VenueTxStatus:
        answer = self.answers[min(self.calls, len(self.answers) - 1)]
        self.calls += 1
        return answer

    async def finalized_block_height(self) -> int | None:
        return self.height


class UnknownOnlyVenue:
    """A venue with no height reader at all: expiry can never be proven."""

    async def transaction_status(
        self, *, order_id: str, transaction_digest: str | None
    ) -> VenueTxStatus:
        return VenueTxStatus("unknown")


def attempt(path: Path, *, height: int | None) -> BroadcastAttempt:
    claim = BroadcastAttempt(
        id="order:expiry",
        group_id="fill:order:expiry",
        chain="solana",
        token_address="Mint1111111111111111111111111111111111111111",
        side="buy",
        avg_cost_usd=Decimal("1"),
        position_cost_usd=Decimal("10"),
        transaction_digest="digest-1",
        created_at=utcnow() - timedelta(minutes=5),
        wallet="Wallet111111111111111111111111111111111111111",
        payload_fingerprint="payload-a",
        last_valid_block_height=height,
    )
    FileAttemptLog(path).append(claim)
    return claim


@pytest.mark.asyncio
async def test_an_expired_blockhash_is_a_definitive_failure(tmp_path: Path) -> None:
    attempt(tmp_path / "attempts.jsonl", height=100)

    rows = await Reconciler(
        attempts=FileAttemptLog(tmp_path / "attempts.jsonl"),
        sink=MemoryJournal(),
        venue=NoStatusVenue(height=101),
        mode="live",
        min_age_seconds=0,
    ).run()

    assert [row.outcome for row in rows] == ["failed"]
    assert rows[0].reason == "BROADCAST_EXPIRED"
    assert FileAttemptLog(tmp_path / "attempts.jsonl").pending(before=utcnow()) == ()


@pytest.mark.asyncio
async def test_a_height_inside_the_window_stays_pending(tmp_path: Path) -> None:
    attempt(tmp_path / "attempts.jsonl", height=100)

    rows = await Reconciler(
        attempts=FileAttemptLog(tmp_path / "attempts.jsonl"),
        sink=MemoryJournal(),
        venue=NoStatusVenue(
            height=100, answers=[VenueTxStatus("unknown"), VenueTxStatus("not_found")]
        ),
        mode="live",
        min_age_seconds=0,
    ).run()

    assert [row.outcome for row in rows] == ["pending"]
    assert len(FileAttemptLog(tmp_path / "attempts.jsonl").pending(before=utcnow())) == 1


@pytest.mark.asyncio
async def test_a_transaction_that_landed_after_the_height_is_not_expired(tmp_path: Path) -> None:
    """The race: status read first (unknown), height passes, then the fill appears.

    Re-reading the status after the height is what keeps a landed transaction from
    being resolved as never-landed, which would let a retry spend twice.
    """
    attempt(tmp_path / "attempts.jsonl", height=100)
    fill = Fill(
        order_id="order:expiry",
        side="buy",
        quantity=Decimal("2"),
        price_usd=Decimal("5"),
        notional_usd=Decimal("10"),
        fee_usd=Decimal("0"),
    )
    venue = NoStatusVenue(
        height=101,
        answers=[
            VenueTxStatus("unknown"),
            VenueTxStatus("filled", fill=fill),
        ],
    )

    rows = await Reconciler(
        attempts=FileAttemptLog(tmp_path / "attempts.jsonl"),
        sink=MemoryJournal(),
        venue=venue,
        mode="live",
        min_age_seconds=0,
    ).run()

    assert [row.outcome for row in rows] == ["journaled"]
    assert len(FileAttemptLog(tmp_path / "attempts.jsonl").pending(before=utcnow())) == 0


@pytest.mark.asyncio
async def test_an_unreadable_status_after_the_height_is_never_an_expiry(tmp_path: Path) -> None:
    attempt(tmp_path / "attempts.jsonl", height=100)

    rows = await Reconciler(
        attempts=FileAttemptLog(tmp_path / "attempts.jsonl"),
        sink=MemoryJournal(),
        venue=NoStatusVenue(height=101, answers=[VenueTxStatus("unknown")]),
        mode="live",
        min_age_seconds=0,
    ).run()

    assert [row.outcome for row in rows] == ["pending"]
    assert len(FileAttemptLog(tmp_path / "attempts.jsonl").pending(before=utcnow())) == 1


@pytest.mark.asyncio
async def test_a_raising_status_after_the_height_is_never_an_expiry(tmp_path: Path) -> None:
    """An RPC failure is not the chain saying not-found, so the claim stays open."""

    class FlakyVenue(NoStatusVenue):
        async def transaction_status(
            self, *, order_id: str, transaction_digest: str | None
        ) -> VenueTxStatus:
            self.calls += 1
            if self.calls == 1:
                return VenueTxStatus("unknown")
            raise RuntimeError("RPC 503")

    attempt(tmp_path / "attempts.jsonl", height=100)

    rows = await Reconciler(
        attempts=FileAttemptLog(tmp_path / "attempts.jsonl"),
        sink=MemoryJournal(),
        venue=FlakyVenue(height=101),
        mode="live",
        min_age_seconds=0,
    ).run()

    assert [row.outcome for row in rows] == ["pending"]
    assert len(FileAttemptLog(tmp_path / "attempts.jsonl").pending(before=utcnow())) == 1


@pytest.mark.asyncio
async def test_a_claim_without_a_recorded_height_is_never_expired(tmp_path: Path) -> None:
    attempt(tmp_path / "attempts.jsonl", height=None)

    rows = await Reconciler(
        attempts=FileAttemptLog(tmp_path / "attempts.jsonl"),
        sink=MemoryJournal(),
        venue=NoStatusVenue(height=10**9),
        mode="live",
        min_age_seconds=0,
    ).run()

    assert [row.outcome for row in rows] == ["pending"]


@pytest.mark.asyncio
async def test_an_unreadable_height_is_not_an_expiry(tmp_path: Path) -> None:
    attempt(tmp_path / "attempts.jsonl", height=100)

    rows = await Reconciler(
        attempts=FileAttemptLog(tmp_path / "attempts.jsonl"),
        sink=MemoryJournal(),
        venue=NoStatusVenue(height=None),
        mode="live",
        min_age_seconds=0,
    ).run()

    assert [row.outcome for row in rows] == ["pending"]


@pytest.mark.asyncio
async def test_a_venue_without_a_height_reader_is_not_an_expiry(tmp_path: Path) -> None:
    attempt(tmp_path / "attempts.jsonl", height=1)

    rows = await Reconciler(
        attempts=FileAttemptLog(tmp_path / "attempts.jsonl"),
        sink=MemoryJournal(),
        venue=UnknownOnlyVenue(),
        mode="live",
        min_age_seconds=0,
    ).run()

    assert [row.outcome for row in rows] == ["pending"]


@pytest.mark.asyncio
async def test_the_same_claim_through_two_processes_resolves_once(tmp_path: Path) -> None:
    """A restart mid-flight: the second pass sees a resolved claim and does nothing."""
    attempt(tmp_path / "attempts.jsonl", height=100)

    first = await Reconciler(
        attempts=FileAttemptLog(tmp_path / "attempts.jsonl"),
        sink=MemoryJournal(),
        venue=NoStatusVenue(height=101),
        mode="live",
        min_age_seconds=0,
    ).run()
    second = await Reconciler(
        attempts=FileAttemptLog(tmp_path / "attempts.jsonl"),
        sink=MemoryJournal(),
        venue=NoStatusVenue(height=101),
        mode="live",
        min_age_seconds=0,
    ).run()

    assert [row.outcome for row in first] == ["failed"]
    assert second == ()


class FilledVenue:
    """The transaction did land, and the receipt is the fill."""

    def __init__(self) -> None:
        self.fill = Fill(
            order_id="order:expiry",
            side="buy",
            quantity=Decimal("2"),
            price_usd=Decimal("5"),
            notional_usd=Decimal("10"),
            fee_usd=Decimal("0"),
        )

    async def transaction_status(
        self, *, order_id: str, transaction_digest: str | None
    ) -> VenueTxStatus:
        return VenueTxStatus("filled", fill=self.fill)

    async def finalized_block_height(self) -> int | None:
        return 10**9


@pytest.mark.asyncio
async def test_a_filled_claim_journals_even_past_its_height(tmp_path: Path) -> None:
    """Expiry is only for an unknown; a proven fill is booked, never dropped."""
    attempt(tmp_path / "attempts.jsonl", height=1)
    ledger = MemoryJournal()

    rows = await Reconciler(
        attempts=FileAttemptLog(tmp_path / "attempts.jsonl"),
        sink=ledger,
        venue=FilledVenue(),
        mode="live",
        min_age_seconds=0,
    ).run()

    assert [row.outcome for row in rows] == ["journaled"]
    assert ledger.groups == ("fill:order:expiry",)
