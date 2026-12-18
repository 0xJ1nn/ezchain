# SPDX-License-Identifier: AGPL-3.0-or-later
"""The outbox's blockhash-expiry rule: an expired claim is failed, everything else pends.

ADR-0060 §4: a claim whose signature has no status after the finalized height passes its
recorded ``last_valid_block_height`` is definitively failed. It is the one case where "no
answer" is proof. Every other unknown stays pending and quarantines the wallet.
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
    """A venue that knows nothing about the transaction but can read the chain height."""

    def __init__(self, height: int | None) -> None:
        self.height = height

    async def transaction_status(self, *, order_id: str, transaction_digest: str | None) -> VenueTxStatus:
        return VenueTxStatus("unknown")

    async def finalized_block_height(self) -> int | None:
        return self.height


class UnknownOnlyVenue:
    """A venue with no height reader at all: expiry can never be proven."""

    async def transaction_status(self, *, order_id: str, transaction_digest: str | None) -> VenueTxStatus:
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
        venue=NoStatusVenue(height=100),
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

    async def transaction_status(self, *, order_id: str, transaction_digest: str | None) -> VenueTxStatus:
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
