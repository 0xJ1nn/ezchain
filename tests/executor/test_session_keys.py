# SPDX-License-Identifier: AGPL-3.0-or-later
"""Session keys are scoped data; the secret never enters this boundary.

Tests use public handles, a 64-hex test fingerprint and a fake signer transport. No key,
seed, keychain or wallet is touched. Every order outside a scope must refuse before the
signer is called, and a revoked key must stop working on the next request.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from ezchain_core import (
    CUSTODY_LOCAL_VAULT,
    CUSTODY_OWNER_MISMATCH,
    VAULT_APPROVAL_DENIED,
    VAULT_SIGN_FAILED,
    VAULT_UNKNOWN_HANDLE,
    VAULT_WATCH_ONLY,
    ApprovedIntent,
    KeyHandle,
    PreparedTransaction,
    TransactionPayload,
)
from ezchain_core.vault import SessionKey, SessionScope
from ezchain_executor import (
    MemorySessionKeyStore,
    SessionKeyVault,
    SignerSignature,
)

OWNER = "user-1"
CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"
OTHER_TOKEN = "Mint2222222222222222222222222222222222222222"
PROGRAM = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
FINGERPRINT = "a" * 64
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def handle(owner: str = OWNER, custody: str = CUSTODY_LOCAL_VAULT) -> KeyHandle:
    return KeyHandle(
        handle_id=f"session-{owner}",
        owner=owner,
        custody=custody,  # type: ignore[arg-type]
        chain=CHAIN,
        address="Wallet11111111111111111111111111111111111111",
        fingerprint=FINGERPRINT,
    )


def scope(**overrides: object) -> SessionScope:
    values: dict[str, object] = {
        "owner": OWNER,
        "chain": CHAIN,
        "token_allowlist": (TOKEN,),
        "max_per_trade_usd": Decimal("100"),
        "max_per_day_usd": Decimal("250"),
        "expires_at": NOW + timedelta(days=1),
    }
    values.update(overrides)
    return SessionScope(**values)  # type: ignore[arg-type]


def approved(**overrides: object) -> ApprovedIntent:
    values: dict[str, object] = {
        "chain": CHAIN,
        "cluster": "testnet",
        "mint": TOKEN,
        "side": "buy",
        "amount": Decimal("50"),
        "min_out": Decimal("24"),
        "recipient": "Wallet11111111111111111111111111111111111111",
        "program_id": PROGRAM,
        "idempotency_key": "session-key-test-0001",
        "actor": OWNER,
    }
    values.update(overrides)
    return ApprovedIntent(**values)  # type: ignore[arg-type]


def prepared() -> PreparedTransaction:
    from ezchain_core import encode_transaction

    approval = approved()
    raw = encode_transaction(
        TransactionPayload(
            cluster=approval.cluster,
            program_id=approval.program_id,
            mint=approval.mint,
            side=approval.side,
            amount=approval.amount,
            min_out=approval.min_out,
            recipient=approval.recipient,
            idempotency_key=approval.idempotency_key,
        )
    )
    from ezchain_core import decode_transaction

    return decode_transaction(raw)


class FakeTransport:
    """A signer that returns only a public fingerprint and a test-only signature."""

    def __init__(self, *, fingerprint: str = FINGERPRINT, fail: bool = False) -> None:
        self.fingerprint = fingerprint
        self.fail = fail
        self.calls: list[str] = []

    def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
        self.calls.append(handle_id)
        if self.fail:
            raise RuntimeError("keychain unavailable")
        return SignerSignature(
            signature=b"TEST_ONLY_KEY_session-signature-vector",
            fingerprint=self.fingerprint,
        )


def vault(transport: FakeTransport | None = None) -> tuple[SessionKeyVault, FakeTransport]:
    signer = transport or FakeTransport()
    return SessionKeyVault(store=MemorySessionKeyStore(), transport=signer), signer


def test_scope_rejects_a_wider_per_trade_cap_than_per_day() -> None:
    with pytest.raises(ValueError):
        scope(max_per_trade_usd=Decimal("300"))


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"mint": OTHER_TOKEN}, VAULT_APPROVAL_DENIED),
        ({"actor": "user-2"}, CUSTODY_OWNER_MISMATCH),
        ({"chain": "ethereum"}, VAULT_APPROVAL_DENIED),
    ],
)
def test_out_of_scope_orders_refuse(change: dict[str, object], expected: str) -> None:
    assert scope().permits(approved(**change), notional_usd=Decimal("50"), now=NOW) == expected


@pytest.mark.parametrize("notional", [Decimal("101"), Decimal("251"), Decimal("0"), Decimal("NaN")])
def test_caps_and_unknown_money_refuse(notional: Decimal) -> None:
    assert scope().permits(approved(), notional_usd=notional, now=NOW) == VAULT_APPROVAL_DENIED


def test_expired_scope_refuses() -> None:
    expired = scope(expires_at=NOW)
    assert expired.permits(approved(), notional_usd=Decimal("1"), now=NOW) == VAULT_UNKNOWN_HANDLE


def test_daily_cap_counts_spend_and_a_new_day_resets() -> None:
    first = scope(expires_at=NOW + timedelta(days=3)).record(notional_usd=Decimal("200"), now=NOW)
    assert first.spent_today_usd == Decimal("200")
    assert first.permits(approved(), notional_usd=Decimal("51"), now=NOW) == VAULT_APPROVAL_DENIED
    tomorrow = NOW + timedelta(days=1, hours=1)
    assert first.permits(approved(), notional_usd=Decimal("100"), now=tomorrow) is None


def test_reserve_records_spend_and_an_exit_charges_nothing() -> None:
    engine, _ = vault()
    key = engine.create(handle(), scope())
    engine.reserve(
        handle_id=key.handle.handle_id,
        owner=OWNER,
        approved=approved(),
        notional_usd=Decimal("50"),
        now=NOW,
    )
    stored = engine.store.get(key.handle.handle_id, OWNER)
    assert stored is not None and stored.scope.spent_today_usd == Decimal("50")

    # A sell is bounded by the position it closes, not by the entry caps, and adds nothing
    # to the day's budget even when it is past both caps and outside the allow-list.
    engine.reserve(
        handle_id=key.handle.handle_id,
        owner=OWNER,
        approved=approved(side="sell", mint=OTHER_TOKEN),
        notional_usd=Decimal("500"),
        now=NOW,
    )
    stored = engine.store.get(key.handle.handle_id, OWNER)
    assert stored is not None and stored.scope.spent_today_usd == Decimal("50")


def test_sign_checks_scope_then_records_spend() -> None:
    engine, transport = vault()
    key = engine.create(handle(), scope())
    signed = engine.sign(
        prepared(),
        handle_id=key.handle.handle_id,
        owner=OWNER,
        approved=approved(),
        notional_usd=Decimal("50"),
        now=NOW,
    )
    assert signed.fingerprint == FINGERPRINT
    assert transport.calls == [key.handle.handle_id]
    stored = engine.store.get(key.handle.handle_id, OWNER)
    assert stored is not None and stored.scope.spent_today_usd == Decimal("50")


def test_revoked_key_refuses_before_the_signer() -> None:
    engine, transport = vault()
    key = engine.create(handle(), scope())
    engine.revoke(handle_id=key.handle.handle_id, owner=OWNER, now=NOW)
    with pytest.raises(Exception) as raised:
        engine.sign(
            prepared(),
            handle_id=key.handle.handle_id,
            owner=OWNER,
            approved=approved(),
            notional_usd=Decimal("1"),
            now=NOW + timedelta(minutes=1),
        )
    assert getattr(raised.value, "code", None) == VAULT_UNKNOWN_HANDLE
    assert transport.calls == []


def test_a_signer_answering_for_another_key_refuses_and_does_not_spend() -> None:
    engine, _ = vault(FakeTransport(fingerprint="b" * 64))
    key = engine.create(handle(), scope())
    with pytest.raises(Exception) as raised:
        engine.sign(
            prepared(),
            handle_id=key.handle.handle_id,
            owner=OWNER,
            approved=approved(),
            notional_usd=Decimal("10"),
            now=NOW,
        )
    assert getattr(raised.value, "code", None) == VAULT_SIGN_FAILED
    stored = engine.store.get(key.handle.handle_id, OWNER)
    assert stored is not None and stored.scope.spent_today_usd == Decimal(0)


def test_watch_only_handle_cannot_hold_a_session_key() -> None:
    engine, _ = vault()
    with pytest.raises(Exception) as raised:
        engine.create(handle(custody="watch"), scope())
    assert getattr(raised.value, "code", None) == VAULT_WATCH_ONLY


def test_session_key_carries_no_key_material_field() -> None:
    assert set(KeyHandle.__dataclass_fields__) == {
        "handle_id",
        "owner",
        "custody",
        "chain",
        "address",
        "fingerprint",
    }
    assert set(SessionKey.__dataclass_fields__) == {"handle", "scope", "revoked_at"}
    assert set(SessionScope.__dataclass_fields__) == {
        "owner",
        "chain",
        "token_allowlist",
        "max_per_trade_usd",
        "max_per_day_usd",
        "expires_at",
        "day_start",
        "spent_today_usd",
    }
