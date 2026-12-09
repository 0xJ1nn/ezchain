# SPDX-License-Identifier: AGPL-3.0-or-later
"""A rehearsal of the live path with fakes: build, bind, simulate, and reconcile.

The venue adapter is the real registry adapter for one chain and the decoder is that
chain's own; the simulation transport and the venue receipt are recorded fakes. No key,
wallet, RPC or funded address is involved. The rehearsal is the evidence record in
``docs/evidence/live-rehearsal``; it proves the seam between the pieces, not that a venue
would fill.
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest

from ezchain_adapters.chains import (
    SimulationError,
    UnsupportedChainTransaction,
    simulator_for,
    support_for,
    venue_adapter,
)
from ezchain_core import (
    ApprovedIntent,
    Fill,
    utcnow,
)
from ezchain_core.reason_codes import SIMULATION_FAILED, TRANSACTION_BUILD_FAILED
from ezchain_core.trust import Intent, decode_and_bind
from ezchain_executor import (
    BroadcastAttempt,
    FileAttemptLog,
    MemoryJournal,
    Reconciler,
    VenueTxStatus,
)

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"
WALLET = "Wallet11111111111111111111111111111111111111"
PROGRAM = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"


def approved(**overrides: object) -> ApprovedIntent:
    values: dict[str, object] = {
        "chain": CHAIN,
        "cluster": "devnet",
        "mint": TOKEN,
        "side": "buy",
        "amount": Decimal("100"),
        "min_out": Decimal("49"),
        "recipient": WALLET,
        "program_id": PROGRAM,
        "idempotency_key": "live-rehearsal-0001",
        "actor": "user-1",
    }
    values.update(overrides)
    return ApprovedIntent(**values)  # type: ignore[arg-type]


def trust_intent(intent: ApprovedIntent) -> Intent:
    return Intent.from_mapping(
        {
            "chain": intent.chain,
            "cluster": intent.cluster,
            "mint": intent.mint,
            "side": intent.side,
            "amount": intent.amount,
            "minimum_output": intent.min_out,
            "recipient": intent.recipient,
            "program_id": intent.program_id,
            "idempotency_key": intent.idempotency_key,
        }
    )


class RecordedSimulationTransport:
    """A recorded chain answer; no network and no key material."""

    def __init__(self, response: dict[str, Any]) -> None:
        self.response = response
        self.calls: list[tuple[str, bytes]] = []

    async def simulate(self, chain: str, raw: bytes) -> dict[str, Any]:
        self.calls.append((chain, raw))
        return self.response


@pytest.mark.asyncio
async def test_the_venue_adapter_builds_bytes_the_chain_decoder_binds_and_simulates() -> None:
    """Adapter -> the chain's own decoder -> the trust binding -> simulation."""
    intent = approved()
    adapter = venue_adapter(CHAIN)
    raw = await adapter.prepare(intent)
    support = support_for(CHAIN)
    assert support is not None
    assert decode_and_bind(trust_intent(intent), fields=support.decoder(raw))

    transport = RecordedSimulationTransport({"ok": True, "chain": CHAIN, "diagnostics": ["ok"]})
    simulator = simulator_for(CHAIN, transport)
    assert simulator is not None
    result = await simulator.simulate(intent, raw)
    assert result.chain == CHAIN
    assert result.approved_digest == intent.digest
    assert transport.calls == [(CHAIN, raw)]


@pytest.mark.asyncio
async def test_the_rehearsed_simulation_refuses_a_recorded_revert() -> None:
    intent = approved()
    raw = await venue_adapter(CHAIN).prepare(intent)
    simulator = simulator_for(CHAIN, RecordedSimulationTransport({"ok": False, "error": "revert"}))
    assert simulator is not None
    with pytest.raises(SimulationError) as raised:
        await simulator.simulate(intent, raw)
    assert raised.value.code == SIMULATION_FAILED


@pytest.mark.asyncio
async def test_the_venue_adapter_refuses_a_chain_no_reviewed_builder_covers() -> None:
    adapter = venue_adapter("not-a-registered-chain")
    with pytest.raises(UnsupportedChainTransaction) as raised:
        await adapter.prepare(approved(chain="not-a-registered-chain"))
    assert raised.value.code == TRANSACTION_BUILD_FAILED


@pytest.mark.asyncio
async def test_the_venue_adapter_refuses_an_approval_for_another_chain() -> None:
    adapter = venue_adapter(CHAIN)
    with pytest.raises(UnsupportedChainTransaction) as raised:
        await adapter.prepare(approved(chain="ethereum"))
    assert raised.value.code == TRANSACTION_BUILD_FAILED


class RecordedStatusVenue:
    """The venue's answer for one crashed claim; the fill is the receipt it would return."""

    def __init__(self, fill: Fill) -> None:
        self.fill = fill
        self.calls = 0

    async def transaction_status(
        self, *, order_id: str, transaction_digest: str | None
    ) -> VenueTxStatus:
        self.calls += 1
        return VenueTxStatus(state="filled", fill=self.fill)


@pytest.mark.asyncio
async def test_reconciliation_rehearses_a_crashed_claim_exactly_once(tmp_path: Any) -> None:
    """A claim written before a crash is booked once from the venue's receipt, then inert."""
    attempts = FileAttemptLog(tmp_path / "outbox.jsonl")
    attempts.append(
        BroadcastAttempt(
            id="order-rehearsal-1",
            group_id="fill:order-rehearsal-1",
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            avg_cost_usd=Decimal("2"),
            position_cost_usd=Decimal("100"),
            transaction_digest="a" * 64,
            created_at=utcnow() - timedelta(minutes=5),
            wallet=WALLET,
        )
    )
    fill = Fill(
        order_id="order-rehearsal-1",
        side="buy",
        quantity=Decimal("50"),
        price_usd=Decimal("2"),
        notional_usd=Decimal("100"),
        fee_usd=Decimal("0"),
        transaction_digest="a" * 64,
    )
    venue = RecordedStatusVenue(fill)
    journal = MemoryJournal()
    reconciler = Reconciler(
        attempts=attempts, sink=journal, venue=venue, mode="live", min_age_seconds=60
    )

    first = await reconciler.run()
    assert [row.outcome for row in first] == ["journaled"]
    assert journal.groups == ("fill:order-rehearsal-1",)
    second = await reconciler.run()
    assert second == ()
    assert venue.calls == 1
