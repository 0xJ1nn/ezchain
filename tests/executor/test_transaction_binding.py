# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is signed is exactly what was approved.

The venue adapter receives an immutable :class:`ApprovedIntent` and returns bytes; those
bytes are decoded and compared with the approval before the executor's key is touched. A
swapped mint, an inflated amount, a changed recipient, a foreign program, another cluster,
the wrong side, a lowered output floor or a replaced idempotency key each refuse with its
own code and no signature. The signed payload's digest then travels through submission and
must come back on the receipt, or confirmation books nothing.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import inspect
import tempfile
import time
from dataclasses import FrozenInstanceError, dataclass, field, replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from ezchain_core import (
    BINDING_REASONS,
    CUSTODY_HARDWARE,
    CUSTODY_OWNER_MISMATCH,
    MAX_SIGNATURE_BYTES,
    SIGNING_BOUNDARY_REQUIRED,
    TRANSACTION_AMOUNT_MISMATCH,
    TRANSACTION_APPROVAL_MISMATCH,
    TRANSACTION_BUILD_FAILED,
    TRANSACTION_CLUSTER_MISMATCH,
    TRANSACTION_DIGEST_MISMATCH,
    TRANSACTION_IDEMPOTENCY_MISMATCH,
    TRANSACTION_MIN_OUT_MISMATCH,
    TRANSACTION_MINT_MISMATCH,
    TRANSACTION_PROGRAM_MISMATCH,
    TRANSACTION_RECIPIENT_MISMATCH,
    TRANSACTION_SIDE_MISMATCH,
    TRANSACTION_SIGN_FAILED,
    TRANSACTION_UNDECODABLE,
    TRANSACTION_UNSIGNED,
    VAULT_APPROVAL_DENIED,
    VAULT_BOUNDARY_REQUIRED,
    VAULT_SIGN_FAILED,
    VAULT_UNREACHABLE,
    ApprovedIntent,
    Intent,
    KeyHandle,
    LiveDayUsage,
    LiveSpendLimits,
    PairInfo,
    PositionState,
    PreparedTransaction,
    RiskLimits,
    SignedTransaction,
    SourceRef,
    TokenSnapshot,
    TransactionPayload,
    decode_transaction,
    encode_transaction,
    utcnow,
    verify_prepared_transaction,
)
from ezchain_executor import (
    DeviceApproval,
    DeviceDeclined,
    DeviceSignature,
    DeviceSigner,
    DeviceUnreachable,
    ExecutionPipeline,
    FakeVenue,
    FileAttemptLog,
    HardwareSignerVault,
    HttpDeviceChannel,
    LocalTransactionSigner,
    MemoryAttemptLog,
    MemoryJournal,
    SignerSignature,
    SigningBoundary,
    VaultTransactionSigner,
)
from ezchain_executor.kill_switch import KillSwitch

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"
OTHER_TOKEN = "Mint2222222222222222222222222222222222222222"
WALLET = "Wallet11111111111111111111111111111111111111"
OTHER_WALLET = "Wallet22222222222222222222222222222222222222"
PROGRAM = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
OTHER_PROGRAM = "Foreign1111111111111111111111111111111111111"
CLUSTER = "devnet"

# A deterministic test vector. It is not a wallet, a seed or a deployed key.
TEST_ONLY_KEY_SOLANA = b"ezchain-test-only-signing-key-vector-0001"


@dataclass
class SignatureCounter:
    """Counts signatures so a refusal can prove the key was never touched."""

    key: bytes = TEST_ONLY_KEY_SOLANA
    calls: int = 0

    def sign(self, payload: bytes) -> bytes:
        self.calls += 1
        return hmac.new(self.key, payload, hashlib.sha256).digest()


@dataclass
class RaisingKeyRing:
    def sign(self, payload: bytes) -> bytes:
        raise RuntimeError("vault locked")


@dataclass
class EmptyKeyRing:
    def sign(self, payload: bytes) -> bytes:
        return b""


