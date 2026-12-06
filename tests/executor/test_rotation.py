# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rotation and revocation: an old key stops signing, the new one settles, and the fill
records which public key produced the signature.

Every key here is a test-only constant, and every fingerprint is a SHA-256 of it. Nothing
can spend anything, and no audit line may contain the key.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

import pytest

from ezchain_core import (
    CUSTODY_HARDWARE,
    CUSTODY_WATCH,
    VAULT_UNKNOWN_HANDLE,
    ApprovedIntent,
    Fill,
    Intent,
    KeyHandle,
    PairInfo,
    PositionState,
    PreparedTransaction,
    RiskLimits,
    SourceRef,
    TokenSnapshot,
    TransactionPayload,
    encode_transaction,
    utcnow,
)
from ezchain_executor import (
    ExecutionPipeline,
    FakeVenue,
    HardwareSignerVault,
    KeyRotationRegistry,
    MemoryAuditLog,
    MemoryJournal,
    RedActionGrant,
    RotationRefused,
    SignerHandleUnknown,
    SignerSignature,
    SigningBoundary,
)
from ezchain_executor.kill_switch import KillSwitch

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"
WALLET = "Wallet11111111111111111111111111111111111111"
PROGRAM = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
CLUSTER = "devnet"
ALICE = "user:alice"
BOB = "user:bob"

# Test-only key material: deterministic constants, not a wallet and not a fixture anyone
# could spend. The fingerprint is a hash of these bytes.
OLD_KEY = b"ezchain-test-only-rotation-key-old-0001"
NEW_KEY = b"ezchain-test-only-rotation-key-new-0002"


def fp(key: bytes) -> str:
    return hashlib.sha256(key).hexdigest()


@dataclass
class RotatingTransport:
    """A signer that holds one test-only key per handle and answers for that handle."""

    keys: dict[str, bytes]
    calls: list[str] = field(default_factory=list)

    def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
        key = self.keys.get(handle_id)
        if key is None:
            raise SignerHandleUnknown("no key for that handle")
        self.calls.append(handle_id)
        return SignerSignature(
            signature=hmac.new(key, payload, hashlib.sha256).digest(),
            fingerprint=fp(key),
        )


def handle(
    *,
    handle_id: str,
    owner: str = ALICE,
    custody: str = CUSTODY_HARDWARE,
    key: bytes | None = None,
    chain: str = CHAIN,
) -> KeyHandle:
    material = key or (OLD_KEY if handle_id.endswith("old") else NEW_KEY)
    return KeyHandle(
        handle_id=handle_id,
        owner=owner,
        custody=custody,  # type: ignore[arg-type]
        chain=chain,
        address=WALLET,
        fingerprint=fp(material),
    )


def grant(action: str = "rotate_signing_key", *, admin: bool = True) -> RedActionGrant:
    return RedActionGrant.for_authenticated_admin(
        actor="operator:maintainer", action=action, admin=admin
    )


def buy() -> Intent:
    return Intent(
        side="buy",
        amount_usd=Decimal("100"),
        chain=CHAIN,
        token_address=TOKEN,
        idempotency_key="rotation-buy-1",
        actor=ALICE,
    )


def sell() -> Intent:
    return Intent(
        side="sell",
        amount_usd=Decimal("100"),
        chain=CHAIN,
        token_address=TOKEN,
        idempotency_key="rotation-sell-1",
        actor=ALICE,
        quantity=Decimal("50"),
    )


