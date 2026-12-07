# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the custody boundary may expose: public facts only.

A handle, a signature and a daemon answer have no field a key could live in; the web
container receives no executor secret; a watch-only identity works without any signer;
and every refusal is a fixed sentence that echoes nothing. Test-only constants only.
"""

from __future__ import annotations

import dataclasses
import hashlib
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from ezchain_core import (
    CUSTODY_WATCH,
    VAULT_WATCH_ONLY,
    KeyHandle,
    PreparedTransaction,
    TransactionPayload,
    VaultRefused,
    VaultSignature,
    encode_transaction,
)
from ezchain_executor import (
    CorruptVaultFile,
    HardwareSignerVault,
    SignerSignature,
    SignerTransportError,
    WrongVaultPassword,
)

ROOT = Path(__file__).resolve().parents[2]
OWNER = "user:alice"
WALLET = "Wallet11111111111111111111111111111111111111"
PASSPHRASE = "this-is-a-test-vault-passphrase"
TEST_ONLY_KEY = b"ezchain-test-only-redaction-key-0001"
FINGERPRINT = hashlib.sha256(TEST_ONLY_KEY).hexdigest()


def watch_handle() -> KeyHandle:
    return KeyHandle(
        handle_id="h-watch-1",
        owner=OWNER,
        custody=CUSTODY_WATCH,
        chain="solana",
        address=WALLET,
        fingerprint=FINGERPRINT,
    )


def prepared() -> PreparedTransaction:
    payload = TransactionPayload(
        cluster="devnet",
        program_id="JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4",
        mint="Mint1111111111111111111111111111111111111111",
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("50"),
        recipient=WALLET,
        idempotency_key="redaction-1",
    )
    return PreparedTransaction(raw=encode_transaction(payload), payload=payload)


class RefusingTransport:
    """A signer that must never be reached for a watch-only identity."""

    def __init__(self) -> None:
        self.calls = 0

    def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
        self.calls += 1
        raise AssertionError("a watch-only handle must never reach the signer")


def test_the_web_container_gets_no_executor_secret() -> None:
    compose = yaml.safe_load((ROOT / "infra" / "compose.yaml").read_text(encoding="utf-8"))
    services = compose["services"]
    web = services["web"]
    environment = web.get("environment") or {}
    names = (
        list(environment)
        if isinstance(environment, dict)
        else [str(item).split("=", 1)[0] for item in environment]
    )
    forbidden = ("VAULT", "EXECUTOR", "SIGNER", "MNEMONIC", "SEED", "PRIVATE_KEY")
    assert not [name for name in names if any(word in name for word in forbidden)]

    for service in services.values():
        env = service.get("environment") or {}
        keys = list(env) if isinstance(env, dict) else [str(item).split("=", 1)[0] for item in env]
        assert "EZCHAIN_VAULT_KEY" not in keys


def test_a_handle_and_a_signature_have_no_field_a_key_could_live_in() -> None:
    assert set(KeyHandle.__dataclass_fields__) == {
        "handle_id",
        "owner",
        "custody",
        "chain",
        "address",
        "fingerprint",
    }
    assert set(VaultSignature.__dataclass_fields__) == {"handle_id", "fingerprint", "signature"}
    assert set(SignerSignature.__dataclass_fields__) == {"signature", "fingerprint"}
    rendered = repr(dataclasses.asdict(watch_handle()))
    assert TEST_ONLY_KEY.decode() not in rendered
    assert TEST_ONLY_KEY.hex() not in rendered


def test_a_watch_only_identity_works_without_any_signing_key() -> None:
    transport = RefusingTransport()
    vault = HardwareSignerVault(transport)
    handle = watch_handle()
    assert handle.signable is False
    assert handle.address == WALLET

    with pytest.raises(VaultRefused) as refused:
        vault.sign(prepared(), handle, owner=OWNER)
    assert refused.value.code == VAULT_WATCH_ONLY
    assert transport.calls == 0


def test_every_vault_refusal_is_a_fixed_sentence_that_echoes_nothing() -> None:
    errors = [
        WrongVaultPassword(),
        CorruptVaultFile("the vault file is not valid JSON"),
        SignerTransportError(VAULT_WATCH_ONLY),
    ]
    for error in errors:
        rendered = str(error) + repr(error)
        assert PASSPHRASE not in rendered
        assert TEST_ONLY_KEY.decode() not in rendered
        assert TEST_ONLY_KEY.hex() not in rendered
