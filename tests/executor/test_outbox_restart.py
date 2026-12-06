# SPDX-License-Identifier: AGPL-3.0-or-later
"""A restart between broadcast and journal books one order, one fill and one group (#495).

The claim is written and fsynced before the venue sees the order. If the process dies
before the ledger append, a new process reads the file, asks the venue what happened and
books the receipt exactly once. This drill runs the same claim through two reconcile passes
and proves the second adds nothing, so a restart cannot invent a second fill.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from ezchain_core import (
    Intent,
    Journal,
    PairInfo,
    RiskLimits,
    SourceRef,
    TokenSnapshot,
    utcnow,
)
from ezchain_executor import (
    ExecutionPipeline,
    FakeVenue,
    FileAttemptLog,
    KillSwitch,
    MemoryJournal,
    Reconciler,
)

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"


def make_snapshot() -> TokenSnapshot:
    observed = utcnow()
    return TokenSnapshot(
        chain=CHAIN,
        address=TOKEN,
        symbol="TEST",
        name="Test",
        safety={"status": "verified", "reason": "TEST_ONLY"},
        price_usd=Decimal("2"),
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
                price_usd=Decimal("2"),
                liquidity_usd=Decimal("500000"),
                volume_24h_usd=Decimal("1000000"),
                url=None,
            ),
        ),
        source=SourceRef("dexscreener", None, observed),
        pair_created_at=observed - timedelta(days=1),
    )


def risk_limits() -> RiskLimits:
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


class DiedBeforeJournal:
    """The venue filled; the process died before the ledger append returned."""

    def append(self, journal: Journal) -> None:
        raise RuntimeError("the process died before the journal append")


def _buy() -> Intent:
    return Intent(
        side="buy",
        amount_usd=Decimal("100"),
        chain=CHAIN,
        token_address=TOKEN,
        idempotency_key="restart-drill-1",
    )


@pytest.mark.asyncio
async def test_the_second_process_books_the_claim_once_and_invents_nothing(
    tmp_path: Path,
) -> None:
    path = tmp_path / "attempts.jsonl"
    log = FileAttemptLog(path)
    venue = FakeVenue(fee_usd=Decimal("1"))
    pipe = ExecutionPipeline(
        venue=venue,
        sink=DiedBeforeJournal(),
        limits=risk_limits(),
        kill_switch=KillSwitch(read=lambda: False),
        timeout_seconds=0.2,
        attempts=log,
    )

    crashed = await pipe.run(_buy(), snapshot=make_snapshot())

    assert crashed.status == "journal_error"
    assert crashed.fill is not None
    assert len(FileAttemptLog(path).pending(before=utcnow())) == 1

    # Restart: a new log object reads the same file, and a new sink is the new ledger.
    ledger = MemoryJournal()
    first = await Reconciler(
        attempts=FileAttemptLog(path),
        sink=ledger,
        venue=venue,
        mode="paper",
        min_age_seconds=0,
    ).run()
    second = await Reconciler(
        attempts=FileAttemptLog(path),
        sink=ledger,
        venue=venue,
        mode="paper",
        min_age_seconds=0,
    ).run()

    assert [item.outcome for item in first] == ["journaled"]
    assert second == (), "a resolved claim is not booked twice"
    assert ledger.groups == (f"fill:{crashed.fill.order_id}",)
    assert len(ledger.entries) > 0
    assert sum(entry.usd_value for entry in ledger.entries) == Decimal("0")
