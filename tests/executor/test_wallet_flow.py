# SPDX-License-Identifier: AGPL-3.0-or-later
"""User-signed orders: the wallet signs bytes, the executor verifies and journals.

The wallet connector returns a signature, never a key. Tests use a test-only HMAC vector
and a recorded venue receipt; no wallet, keychain, RPC or funded address is involved. Every
refusal must happen before broadcast and before the journal sink sees a write.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import replace
from decimal import Decimal

import pytest

from ezchain_core import (
    ApprovedIntent,
    Order,
    Quote,
    RiskDecision,
    SourceRef,
    TransactionPayload,
    encode_transaction,
    utcnow,
)
from ezchain_core.execution import Fill
from ezchain_executor import (
    MemoryAttemptLog,
    MemoryJournal,
    UserSignedOrderFlow,
    WalletFlowRefused,
    WalletSignature,
)
from ezchain_executor.kill_switch import KillSwitch, KillSwitchActive

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"
WALLET = "Wallet11111111111111111111111111111111111111"
PROGRAM = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
# An obviously invalid test vector, not a key.
TEST_ONLY_WALLET_VECTOR = b"TEST_ONLY_KEY_wallet-flow-vector-0001"


def approved(**overrides: object) -> ApprovedIntent:
    values: dict[str, object] = {
        "chain": CHAIN,
        "cluster": "testnet",
        "mint": TOKEN,
        "side": "buy",
        "amount": Decimal("100"),
        "min_out": Decimal("49"),
        "recipient": WALLET,
        "program_id": PROGRAM,
        "idempotency_key": "wallet-flow-0001",
        "actor": "user-1",
    }
    values.update(overrides)
    return ApprovedIntent(**values)  # type: ignore[arg-type]


def order() -> Order:
    quote = Quote(
        chain=CHAIN,
        token_in="USD",
        token_out=TOKEN,
        side="buy",
        amount_in=Decimal("100"),
        amount_out=Decimal("50"),
        price=Decimal("2"),
        price_impact_pct=Decimal("0"),
        fee_usd=Decimal("0"),
        kind="paper_mark",
        route="test",
        source=SourceRef("test", None, utcnow()),
    )
    return Order(
        id="order-1",
        idempotency_key="wallet-flow-0001",
        chain=CHAIN,
        token_address=TOKEN,
        side="buy",
        amount_usd=Decimal("100"),
        quantity=Decimal("50"),
        quote=quote,
        risk_decision=RiskDecision(allowed=True, reasons=()),
        actor="user-1",
    )


class FakeAdapter:
    async def prepare(self, intent: ApprovedIntent) -> bytes:
        payload = TransactionPayload(
            cluster=intent.cluster,
            program_id=intent.program_id,
            mint=intent.mint,
            side=intent.side,
            amount=intent.amount,
            min_out=intent.min_out,
            recipient=intent.recipient,
            idempotency_key=intent.idempotency_key,
        )
        return encode_transaction(payload)


class FakeSimulation:
    def __init__(self, *, fail: str | None = None, error: Exception | None = None) -> None:
        self.fail = fail
        self.error = error
        self.calls = 0

    async def simulate(self, chain: str, raw: bytes) -> None:
        self.calls += 1
        if self.error is not None:
            raise self.error
        if self.fail is not None:
            raise WalletFlowRefused(self.fail)


class FakeBroadcast:
    def __init__(self, *, tx_hash: str = "test-signature-0001") -> None:
        self.tx_hash = tx_hash
        self.calls: list[tuple[str, bytes, bytes]] = []

    async def broadcast(self, chain: str, raw: bytes, signature: bytes) -> str:
        self.calls.append((chain, raw, signature))
        return self.tx_hash


class FakeVenueSubmit:
    def __init__(self, *, wrong_digest: bool = False) -> None:
        self.wrong_digest = wrong_digest
        self.calls = 0

    async def __call__(self, order: Order, signed: object) -> Fill:
        self.calls += 1
        digest = "wrong-digest" if self.wrong_digest else signed.payload_digest  # type: ignore[attr-defined]
        return Fill(
            order_id=order.id,
            side=order.side,
            quantity=order.quantity,
            price_usd=Decimal("2"),
            notional_usd=Decimal("100"),
            fee_usd=Decimal("0"),
            transaction_digest=digest,
        )


def wallet_signs(raw: bytes, intent: ApprovedIntent) -> WalletSignature:
    """The shape a wallet connector returns: bytes and a signature, no secret field."""
    digest = hashlib.sha256(raw).hexdigest()
    return WalletSignature(
        raw=raw,
        signature=hmac.new(TEST_ONLY_WALLET_VECTOR, raw, hashlib.sha256).digest(),
        payload_digest=digest,
        approval_digest=intent.digest,
    )


def flow(
    *,
    simulation: FakeSimulation | None = None,
    broadcast: FakeBroadcast | None = None,
    venue: FakeVenueSubmit | None = None,
    armed: bool = False,
    refusals: MemoryAttemptLog | None = None,
) -> tuple[UserSignedOrderFlow, FakeSimulation, FakeBroadcast, FakeVenueSubmit, MemoryJournal]:
    sim = simulation or FakeSimulation()
    bc = broadcast or FakeBroadcast()
    ven = venue or FakeVenueSubmit()
    sink = MemoryJournal()
    return (
        UserSignedOrderFlow(
            adapter=FakeAdapter(),
            simulation=sim,
            broadcast=bc,
            venue_submit=ven,
            sink=sink,
            kill_switch=KillSwitch(read=lambda: armed),
            refusals=refusals,
        ),
        sim,
        bc,
        ven,
        sink,
    )


@pytest.mark.asyncio
async def test_prepare_returns_the_exact_bytes_and_simulates_before_wallet() -> None:
    engine, sim, bc, ven, sink = flow()
    intent = approved()
    prepared = await engine.prepare(intent, CHAIN)
    assert prepared.raw and prepared.approved == intent
    assert prepared.payload_digest == hashlib.sha256(prepared.raw).hexdigest()
    assert prepared.approval_digest == intent.digest
    assert sim.calls == 1
    assert bc.calls == [] and ven.calls == 0 and len(sink) == 0


@pytest.mark.asyncio
async def test_complete_broadcasts_then_journals_from_the_venue_receipt() -> None:
    engine, _, bc, ven, sink = flow()
    intent = approved()
    prepared = await engine.prepare(intent, CHAIN)
    result = await engine.complete(prepared, wallet_signs(prepared.raw, intent), order())
    assert result.transaction_hash == "test-signature-0001"
    assert result.signed.raw == prepared.raw
    assert bc.calls and bc.calls[0][0] == CHAIN
    assert ven.calls == 1
    assert len(sink) == 1 and result.journal.fill.transaction_digest == prepared.payload_digest


@pytest.mark.asyncio
async def test_signature_over_other_bytes_refuses_before_broadcast_and_journal() -> None:
    engine, _, bc, ven, sink = flow()
    intent = approved()
    prepared = await engine.prepare(intent, CHAIN)
    forged = replace(wallet_signs(prepared.raw, intent), raw=b"other-bytes")
    with pytest.raises(WalletFlowRefused) as raised:
        await engine.complete(prepared, forged, order())
    assert raised.value.code == "TRANSACTION_DIGEST_MISMATCH"
    assert bc.calls == [] and ven.calls == 0 and len(sink) == 0


@pytest.mark.asyncio
async def test_a_changed_approval_refuses() -> None:
    engine, _, bc, ven, sink = flow()
    intent = approved()
    prepared = await engine.prepare(intent, CHAIN)
    forged = replace(
        wallet_signs(prepared.raw, intent), approval_digest=approved(mint="other-mint").digest
    )
    with pytest.raises(WalletFlowRefused) as raised:
        await engine.complete(prepared, forged, order())
    assert raised.value.code == "TRANSACTION_APPROVAL_MISMATCH"
    assert bc.calls == [] and len(sink) == 0


@pytest.mark.asyncio
async def test_failed_simulation_refuses_at_prepare() -> None:
    engine, _, bc, ven, sink = flow(simulation=FakeSimulation(fail="SIMULATION_FAILED"))
    with pytest.raises(WalletFlowRefused) as raised:
        await engine.prepare(approved(), CHAIN)
    assert raised.value.code == "SIMULATION_FAILED"
    assert bc.calls == [] and ven.calls == 0 and len(sink) == 0


@pytest.mark.asyncio
async def test_a_failed_simulation_is_recorded_in_the_refusal_log() -> None:
    """The refusal is evidence that survives the process, not only a raised exception."""
    log = MemoryAttemptLog()
    engine, _, bc, ven, sink = flow(
        simulation=FakeSimulation(fail="SIMULATION_FAILED"), refusals=log
    )
    intent = approved()

    with pytest.raises(WalletFlowRefused):
        await engine.prepare(intent, CHAIN)

    refusals = log.refusals(order_id=f"order:{intent.idempotency_key}")
    assert [row.reason for row in refusals] == ["SIMULATION_FAILED"]
    assert refusals[0].payload_fingerprint == intent.digest
    assert bc.calls == [] and ven.calls == 0 and len(sink) == 0


@pytest.mark.asyncio
async def test_a_simulation_refusal_with_a_blank_code_is_still_typed() -> None:
    """A ``code`` attribute that exists but is empty is no code: the refusal keeps one."""

    class Blank(RuntimeError):
        code = None

    log = MemoryAttemptLog()
    engine, _, _, _, _ = flow(simulation=FakeSimulation(error=Blank("no code")), refusals=log)

    with pytest.raises(WalletFlowRefused) as raised:
        await engine.prepare(approved(), CHAIN)

    assert raised.value.code == "SIMULATION_FAILED"
    assert [row.reason for row in log.refusals()] == ["SIMULATION_FAILED"]


@pytest.mark.asyncio
async def test_a_refusal_log_that_fails_is_reported_not_silent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Dropping the only evidence of a refusal must leave an operator a sign."""

    class BrokenLog(MemoryAttemptLog):
        def refuse(self, refusal: object) -> None:
            raise RuntimeError("the outbox is read-only")

    engine, _, _, _, _ = flow(
        simulation=FakeSimulation(fail="SIMULATION_FAILED"), refusals=BrokenLog()
    )

    with caplog.at_level(logging.WARNING, logger="ezchain_executor.wallet_flow"):
        with pytest.raises(WalletFlowRefused):
            await engine.prepare(approved(), CHAIN)

    assert "wallet-flow-0001" in caplog.text


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["prepare", "complete"])
async def test_armed_kill_switch_refuses_at_both_stages(stage: str) -> None:
    engine, _, bc, ven, sink = flow()
    intent = approved()
    if stage == "prepare":
        engine.kill_switch = replace(engine.kill_switch, read=lambda: True)
        with pytest.raises(KillSwitchActive):
            await engine.prepare(intent, CHAIN)
    else:
        prepared = await engine.prepare(intent, CHAIN)
        engine.kill_switch = replace(engine.kill_switch, read=lambda: True)
        with pytest.raises(KillSwitchActive):
            await engine.complete(prepared, wallet_signs(prepared.raw, intent), order())
    assert bc.calls == [] and ven.calls == 0 and len(sink) == 0


