# SPDX-License-Identifier: AGPL-3.0-or-later
"""Paper and live must agree on decisions and never share a number.

The paper-side boundary is pinned here. Live comparisons are skipped with the owning
field named: there is no live book or live adapter to compare against yet.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from ezchain_api.config import Settings
from ezchain_api.mode import mode_status
from ezchain_core import (
    Intent,
    PairInfo,
    RiskLimits,
    SourceRef,
    TokenSnapshot,
    utcnow,
)
from ezchain_executor import ExecutionPipeline, FakeVenue, MemoryJournal
from ezchain_executor.kill_switch import KillSwitch

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"


def test_paper_mode_reports_no_live_availability() -> None:
    settings = Settings(environment="test", execution_mode="paper", build_hash="bench-paper")
    assert mode_status(settings)["execution"] == "paper"
    assert mode_status(settings)["live_available"] is False


def snapshot() -> TokenSnapshot:
    observed = utcnow()
    return TokenSnapshot(
        safety={"status": "verified", "reason": "TEST_ONLY"},
        chain=CHAIN,
        address=TOKEN,
        symbol="TEST",
        name="Test",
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
        stale=False,
        pair_created_at=observed - timedelta(days=1),
    )


@pytest.mark.asyncio
async def test_an_armed_kill_switch_refuses_before_a_venue_sees_the_order() -> None:
    venue = FakeVenue()
    journal = MemoryJournal()
    pipe = ExecutionPipeline(
        venue=venue,
        sink=journal,
        limits=RiskLimits(
            max_order_usd=Decimal("1000"),
            max_position_usd=Decimal("2500"),
            max_open_positions=10,
            max_daily_loss_usd=Decimal("500"),
            max_quote_age_seconds=60,
            min_liquidity_usd=Decimal("10000"),
            paper_mark_max_order_usd=Decimal("250"),
            min_pair_age_minutes=10,
            max_price_impact_pct=Decimal("0.5"),
        ),
        kill_switch=KillSwitch(read=lambda: True),
    )
    intent = Intent(
        side="buy",
        amount_usd=Decimal("100"),
        chain=CHAIN,
        token_address=TOKEN,
        idempotency_key="kill-bench",
    )

    result = await pipe.run(intent, snapshot=snapshot())

    assert result.reason == "KILL_SWITCH_ACTIVE"
    assert venue.quote_calls == 0
    assert venue.submit_calls == 0
    assert journal.groups == ()


def test_paper_and_live_numbers_never_mix() -> None:
    pytest.skip(
        "there is one book and no live ledger prefix; LIVE-TRADE owns the separated book "
        "and the mode stamped on every read model"
    )


def test_the_same_scenario_gives_the_same_decision_in_paper_and_live() -> None:
    pytest.skip(
        "no live venue adapter or live order path exists; LIVE-TRADE owns the adapter "
        "and this suite is ready to run the comparison once it lands"
    )


def test_reconciliation_stays_green_across_a_restart() -> None:
    pytest.skip(
        "on-chain balance reconciliation and the reconciler boot hook are not built; "
        "LIVE-TRADE owns the adapter and AUDIT owns the claim"
    )
