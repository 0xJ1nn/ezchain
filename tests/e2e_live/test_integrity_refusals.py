# SPDX-License-Identifier: AGPL-3.0-or-later
"""Integrity failures refuse with their reason code and move no funds.

The pipeline cases use the fake venue so the refusal can be proven before a real venue
adapter is merged. Fork-backed simulation and on-chain balance cases are named and
skipped here rather than reported as passes: the owning fields must land them first.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest

from ezchain_core import Intent, PairInfo, RiskLimits, SourceRef, TokenSnapshot, utcnow
from ezchain_core.reason_codes import reason
from ezchain_core.signing import (
    PreparedTransaction,
    TransactionPayload,
    verify_prepared_transaction,
)
from ezchain_executor import ExecutionPipeline, FakeVenue, MemoryJournal
from ezchain_executor.kill_switch import KillSwitch

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"

EXPECTED_CODES = {
    "stale mark": "SNAPSHOT_STALE",
    "missing quote": "NO_QUOTE",
    "unknown balance": "EQUITY_UNKNOWN",
    "simulation revert": "SIMULATION_FAILED",
    "wrong chain": "TRANSACTION_CHAIN_MISMATCH",
    "tampered signed transaction": "TRANSACTION_AMOUNT_MISMATCH",
    "idempotency conflict": "IDEMPOTENCY_CONFLICT",
}


@pytest.mark.parametrize(("case", "code"), sorted(EXPECTED_CODES.items()))
def test_each_refusal_has_a_taxonomy_code(case: str, code: str) -> None:
    spec = reason(code)
    assert spec.code == code, case


def test_a_tampered_transaction_is_refused_before_signing() -> None:
    payload = TransactionPayload(
        cluster="devnet",
        program_id="JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4",
        mint=TOKEN,
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("49"),
        recipient="recipient",
        idempotency_key="intent-1",
    )
    approved = replace(payload, amount=Decimal("100"))
    prepared = PreparedTransaction(raw=b"test-only-transaction-bytes", payload=payload)
    tampered = replace(approved, amount=Decimal("101"))

    assert verify_prepared_transaction(prepared, tampered) == "TRANSACTION_AMOUNT_MISMATCH"


def test_a_transaction_for_another_cluster_is_refused() -> None:
    payload = TransactionPayload(
        cluster="mainnet-beta",
        program_id="JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4",
        mint=TOKEN,
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("49"),
        recipient="recipient",
        idempotency_key="intent-1",
    )
    prepared = PreparedTransaction(raw=b"test-only-transaction-bytes", payload=payload)
    approved = replace(payload, cluster="devnet")

    assert verify_prepared_transaction(prepared, approved) == "TRANSACTION_CLUSTER_MISMATCH"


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


def pipeline(venue: FakeVenue | None = None) -> tuple[ExecutionPipeline, FakeVenue, MemoryJournal]:
    venue = venue or FakeVenue()
    journal = MemoryJournal()
    return (
        ExecutionPipeline(
            venue=venue,
            sink=journal,
            limits=limits(),
            kill_switch=KillSwitch(read=lambda: False),
            timeout_seconds=0.2,
        ),
        venue,
        journal,
    )


@pytest.mark.asyncio
async def test_a_missing_quote_never_orders_or_journals() -> None:
    pipe, venue, journal = pipeline(FakeVenue(mode="no_quote"))

    result = await pipe.run(buy(), snapshot=snapshot())

    assert result.status == "rejected"
    assert result.reason == "NO_QUOTE"
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_an_idempotency_conflict_moves_no_second_fund() -> None:
    pipe, venue, journal = pipeline()

    first = await pipe.run(buy(), snapshot=snapshot())
    second = await pipe.run(buy(amount_usd=Decimal("200")), snapshot=snapshot())

    assert first.status == "filled"
    assert second.status == "rejected"
    assert second.reason == "IDEMPOTENCY_CONFLICT"
    assert venue.submit_calls == 1
    assert len(journal.groups) == 1


@pytest.mark.asyncio
async def test_a_stale_mark_refuses_an_entry() -> None:
    pipe, venue, journal = pipeline()

    result = await pipe.run(buy(), snapshot=replace(snapshot(), stale=True))

    assert result.reason == "SNAPSHOT_STALE"
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.testbench
@pytest.mark.asyncio
async def test_simulation_revert_on_a_fork_is_still_unbuilt() -> None:
    pytest.skip(
        "SIMULATION_FAILED is registered but no pipeline stage emits it on this build; "
        "LIVE-TRADE owns the simulate stage"
    )


@pytest.mark.testbench
@pytest.mark.asyncio
async def test_on_chain_balance_reconciliation_is_still_unbuilt() -> None:
    pytest.skip(
        "no adapter reads on-chain balances and no benchmark compares them with the "
        "ledger; LIVE-TRADE owns the adapter, AUDIT owns the reconciliation claim"
    )