def snapshot() -> TokenSnapshot:
    observed = utcnow()
    return TokenSnapshot(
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
        safety={"status": "verified", "reason": "TEST_ONLY"},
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


def position() -> PositionState:
    return PositionState(
        chain=CHAIN,
        token_address=TOKEN,
        symbol="TEST",
        quantity=Decimal("100"),
        cost_usd=Decimal("100"),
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


def pipeline(registry: KeyRotationRegistry) -> ExecutionPipeline:
    return ExecutionPipeline(
        venue=FakeVenue(),
        sink=MemoryJournal(),
        limits=limits(),
        kill_switch=KillSwitch(read=lambda: False),
        timeout_seconds=0.2,
        signing=SigningBoundary(
            cluster=CLUSTER,
            recipient=WALLET,
            program_id=PROGRAM,
            adapter=FakeVenue(),
            signer=registry.signer(ALICE),
        ),
        mode="paper",
    )


# --- The Red action gate -----------------------------------------------------


def test_a_red_key_action_needs_the_admin_scope() -> None:
    with pytest.raises(RotationRefused) as exc:
        RedActionGrant.for_authenticated_admin(
            actor="user:alice", action="rotate_signing_key", admin=False
        )
    assert exc.value.error == "not_authorized"


def test_a_grant_names_one_red_action_only() -> None:
    with pytest.raises(RotationRefused):
        RedActionGrant(actor="operator", action="delete_everything", granted_at=utcnow())


# --- Registration and the active key ----------------------------------------


def test_a_watch_only_handle_cannot_be_registered() -> None:
    registry = KeyRotationRegistry(HardwareSignerVault(RotatingTransport({})), MemoryAuditLog())
    with pytest.raises(RotationRefused):
        registry.register(handle(handle_id="h-watch", custody=CUSTODY_WATCH))


def test_is_active_is_true_only_for_the_owner_current_handle() -> None:
    transport = RotatingTransport({"h-old": OLD_KEY, "h-new": NEW_KEY})
    registry = KeyRotationRegistry(HardwareSignerVault(transport), MemoryAuditLog())
    old = handle(handle_id="h-old")
    registry.register(old)
    assert registry.is_active(old)
    assert not registry.is_active(handle(handle_id="h-new"))


# --- Rotation ----------------------------------------------------------------


def test_a_rotation_needs_the_rotate_grant() -> None:
    registry = KeyRotationRegistry(HardwareSignerVault(RotatingTransport({})), MemoryAuditLog())
    registry.register(handle(handle_id="h-old"))
    with pytest.raises(RotationRefused):
        registry.rotate(
            ALICE,
            handle(handle_id="h-new"),
            grant=grant("revoke_signing_key"),
            reason="lost device",
        )


def test_a_rotation_refuses_the_same_key_another_chain_or_another_owner() -> None:
    registry = KeyRotationRegistry(HardwareSignerVault(RotatingTransport({})), MemoryAuditLog())
    registry.register(handle(handle_id="h-old"))

    with pytest.raises(RotationRefused):
        registry.rotate(ALICE, handle(handle_id="h-old"), grant=grant(), reason="same")
    with pytest.raises(RotationRefused):
        registry.rotate(
            ALICE,
            handle(handle_id="h-new", chain="evm"),
            grant=grant(),
            reason="wrong chain",
        )
    with pytest.raises(RotationRefused):
        registry.rotate(
            ALICE,
            handle(handle_id="h-new", owner=BOB),
            grant=grant(),
            reason="not yours",
        )


@pytest.mark.asyncio
async def test_a_rotation_with_an_open_position_keeps_it_settleable() -> None:
    """The whole point: the old key stops, the new key settles what the old one opened."""
    transport = RotatingTransport({"h-old": OLD_KEY, "h-new": NEW_KEY})
    audit = MemoryAuditLog()
    registry = KeyRotationRegistry(HardwareSignerVault(transport), audit)
    registry.register(handle(handle_id="h-old"))
    pipe = pipeline(registry)

    opened = await pipe.run(buy(), snapshot=snapshot(), position=position())
    assert opened.status == "filled"
    assert opened.fill is not None
    assert opened.fill.signer_fingerprint == fp(OLD_KEY)

    old_signer = pipe.signing.signer  # type: ignore[union-attr]

    record = registry.rotate(
        ALICE,
        handle(handle_id="h-new"),
        grant=grant(),
        reason="device replaced",
    )
    assert record.old_fingerprint == fp(OLD_KEY)
    assert record.new_fingerprint == fp(NEW_KEY)
    assert len(audit.lines) == 1
    line = audit.lines[0]
    assert line["action"] == "rotate_signing_key"
    assert line["actor"] == "operator:maintainer"
    assert line["old_handle_id"] == "h-old"
    assert line["new_handle_id"] == "h-new"
    assert OLD_KEY.decode() not in json.dumps(line)
    assert OLD_KEY.hex() not in json.dumps(line)

    # The signer object built before the rotation consults the registry at sign time.
    with pytest.raises(Exception) as refused:
        old_signer.sign(_prepared(_approval()), _approval())
    assert getattr(refused.value, "code", None) == VAULT_UNKNOWN_HANDLE

    pipe.signing = SigningBoundary(  # type: ignore[union-attr]
        cluster=CLUSTER,
        recipient=WALLET,
        program_id=PROGRAM,
        adapter=FakeVenue(),
        signer=registry.signer(ALICE),
    )
    settled = await pipe.run(sell(), snapshot=snapshot(), position=position())
    assert settled.status == "filled"
    assert settled.fill is not None
    assert settled.fill.signer_fingerprint == fp(NEW_KEY)
    assert transport.calls[-1] == "h-new"


@pytest.mark.asyncio
async def test_a_paper_fill_without_custody_carries_no_fingerprint() -> None:
    journal = MemoryJournal()
    pipe = ExecutionPipeline(
        venue=FakeVenue(),
        sink=journal,
        limits=limits(),
        kill_switch=KillSwitch(read=lambda: False),
        timeout_seconds=0.2,
    )
    result = await pipe.run(buy(), snapshot=snapshot(), position=position())
    assert result.status == "filled"
    assert result.fill is not None
    assert result.fill.signer_fingerprint is None


def test_a_fill_refuses_a_fingerprint_that_is_not_a_hash() -> None:
    with pytest.raises(ValueError):
        Fill(
            order_id="order-1",
            side="buy",
            quantity=Decimal("1"),
            price_usd=Decimal("2"),
            notional_usd=Decimal("2"),
            fee_usd=Decimal("0"),
            signer_fingerprint="not-a-hash",
        )


# --- Revocation --------------------------------------------------------------


def test_a_revoked_key_cannot_sign_and_leaves_an_audit_line() -> None:
    transport = RotatingTransport({"h-old": OLD_KEY})
    audit = MemoryAuditLog()
    registry = KeyRotationRegistry(HardwareSignerVault(transport), audit)
    registry.register(handle(handle_id="h-old"))
    signer = registry.signer(ALICE)

    record = registry.revoke(ALICE, grant=grant("revoke_signing_key"), reason="compromised")
    assert record.new_handle_id is None
    assert registry.current(ALICE) is None
    assert audit.lines[0]["action"] == "revoke_signing_key"
    with pytest.raises(Exception) as refused:
        signer.sign(_prepared(_approval()), _approval())
    assert getattr(refused.value, "code", None) == VAULT_UNKNOWN_HANDLE
    with pytest.raises(RotationRefused):
        registry.signer(ALICE)


def test_a_revoked_handle_cannot_be_registered_again() -> None:
    transport = RotatingTransport({"h-old": OLD_KEY})
    registry = KeyRotationRegistry(HardwareSignerVault(transport), MemoryAuditLog())
    old = handle(handle_id="h-old")
    registry.register(old)
    registry.revoke(ALICE, grant=grant("revoke_signing_key"), reason="compromised")
    with pytest.raises(RotationRefused):
        registry.register(old)


def _approval() -> ApprovedIntent:
    return ApprovedIntent(
        chain=CHAIN,
        cluster=CLUSTER,
        mint=TOKEN,
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("50"),
        recipient=WALLET,
        program_id=PROGRAM,
        idempotency_key="rotation-1",
        actor=ALICE,
    )


def _prepared(approved: ApprovedIntent) -> PreparedTransaction:
    payload = TransactionPayload(
        cluster=approved.cluster,
        program_id=approved.program_id,
        mint=approved.mint,
        side=approved.side,
        amount=approved.amount,
        min_out=approved.min_out,
        recipient=approved.recipient,
        idempotency_key=approved.idempotency_key,
    )
    return PreparedTransaction(raw=encode_transaction(payload), payload=payload)


def test_a_refusing_audit_sink_leaves_the_key_in_service() -> None:
    """A rotation without a line is not a rotation: the old key must still be active."""

    class FailingAudit:
        def append(self, line: object) -> None:
            raise RuntimeError("audit sink unavailable")

    transport = RotatingTransport({"h-old": OLD_KEY})
    registry = KeyRotationRegistry(HardwareSignerVault(transport), FailingAudit())
    old = handle(handle_id="h-old")
    registry.register(old)

    with pytest.raises(RuntimeError):
        registry.rotate(ALICE, handle(handle_id="h-new"), grant=grant(), reason="device")
    assert registry.current(ALICE) == old
    assert registry.is_active(old)

    with pytest.raises(RuntimeError):
        registry.revoke(ALICE, grant=grant("revoke_signing_key"), reason="lost")
    assert registry.current(ALICE) == old
    assert registry.is_active(old)
