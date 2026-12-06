# SPDX-License-Identifier: AGPL-3.0-or-later
"""The OS-keychain backend is tested with an in-memory keyring, never the real one.

Every secret below is an obviously-invalid `TEST_ONLY_KEY_` vector. The real backend is
never constructed: importing the module must not import `keyring`, and all signing goes
through an injected test signer.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import subprocess
import sys
from dataclasses import dataclass, fields
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from ezchain_core import (
    CUSTODY_LOCAL_VAULT,
    ApprovedIntent,
    TransactionPayload,
    VaultRefused,
)
from ezchain_core.vault import KeyHandle, PreparedTransaction, SessionKey, SessionScope
from ezchain_executor import (
    BoundKeychainSignerTransport,
    CexKeychainStore,
    InMemoryKeyringBackend,
    KeychainSecretStore,
    MemorySessionKeyStore,
    SessionKeyVault,
    SignerSignature,
)

OWNER = "user-1"
HANDLE = "handle-0001"
SECRET = b"TEST_ONLY_KEY_keychain-vector-0001"
FINGERPRINT = hashlib.sha256(b"TEST_ONLY_public-key-vector-0001").hexdigest()
CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)


def approved(**overrides: object) -> ApprovedIntent:
    values: dict[str, object] = {
        "chain": CHAIN,
        "cluster": "testnet",
        "mint": TOKEN,
        "side": "buy",
        "amount": Decimal("100"),
        "min_out": Decimal("49"),
        "recipient": "Wallet11111111111111111111111111111111111111",
        "program_id": "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4",
        "idempotency_key": "keychain-idem-0001",
        "actor": OWNER,
    }
    values.update(overrides)
    return ApprovedIntent(**values)  # type: ignore[arg-type]


def prepared() -> PreparedTransaction:
    return PreparedTransaction(
        raw=b"TEST_ONLY_signed-bytes-0001",
        payload=TransactionPayload(
            cluster="testnet",
            program_id="JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4",
            mint=TOKEN,
            side="buy",
            amount=Decimal("100"),
            min_out=Decimal("49"),
            recipient="Wallet11111111111111111111111111111111111111",
            idempotency_key="keychain-idem-0001",
        ),
    )


class RecordingSigner:
    """A test signer: it sees the secret, but the vault never does."""

    def __init__(self) -> None:
        self.secrets: list[bytes] = []
        self.payloads: list[bytes] = []

    def __call__(self, secret: bytes, payload: bytes) -> SignerSignature:
        self.secrets.append(secret)
        self.payloads.append(payload)
        return SignerSignature(
            signature=hmac.new(SECRET, payload, hashlib.sha256).digest(),
            fingerprint=FINGERPRINT,
        )


def scope(**overrides: object) -> SessionScope:
    values: dict[str, object] = {
        "owner": OWNER,
        "chain": CHAIN,
        "token_allowlist": (TOKEN,),
        "max_per_trade_usd": Decimal("100"),
        "max_per_day_usd": Decimal("200"),
        "expires_at": NOW + timedelta(hours=1),
    }
    values.update(overrides)
    return SessionScope(**values)  # type: ignore[arg-type]


def handle() -> KeyHandle:
    return KeyHandle(
        handle_id=HANDLE,
        owner=OWNER,
        custody=CUSTODY_LOCAL_VAULT,
        chain=CHAIN,
        address="Wallet11111111111111111111111111111111111111",
        fingerprint=FINGERPRINT,
    )


def vault_with_keychain() -> tuple[SessionKeyVault, KeychainSecretStore, RecordingSigner]:
    backend = InMemoryKeyringBackend()
    store = KeychainSecretStore(backend=backend, kind="session")
    ref = store.put(handle_id=HANDLE, owner=OWNER, secret=SECRET, fingerprint=FINGERPRINT)
    assert ref.fingerprint == FINGERPRINT
    signer = RecordingSigner()
    transport = BoundKeychainSignerTransport(
        store=store, signer=signer, owner=OWNER, handle_id=HANDLE
    )
    public = MemorySessionKeyStore()
    public.put(SessionKey(handle=handle(), scope=scope()))
    return SessionKeyVault(store=public, transport=transport), store, signer


def test_import_does_not_open_the_real_keychain() -> None:
    code = "import sys, ezchain_executor.keychain; assert 'keyring' not in sys.modules"
    env = dict(os.environ)
    completed = subprocess.run(  # noqa: S603 - fixed interpreter and source, no shell
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False
    )
    assert completed.returncode == 0, completed.stderr


def test_in_memory_backend_is_the_only_backend_the_tests_touch() -> None:
    backend = InMemoryKeyringBackend()
    store = KeychainSecretStore(backend=backend, kind="session")
    ref = store.put(handle_id=HANDLE, owner=OWNER, secret=SECRET, fingerprint=FINGERPRINT)
    assert ref.service == f"ezchain:session:{OWNER}"
    assert ref.username == HANDLE
    assert store.read(handle_id=HANDLE, owner=OWNER) == SECRET
    store.delete(handle_id=HANDLE, owner=OWNER)
    with pytest.raises(VaultRefused) as raised:
        store.read(handle_id=HANDLE, owner=OWNER)
    assert raised.value.code == "VAULT_UNKNOWN_HANDLE"


def test_a_secret_is_never_addressed_by_another_users_handle() -> None:
    backend = InMemoryKeyringBackend()
    store = KeychainSecretStore(backend=backend, kind="session")
    store.put(handle_id=HANDLE, owner=OWNER, secret=SECRET, fingerprint=FINGERPRINT)
    with pytest.raises(VaultRefused):
        store.read(handle_id=HANDLE, owner="another-user")
    assert ("ezchain:session:another-user", HANDLE) not in backend._secrets


@pytest.mark.parametrize("secret", [b"", None, "TEST_ONLY_KEY_a-string"])
def test_empty_or_non_bytes_secrets_refuse(secret: object) -> None:
    store = KeychainSecretStore(backend=InMemoryKeyringBackend(), kind="session")
    with pytest.raises(VaultRefused):
        store.put(handle_id=HANDLE, owner=OWNER, secret=secret, fingerprint=FINGERPRINT)  # type: ignore[arg-type]


def test_a_bound_transport_signs_only_its_own_handle_without_exposing_a_key() -> None:
    vault, _, signer = vault_with_keychain()
    signed = vault.sign(
        prepared(),
        handle_id=HANDLE,
        owner=OWNER,
        approved=approved(),
        notional_usd=Decimal("100"),
        now=NOW,
    )
    assert signer.secrets == [SECRET]
    assert signer.payloads == [prepared().raw]
    assert signed.signature
    assert signed.fingerprint == FINGERPRINT
    assert "secret" not in {field.name for field in fields(signed)}


def test_a_foreign_handle_refuses_before_the_keychain_is_read() -> None:
    _, store, signer = vault_with_keychain()
    transport = BoundKeychainSignerTransport(
        store=store,
        signer=signer,
        owner=OWNER,
        handle_id=HANDLE,
    )
    with pytest.raises(VaultRefused) as raised:
        transport.sign("another-handle", prepared().raw)
    assert raised.value.code == "VAULT_UNKNOWN_HANDLE"
    assert signer.secrets == []


def test_an_out_of_scope_order_refuses_before_the_keychain_is_read() -> None:
    vault, _, signer = vault_with_keychain()
    with pytest.raises(VaultRefused):
        vault.sign(
            prepared(),
            handle_id=HANDLE,
            owner=OWNER,
            approved=approved(mint="AnotherMint11111111111111111111111111111111"),
            notional_usd=Decimal("100"),
            now=NOW,
        )
    assert signer.secrets == []


def test_a_revoked_key_refuses_before_the_keychain_is_read() -> None:
    vault, _, signer = vault_with_keychain()
    vault.revoke(handle_id=HANDLE, owner=OWNER, now=NOW)
    with pytest.raises(VaultRefused):
        vault.sign(
            prepared(),
            handle_id=HANDLE,
            owner=OWNER,
            approved=approved(),
            notional_usd=Decimal("100"),
            now=NOW,
        )
    assert signer.secrets == []


@dataclass(frozen=True)
class FakeCexCredential:
    """The public shape of a credential; deliberately has no secret field."""

    venue: str
    owner: str
    key_reference: str
    fingerprint: str


def test_cex_keys_are_scoped_by_venue_and_owner_with_no_secret_field() -> None:
    backend = InMemoryKeyringBackend()
    store = CexKeychainStore(backend=backend)
    credential = FakeCexCredential(
        venue="test-exchange",
        owner=OWNER,
        key_reference="ref-0001",
        fingerprint=FINGERPRINT,
    )
    ref = store.put(credential, secret="TEST_ONLY_KEY_cex-vector-0001")
    assert ref.service == "ezchain:cex:test-exchange:user-1"
    assert (
        store.get("test-exchange", OWNER, reference="ref-0001") == "TEST_ONLY_KEY_cex-vector-0001"
    )
    assert store.get("another-exchange", OWNER, reference="ref-0001") is None
    assert store.get("test-exchange", "another-user", reference="ref-0001") is None
    assert "secret" not in {field.name for field in fields(credential)}