@pytest.mark.asyncio
async def test_receipt_without_the_signed_digest_is_never_journaled() -> None:
    engine, _, _, _, sink = flow(venue=FakeVenueSubmit(wrong_digest=True))
    intent = approved()
    prepared = await engine.prepare(intent, CHAIN)
    with pytest.raises(WalletFlowRefused) as raised:
        await engine.complete(prepared, wallet_signs(prepared.raw, intent), order())
    assert raised.value.code == "TRANSACTION_DIGEST_MISMATCH"
    assert len(sink) == 0


def test_wallet_signature_carries_no_key_field() -> None:
    assert set(WalletSignature.__dataclass_fields__) == {
        "raw",
        "signature",
        "payload_digest",
        "approval_digest",
    }


@pytest.mark.asyncio
async def test_two_identical_completions_book_one_journal_group() -> None:
    """A replay of the same prepared bytes and signature is one fill, not two."""
    engine, _, bc, ven, sink = flow()
    intent = approved()
    prepared = await engine.prepare(intent, CHAIN)
    signature = wallet_signs(prepared.raw, intent)
    first = await engine.complete(prepared, signature, order())
    second = await engine.complete(prepared, signature, order())
    assert first.replayed is False and second.replayed is True
    # The retry is answered from the booking: neither the chain nor the venue is reached.
    assert bc.calls == [(CHAIN, prepared.raw, signature.signature)]
    assert ven.calls == 1
    assert sink.groups == ("fill:order-1",)