@dataclass
class TamperingVenue(FakeVenue):
    """Builds the approved payload, then changes one field like a hostile venue would."""

    changes: dict[str, object] = field(default_factory=dict)

    async def prepare(self, approved: ApprovedIntent) -> bytes:
        self.prepare_calls += 1
        self.prepared.append(approved)
        return encode_transaction(replace(self.payload_for(approved), **self.changes))


@dataclass
class GarbageVenue(FakeVenue):
    async def prepare(self, approved: ApprovedIntent) -> bytes:
        self.prepare_calls += 1
        self.prepared.append(approved)
        return b"not a transaction"


@dataclass
class BrokenBuilderVenue(FakeVenue):
    async def prepare(self, approved: ApprovedIntent) -> bytes:
        self.prepare_calls += 1
        raise RuntimeError("builder unavailable")


@dataclass
class UncheckedSigner:
    """A conforming signer that verifies nothing: it signs whatever it is handed.

    The binding must not depend on this class being well behaved. Whatever the signer does,
    the pipeline refused the transaction the venue prepared before this was ever called.
    """

    key: bytes = TEST_ONLY_KEY_SOLANA
    calls: int = 0

    def sign(self, prepared: PreparedTransaction, approved: ApprovedIntent) -> SignedTransaction:
        self.calls += 1
        return SignedTransaction(
            raw=prepared.raw,
            signature=hmac.new(self.key, prepared.raw, hashlib.sha256).digest(),
            approved=approved,
            payload_digest=prepared.payload_digest,
        )


@dataclass
class ForeignApprovalSigner(UncheckedSigner):
    """Signs the verified bytes but attaches an approval nobody approved."""

    def sign(self, prepared: PreparedTransaction, approved: ApprovedIntent) -> SignedTransaction:
        self.calls += 1
        foreign = replace(approved, amount=approved.amount + Decimal("1"))
        return SignedTransaction(
            raw=prepared.raw,
            signature=hmac.new(self.key, prepared.raw, hashlib.sha256).digest(),
            approved=foreign,
            payload_digest=prepared.payload_digest,
        )


@dataclass
class SwappedBytesSigner(UncheckedSigner):
    """Signs bytes the pipeline never decoded, with a digest that covers those bytes."""

    def sign(self, prepared: PreparedTransaction, approved: ApprovedIntent) -> SignedTransaction:
        self.calls += 1
        foreign = encode_transaction(
            replace(
                TransactionPayload(
                    cluster=approved.cluster,
                    program_id=approved.program_id,
                    mint=approved.mint,
                    side=approved.side,
                    amount=approved.amount,
                    min_out=approved.min_out,
                    recipient=approved.recipient,
                    idempotency_key=approved.idempotency_key,
                ),
                recipient=OTHER_WALLET,
            )
        )
        return SignedTransaction(
            raw=foreign,
            signature=hmac.new(self.key, foreign, hashlib.sha256).digest(),
            approved=approved,
            payload_digest=hashlib.sha256(foreign).hexdigest(),
        )


@dataclass
class SwappedReceiptVenue(FakeVenue):
    """Echoes a different payload digest than the one that was signed."""

    digest: str = "0" * 64

    async def submit(self, order, signed=None):  # type: ignore[no-untyped-def]
        fill = await super().submit(order, signed)
        return replace(fill, transaction_digest=self.digest)


@dataclass
class DigestlessReceiptVenue(FakeVenue):
    async def submit(self, order, signed=None):  # type: ignore[no-untyped-def]
        fill = await super().submit(order, signed)
        return replace(fill, transaction_digest=None)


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


def make_snapshot() -> TokenSnapshot:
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
        source=SourceRef("dexscreener", None, observed - timedelta(seconds=1)),
        stale=False,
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


def boundary(
    venue: FakeVenue,
    keyring: object = None,
    *,
    cluster: str = CLUSTER,
    recipient: str = WALLET,
    program_id: str = PROGRAM,
    signer: object = None,
) -> SigningBoundary:
    return SigningBoundary(
        cluster=cluster,
        recipient=recipient,
        program_id=program_id,
        adapter=venue,
        signer=signer or LocalTransactionSigner(keyring or SignatureCounter()),  # type: ignore[arg-type]
    )


def _test_live_limits() -> LiveSpendLimits:
    from ezchain_core import to_minor_units

    return LiveSpendLimits(
        max_order_minor=to_minor_units(Decimal("1000")),
        max_daily_notional_minor=to_minor_units(Decimal("1000000")),
        max_daily_loss_minor=to_minor_units(Decimal("1000000")),
        enabled_chains=frozenset({CHAIN}),
    )


class _PassingSimulation:
    """The simulation stage a live pipeline requires; it always succeeds."""

    async def simulate(self, approved: object, raw: bytes) -> object:
        return object()


def pipeline(
    venue: FakeVenue,
    signing: SigningBoundary | None = None,
    journal: MemoryJournal | None = None,
    *,
    mode: str = "paper",
) -> tuple[ExecutionPipeline, MemoryJournal]:
    journal = journal or MemoryJournal()
    live = mode == "live"
    return (
        ExecutionPipeline(
            venue=venue,
            sink=journal,
            limits=limits(),
            kill_switch=KillSwitch(read=lambda: False),
            timeout_seconds=0.2,
            signing=signing,
            mode=mode,  # type: ignore[arg-type]
            simulation=_PassingSimulation() if live else None,
            # A non-paper pipeline refuses the in-memory outbox (#658): live runs get a durable one.
            attempts=MemoryAttemptLog()
            if mode == "paper"
            else FileAttemptLog(
                Path(tempfile.mkdtemp(prefix="ezchain-outbox-")) / "attempts.jsonl"
            ),
            # A live pipeline needs a budget and a readable usage; these tests are about
            # signing, so the budget is wide enough not to interfere.
            live_limits=_test_live_limits() if live else None,
            live_usage=(lambda intent: LiveDayUsage()) if live else None,
        ),
        journal,
    )


# --- The approval is the only source of truth --------------------------------


@pytest.mark.asyncio
async def test_the_adapter_receives_an_immutable_approved_intent() -> None:
    venue = FakeVenue()
    pipe, journal = pipeline(venue, boundary(venue))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "filled"
    assert venue.prepare_calls == 1
    approved = venue.prepared[0]
    assert isinstance(approved, ApprovedIntent)
    # Nothing to reach a second source of truth through: no order, no quote, no intent.
    assert not hasattr(approved, "order")
    assert not hasattr(approved, "quote")
    with pytest.raises(FrozenInstanceError):
        approved.amount = Decimal("1")  # type: ignore[misc]
    assert len(journal.groups) == 1


def test_the_adapter_can_only_be_handed_the_approval() -> None:
    parameters = list(inspect.signature(FakeVenue.prepare).parameters)
    assert parameters == ["self", "approved"]


@pytest.mark.asyncio
async def test_the_signed_payload_digest_is_carried_to_confirmation() -> None:
    keyring = SignatureCounter()
    venue = FakeVenue()
    pipe, journal = pipeline(venue, boundary(venue, keyring))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "filled"
    assert result.order is not None and result.fill is not None
    signed = venue.signed[0]
    # The approval digest covers the approved fields; the payload digest covers the bytes.
    assert signed.approval_digest == venue.prepared[0].digest
    assert signed.payload_digest == hashlib.sha256(signed.raw).hexdigest()
    assert result.fill.transaction_digest == signed.payload_digest
    assert result.fill.receipt["transaction_digest"] == signed.payload_digest
    assert len(journal.groups) == 1