@pytest.mark.asyncio
async def test_a_second_different_signature_for_one_order_is_refused_not_replayed() -> None:
    """A different signature is a different transaction; reporting it a replay drops a fill."""
    engine, _, bc, ven, sink = flow()
    intent = approved()
    prepared = await engine.prepare(intent, CHAIN)
    first = await engine.complete(prepared, wallet_signs(prepared.raw, intent), order())
    assert first.replayed is False

    # A second, distinct signature over the same bytes stands in for a second transaction.
    other = replace(
        wallet_signs(prepared.raw, intent),
        signature=b"TEST_ONLY_other-signature-0002",
    )
    with pytest.raises(WalletFlowRefused) as raised:
        await engine.complete(prepared, other, order())
    assert raised.value.code == "IDEMPOTENCY_CONFLICT"
    assert len(bc.calls) == 1 and ven.calls == 1
    assert sink.groups == ("fill:order-1",)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        (
            {"token_address": "OtherMint111111111111111111111111111111111111"},
            "TRANSACTION_MINT_MISMATCH",
        ),
        ({"chain": "base"}, "TRANSACTION_CHAIN_MISMATCH"),
        ({"idempotency_key": "other-key-0002"}, "TRANSACTION_IDEMPOTENCY_MISMATCH"),
        ({"side": "sell"}, "TRANSACTION_SIDE_MISMATCH"),
        ({"actor": "user-2"}, "CUSTODY_OWNER_MISMATCH"),
    ],
)
async def test_an_order_that_does_not_name_the_approval_refuses_before_broadcast(
    overrides: dict[str, object], expected: str
) -> None:
    engine, _, bc, ven, sink = flow()
    intent = approved()
    prepared = await engine.prepare(intent, CHAIN)
    with pytest.raises(WalletFlowRefused) as raised:
        await engine.complete(
            prepared, wallet_signs(prepared.raw, intent), replace(order(), **overrides)
        )
    assert raised.value.code == expected
    assert bc.calls == [] and ven.calls == 0 and len(sink) == 0