@pytest.mark.asyncio
async def test_a_sell_binds_the_token_amount_and_the_usd_floor() -> None:
    venue = FakeVenue()
    pipe, _ = pipeline(venue, boundary(venue))
    result = await pipe.run(sell(), snapshot=make_snapshot(), position=position("10", "20"))

    assert result.status == "filled"
    approved = venue.prepared[0]
    assert approved.side == "sell"
    assert approved.amount == Decimal("10")
    assert approved.min_out == Decimal("20")


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"mint": OTHER_TOKEN}, TRANSACTION_MINT_MISMATCH),
        ({"amount": Decimal("101")}, TRANSACTION_AMOUNT_MISMATCH),
        ({"recipient": OTHER_WALLET}, TRANSACTION_RECIPIENT_MISMATCH),
        ({"program_id": OTHER_PROGRAM}, TRANSACTION_PROGRAM_MISMATCH),
        ({"cluster": "mainnet-beta"}, TRANSACTION_CLUSTER_MISMATCH),
        ({"side": "sell"}, TRANSACTION_SIDE_MISMATCH),
        ({"min_out": Decimal("1")}, TRANSACTION_MIN_OUT_MISMATCH),
        ({"idempotency_key": "another-key"}, TRANSACTION_IDEMPOTENCY_MISMATCH),
    ],
)
@pytest.mark.asyncio
async def test_a_changed_field_refuses_before_signing(change: dict[str, object], code: str) -> None:
    keyring = SignatureCounter()
    venue = TamperingVenue(changes=change)
    pipe, journal = pipeline(venue, boundary(venue, keyring))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == code
    assert keyring.calls == 0, "a mismatch must not reach the key ring"
    assert venue.submit_calls == 0
    assert result.fill is None
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_an_undecodable_transaction_produces_no_signature() -> None:
    keyring = SignatureCounter()
    venue = GarbageVenue()
    pipe, journal = pipeline(venue, boundary(venue, keyring))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == TRANSACTION_UNDECODABLE
    assert keyring.calls == 0
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_failed_build_refuses_before_signing() -> None:
    keyring = SignatureCounter()
    venue = BrokenBuilderVenue()
    pipe, journal = pipeline(venue, boundary(venue, keyring))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == TRANSACTION_BUILD_FAILED
    assert keyring.calls == 0
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_locked_vault_refuses_without_journal() -> None:
    venue = FakeVenue()
    pipe, journal = pipeline(venue, boundary(venue, RaisingKeyRing()))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == TRANSACTION_SIGN_FAILED
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_an_empty_signature_refuses_without_journal() -> None:
    venue = FakeVenue()
    pipe, journal = pipeline(venue, boundary(venue, EmptyKeyRing()))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == TRANSACTION_UNSIGNED
    assert venue.submit_calls == 0
    assert journal.groups == ()


# --- Confirmation ------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_receipt_with_a_different_digest_is_not_journaled() -> None:
    venue = SwappedReceiptVenue()
    pipe, journal = pipeline(venue, boundary(venue))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == TRANSACTION_DIGEST_MISMATCH
    assert result.fill is not None, "the receipt is kept for the audit trail"
    assert result.journal is None
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_receipt_without_a_digest_is_not_journaled() -> None:
    venue = DigestlessReceiptVenue()
    pipe, journal = pipeline(venue, boundary(venue))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == TRANSACTION_DIGEST_MISMATCH
    assert journal.groups == ()


@pytest.mark.parametrize(
    "change",
    [
        {"mint": OTHER_TOKEN},
        {"amount": Decimal("101")},
        {"recipient": OTHER_WALLET},
        {"program_id": OTHER_PROGRAM},
        {"cluster": "mainnet-beta"},
        {"side": "sell"},
        {"min_out": Decimal("1")},
        {"idempotency_key": "another-key"},
    ],
)
@pytest.mark.asyncio
async def test_a_signer_that_skips_verification_cannot_disarm_the_binding(
    change: dict[str, object],
) -> None:
    """The pipeline verifies the decode itself, so a permissive signer changes nothing."""
    signer = UncheckedSigner()
    venue = TamperingVenue(changes=change)
    pipe, journal = pipeline(venue, boundary(venue, signer=signer))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason in BINDING_REASONS
    assert signer.calls == 0, "the pipeline must refuse before handing the bytes to any signer"
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_signer_that_attaches_a_different_approval_refuses() -> None:
    signer = ForeignApprovalSigner()
    venue = FakeVenue()
    pipe, journal = pipeline(venue, boundary(venue, signer=signer))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == TRANSACTION_APPROVAL_MISMATCH
    assert signer.calls == 1
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_signer_that_swaps_the_verified_bytes_refuses() -> None:
    signer = SwappedBytesSigner()
    venue = FakeVenue()
    pipe, journal = pipeline(venue, boundary(venue, signer=signer))
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == TRANSACTION_DIGEST_MISMATCH
    assert signer.calls == 1
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_live_pipeline_without_a_signing_boundary_refuses_before_broadcast() -> None:
    venue = FakeVenue()
    pipe, journal = pipeline(venue, mode="live")
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == SIGNING_BOUNDARY_REQUIRED
    assert result.fill is None
    assert venue.submit_calls == 0, "an unsigned live submit must never reach the venue"
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_paper_pipeline_without_signing_still_submits_unsigned() -> None:
    venue = FakeVenue()
    pipe, journal = pipeline(venue)
    result = await pipe.run(buy(), snapshot=make_snapshot())

    assert result.status == "filled"
    assert result.fill is not None
    assert result.fill.transaction_digest is None
    assert venue.signed == []
    assert len(journal.groups) == 1


# --- Core binding ------------------------------------------------------------


def test_the_approval_digest_changes_with_every_bound_field() -> None:
    approved = ApprovedIntent(
        chain=CHAIN,
        cluster=CLUSTER,
        mint=TOKEN,
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("50"),
        recipient=WALLET,
        program_id=PROGRAM,
        idempotency_key="intent-1",
    )
    changes = [
        {"chain": "other-chain"},
        {"cluster": "mainnet-beta"},
        {"mint": OTHER_TOKEN},
        {"side": "sell"},
        {"amount": Decimal("101")},
        {"min_out": Decimal("49")},
        {"recipient": OTHER_WALLET},
        {"program_id": OTHER_PROGRAM},
        {"idempotency_key": "another-key"},
    ]
    digests = {approved.digest}
    for change in changes:
        digests.add(replace(approved, **change).digest)
    assert len(digests) == len(changes) + 1


def test_the_same_amount_spelled_differently_is_the_same_approval() -> None:
    approved = ApprovedIntent(
        chain=CHAIN,
        cluster=CLUSTER,
        mint=TOKEN,
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("50"),
        recipient=WALLET,
        program_id=PROGRAM,
        idempotency_key="intent-1",
    )
    prepared = decode_transaction(
        encode_transaction(
            TransactionPayload(
                cluster=CLUSTER,
                program_id=PROGRAM,
                mint=TOKEN,
                side="buy",
                amount=Decimal("100.00"),
                min_out=Decimal("50.0"),
                recipient=WALLET,
                idempotency_key="intent-1",
            )
        )
    )
    assert verify_prepared_transaction(prepared, approved) is None


# --- The signer on the owner's device ---------------------------------------

DEVICE_KEY = b"ezchain-test-only-device-key-vector-0001"
DEVICE_FINGERPRINT = hashlib.sha256(b"device-public-key-vector").hexdigest()
OWNER = "user-1"


def device_handle(
    *, custody: str = CUSTODY_HARDWARE, chain: str = CHAIN, owner: str = OWNER
) -> KeyHandle:
    return KeyHandle(
        handle_id="handle-device-1",
        owner=owner,
        custody=custody,  # type: ignore[arg-type]
        chain=chain,
        address=WALLET,
        fingerprint=DEVICE_FINGERPRINT,
    )


@dataclass
class RecordingDevice:
    """A device double: records the request, signs the bytes it was shown.

    ``signature_of`` lets a test make the device sign different bytes; ``answer_for``
    makes it answer for another key. Neither is a behaviour of a real device — both are
    what a malicious or confused relay could do, and the signer must refuse them.
    """

    calls: list[DeviceApproval] = field(default_factory=list)
    decline: bool = False
    unreachable: bool = False
    signature_of: bytes | None = None
    fingerprint: str = DEVICE_FINGERPRINT

    def request_approval(self, approval: DeviceApproval) -> DeviceSignature:
        self.calls.append(approval)
        if self.unreachable:
            raise DeviceUnreachable("no answer")
        if self.decline:
            raise DeviceDeclined("declined")
        payload = approval.payload if self.signature_of is None else self.signature_of
        return DeviceSignature(
            signature=hmac.new(DEVICE_KEY, payload, hashlib.sha256).digest(),
            fingerprint=self.fingerprint,
            approval_digest=approval.approval_digest,
            payload_digest=hashlib.sha256(payload).hexdigest(),
        )