def shared_flow(
    sink: MemoryJournal, broadcast: FakeBroadcast, venue: FakeVenueSubmit
) -> UserSignedOrderFlow:
    """A fresh flow over an existing sink, as a restarted process would build it."""
    return UserSignedOrderFlow(
        adapter=FakeAdapter(),
        simulation=FakeSimulation(),
        broadcast=broadcast,
        venue_submit=venue,
        sink=sink,
        kill_switch=KillSwitch(read=lambda: False),
    )


@pytest.mark.asyncio
async def test_a_second_flow_over_the_same_sink_does_not_book_the_group_twice() -> None:
    """The sink is the durable record; a new process must consult it before appending.

    The in-process booking is gone after a restart, so the replay guard alone cannot see
    the first fill. The sink's own group check is the backstop that survives a crash and a
    second worker: without it the same order books ``fill:order-1`` twice and spends twice.
    A process that cannot name the answer of the booking it inherits refuses as a conflict,
    which is the fail-closed reading: the ledger already holds this order once.
    """
    sink, bc, ven = MemoryJournal(), FakeBroadcast(), FakeVenueSubmit()
    intent = approved()
    first = shared_flow(sink, bc, ven)
    prepared = await first.prepare(intent, CHAIN)
    at_first = await first.complete(prepared, wallet_signs(prepared.raw, intent), order())
    assert at_first.replayed is False

    # A restart: a new flow over the same durable sink, which re-prepares and re-submits.
    second = shared_flow(sink, bc, ven)
    prepared_again = await second.prepare(intent, CHAIN)
    with pytest.raises(WalletFlowRefused) as raised:
        await second.complete(prepared_again, wallet_signs(prepared_again.raw, intent), order())

    assert raised.value.code == "IDEMPOTENCY_CONFLICT"
    assert sink.groups == ("fill:order-1",)
    assert ven.calls == 1
    assert len(bc.calls) == 1


@pytest.mark.asyncio
async def test_the_replayed_object_carries_the_first_transaction_hash() -> None:
    """A same-answer retry echoes the booking, never the caller's newly offered hash."""
    engine, _, _, _, sink = flow()
    intent = approved()
    prepared = await engine.prepare(intent, CHAIN)
    first = await engine.complete(prepared, wallet_signs(prepared.raw, intent), order())
    replay = await engine.complete(prepared, wallet_signs(prepared.raw, intent), order())

    assert replay.replayed is True
    assert first.transaction_hash == "test-signature-0001"
    assert replay.transaction_hash == first.transaction_hash
    assert len(sink) == 1