@dataclass
class FixedSignerTransport:
    """The local-vault half of the seam, so the two custody paths can be compared."""

    calls: int = 0

    def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
        self.calls += 1
        return SignerSignature(
            signature=hmac.new(DEVICE_KEY, payload, hashlib.sha256).digest(),
            fingerprint=DEVICE_FINGERPRINT,
        )


def live_pipeline(venue: FakeVenue, signer: object) -> tuple[ExecutionPipeline, MemoryJournal]:
    return pipeline(venue, boundary(venue, signer=signer), mode="live")


@pytest.mark.asyncio
async def test_the_device_signs_the_approved_payload_and_returns_only_a_signature() -> None:
    device = RecordingDevice()
    venue = FakeVenue()
    pipe, journal = live_pipeline(venue, DeviceSigner(device_handle(), device))
    result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())

    assert result.status == "filled"
    assert len(device.calls) == 1
    request = device.calls[0]
    # The device was shown the immutable approval, not the order or the quote.
    assert request.approval_digest == venue.prepared[0].digest
    assert request.payload_digest == hashlib.sha256(request.payload).hexdigest()
    assert request.chain == CHAIN and request.idempotency_key == "intent-1"
    # The wire form carries no key, seed, passphrase or signature-shaped field.
    wire = request.to_dict()
    assert set(wire) == set(
        (
            "handle_id",
            "chain",
            "cluster",
            "mint",
            "side",
            "amount",
            "min_out",
            "recipient",
            "program_id",
            "idempotency_key",
            "approval_digest",
            "payload_digest",
            "payload",
        )
    )
    assert not any("key" in name and name != "idempotency_key" for name in wire)
    assert journal.groups and result.fill is not None
    assert result.fill.transaction_digest == request.payload_digest


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"mint": OTHER_TOKEN}, TRANSACTION_MINT_MISMATCH),
        ({"amount": Decimal("101")}, TRANSACTION_AMOUNT_MISMATCH),
        ({"recipient": OTHER_WALLET}, TRANSACTION_RECIPIENT_MISMATCH),
        ({"cluster": "mainnet-beta"}, TRANSACTION_CLUSTER_MISMATCH),
        ({"side": "sell"}, TRANSACTION_SIDE_MISMATCH),
        ({"min_out": Decimal("1")}, TRANSACTION_MIN_OUT_MISMATCH),
        ({"idempotency_key": "another-key"}, TRANSACTION_IDEMPOTENCY_MISMATCH),
    ],
)
@pytest.mark.asyncio
async def test_a_changed_field_refuses_before_the_device_is_asked(
    change: dict[str, object], code: str
) -> None:
    device = RecordingDevice()
    venue = TamperingVenue(changes=change)
    pipe, journal = live_pipeline(venue, DeviceSigner(device_handle(), device))
    result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == code
    assert device.calls == [], "the device must never see an approval the bytes do not match"
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_declined_device_leaves_no_broadcast_and_no_ledger_row() -> None:
    device = RecordingDevice(decline=True)
    venue = FakeVenue()
    pipe, journal = live_pipeline(venue, DeviceSigner(device_handle(), device))
    result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == VAULT_APPROVAL_DENIED
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_an_unreachable_device_leaves_no_broadcast_and_no_ledger_row() -> None:
    device = RecordingDevice(unreachable=True)
    venue = FakeVenue()
    pipe, journal = live_pipeline(venue, DeviceSigner(device_handle(), device))
    result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == VAULT_UNREACHABLE
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_device_answering_for_another_key_refuses() -> None:
    device = RecordingDevice(fingerprint=hashlib.sha256(b"another-key").hexdigest())
    venue = FakeVenue()
    pipe, journal = live_pipeline(venue, DeviceSigner(device_handle(), device))
    result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == VAULT_SIGN_FAILED
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_device_that_signs_other_bytes_refuses() -> None:
    device = RecordingDevice(signature_of=b"different bytes")
    venue = FakeVenue()
    pipe, journal = live_pipeline(venue, DeviceSigner(device_handle(), device))
    result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == TRANSACTION_DIGEST_MISMATCH
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_device_signer_for_another_principal_refuses_before_the_device() -> None:
    device = RecordingDevice()
    venue = FakeVenue()
    pipe, _ = live_pipeline(venue, DeviceSigner(device_handle(owner="someone-else"), device))
    result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == CUSTODY_OWNER_MISMATCH
    assert device.calls == []


@pytest.mark.asyncio
async def test_a_watch_only_handle_never_reaches_the_device() -> None:
    device = RecordingDevice()
    venue = FakeVenue()
    pipe, _ = live_pipeline(venue, DeviceSigner(device_handle(custody="watch"), device))
    result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == VAULT_BOUNDARY_REQUIRED
    assert device.calls == []


@pytest.mark.asyncio
async def test_the_device_path_writes_no_key_file_and_the_local_vault_still_works(
    tmp_path, monkeypatch
) -> None:
    """A paper-equivalent run on the device path leaves the server with no key material.

    The local vault is a separate path and the device is never consulted when it is used,
    which is the "local-vault option remains independent" half of the acceptance.
    """
    monkeypatch.chdir(tmp_path)
    device = RecordingDevice()
    venue = FakeVenue()
    pipe, _ = live_pipeline(venue, DeviceSigner(device_handle(), device))
    result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())
    assert result.status == "filled"
    assert list(tmp_path.iterdir()) == [], "the device path must not write a key file"

    transport = FixedSignerTransport()
    local = VaultTransactionSigner(
        vault=HardwareSignerVault(transport=transport),
        handle=device_handle(),
    )
    local_venue = FakeVenue()
    local_pipe, local_journal = live_pipeline(local_venue, local)
    local_result = await local_pipe.run(buy(actor=OWNER), snapshot=make_snapshot())
    assert local_result.status == "filled"
    assert transport.calls == 1
    assert device.calls == [device.calls[0]], "the local vault did not touch the device"
    assert local_journal.groups


@dataclass
class OversizedSignatureDevice:
    """A device that answers with a signature no transaction could carry."""

    calls: list[DeviceApproval] = field(default_factory=list)

    def request_approval(self, approval: DeviceApproval) -> DeviceSignature:
        self.calls.append(approval)
        return DeviceSignature(
            signature=b"x" * (MAX_SIGNATURE_BYTES + 1),
            fingerprint=DEVICE_FINGERPRINT,
            approval_digest=approval.approval_digest,
            payload_digest=approval.payload_digest,
        )


@dataclass
class SlowDevice:
    """A device that takes as long as a person reading an approval."""

    delay: float = 0.2
    calls: list[DeviceApproval] = field(default_factory=list)

    def request_approval(self, approval: DeviceApproval) -> DeviceSignature:
        self.calls.append(approval)
        time.sleep(self.delay)
        return DeviceSignature(
            signature=hmac.new(DEVICE_KEY, approval.payload, hashlib.sha256).digest(),
            fingerprint=DEVICE_FINGERPRINT,
            approval_digest=approval.approval_digest,
            payload_digest=approval.payload_digest,
        )


@pytest.mark.asyncio
async def test_the_device_signature_is_capped_like_the_vault() -> None:
    device = OversizedSignatureDevice()
    venue = FakeVenue()
    pipe, journal = live_pipeline(venue, DeviceSigner(device_handle(), device))
    result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == VAULT_SIGN_FAILED
    assert venue.submit_calls == 0
    assert journal.groups == ()


@pytest.mark.asyncio
async def test_a_slow_device_does_not_freeze_the_event_loop() -> None:
    """A person tapping approve must not stall every other request in the process."""
    device = SlowDevice()
    venue = FakeVenue()
    pipe, _ = live_pipeline(venue, DeviceSigner(device_handle(), device))

    beats = 0

    async def heartbeat() -> None:
        nonlocal beats
        while True:
            await asyncio.sleep(0.01)
            beats += 1

    ticker = asyncio.create_task(heartbeat())
    try:
        result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())
    finally:
        ticker.cancel()

    assert result.status == "filled"
    assert beats >= 3, f"the loop served only {beats} beats during the approval"


@pytest.mark.asyncio
async def test_a_device_for_another_chain_refuses_before_the_device() -> None:
    device = RecordingDevice()
    venue = FakeVenue()
    pipe, _ = live_pipeline(venue, DeviceSigner(device_handle(chain="base"), device))
    result = await pipe.run(buy(actor=OWNER), snapshot=make_snapshot())

    assert result.status == "rejected"
    assert result.reason == TRANSACTION_APPROVAL_MISMATCH
    assert device.calls == []
    assert venue.submit_calls == 0


def test_the_http_channel_refuses_a_plaintext_remote_relay() -> None:
    with pytest.raises(ValueError):
        HttpDeviceChannel(url="http://insecure.example/approve")
    HttpDeviceChannel(url="https://relay.example/approve")
    HttpDeviceChannel(url="http://127.0.0.1:9999/approve")


def test_the_http_channel_refuses_a_body_over_the_cap() -> None:
    from ezchain_executor import DeviceMalformed
    from ezchain_executor.device import MAX_DEVICE_BODY_BYTES

    channel = HttpDeviceChannel(
        url="http://127.0.0.1:9999/approve",
        post=lambda url, body, timeout: (200, b"x" * (MAX_DEVICE_BODY_BYTES + 1)),
    )
    with pytest.raises(DeviceMalformed):
        channel.request_approval(_approval_wire())


def _wire_signature(payload_digest: str, approval_digest: str) -> dict[str, object]:
    import base64

    return {
        "signature": base64.b64encode(b"signature-bytes").decode("ascii"),
        "fingerprint": DEVICE_FINGERPRINT,
        "approval_digest": approval_digest,
        "payload_digest": payload_digest,
    }


def _approval_wire() -> DeviceApproval:
    return DeviceApproval(
        handle_id="handle-device-1",
        chain=CHAIN,
        cluster=CLUSTER,
        mint=TOKEN,
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("50"),
        recipient=WALLET,
        program_id=PROGRAM,
        idempotency_key="intent-1",
        approval_digest="a" * 64,
        payload_digest="b" * 64,
        payload=b"raw-transaction",
    )


def test_the_http_channel_sends_only_the_approval_and_returns_the_signature() -> None:
    import json

    seen: list[bytes] = []

    def post(url: str, body: bytes, timeout: float) -> tuple[int, bytes]:
        seen.append(body)
        return 200, json.dumps(_wire_signature("b" * 64, "a" * 64)).encode()

    channel = HttpDeviceChannel(url="http://127.0.0.1:9999/approve", post=post)
    answer = channel.request_approval(_approval_wire())

    assert answer.signature == b"signature-bytes"
    sent = json.loads(seen[0])
    assert "payload" in sent and sent["approval_digest"] == "a" * 64
    assert not any(name in sent for name in ("private_key", "seed", "passphrase", "secret"))


@pytest.mark.parametrize("status", [401, 403, 409, 423])
def test_the_http_channel_reads_a_refusal_status_as_a_decline(status: int) -> None:
    channel = HttpDeviceChannel(
        url="http://127.0.0.1:9999/approve",
        post=lambda url, body, timeout: (status, b"{}"),
    )
    with pytest.raises(DeviceDeclined):
        channel.request_approval(_approval_wire())


def test_the_http_channel_reads_a_transport_error_as_unreachable() -> None:
    def broken(url: str, body: bytes, timeout: float) -> tuple[int, bytes]:
        raise OSError("connection refused")

    channel = HttpDeviceChannel(url="http://127.0.0.1:9999/approve", post=broken)
    with pytest.raises(DeviceUnreachable):
        channel.request_approval(_approval_wire())


@pytest.mark.parametrize(
    "answer",
    [
        (200, b"not json"),
        (200, b"[]"),
        (200, b'{"signature": "!!!"}'),
        (500, b"{}"),
    ],
)
def test_the_http_channel_refuses_an_answer_that_is_not_a_signature(
    answer: tuple[int, bytes],
) -> None:
    from ezchain_executor import DeviceMalformed

    channel = HttpDeviceChannel(
        url="http://127.0.0.1:9999/approve",
        post=lambda url, body, timeout: answer,
    )
    with pytest.raises(DeviceMalformed):
        channel.request_approval(_approval_wire())
