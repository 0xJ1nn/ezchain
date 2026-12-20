# SPDX-License-Identifier: AGPL-3.0-or-later
"""An audit: key material reaches no log, export, fixture or screenshot.

A test-only EVM key is imported into an encrypted vault and registered as a signing
identity. Every encoding of it (raw bytes, hex, base64, base58) is then searched for in
the logs of the whole flow, the serialized public exports, the two files the flow wrote,
and the committed fixtures and web assets. The scanner is checked against a planted
sentinel first, so a clean result means the search works and found nothing, not that it
looked nowhere.

The key is an obvious repeated byte pattern and can spend nothing.
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
from decimal import Decimal
from pathlib import Path

import pytest

from ezchain_api.schemas import SigningIdentityOut
from ezchain_core import KeyHandle
from ezchain_executor import (
    FAMILY_EVM,
    IMPORT_EVM_HEX,
    EncryptedLocalVaultStore,
    IdentityPolicy,
    IdentityStore,
    ImportReceipt,
)

ROOT = Path(__file__).resolve().parents[2]
OWNER = "user:audit"
PASSPHRASE = "this-is-a-test-vault-passphrase"
ADDRESS = "0x1111111111111111111111111111111111111111"
# An obvious repeated pattern, not a key anyone could use.
SECRET_BYTES = bytes.fromhex("5a" * 32)
SECRET_HEX = SECRET_BYTES.hex()
SECRET_HEX_PREFIXED = "0x" + SECRET_HEX


def b58encode(raw: bytes) -> str:
    alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
    number = int.from_bytes(raw, "big")
    text = ""
    while number:
        number, digit = divmod(number, 58)
        text = alphabet[digit] + text
    return "1" * (len(raw) - len(raw.lstrip(b"\x00"))) + text


ENCODINGS = (
    SECRET_BYTES,
    SECRET_HEX.encode(),
    SECRET_HEX_PREFIXED.encode(),
    base64.b64encode(SECRET_BYTES),
    b58encode(SECRET_BYTES).encode(),
)


def leaked(blob: bytes) -> list[str]:
    """Which encodings of the audit secret appear in this blob."""
    return [encoding.decode("latin-1") for encoding in ENCODINGS if encoding in blob]


def scan_tree(root: Path) -> dict[str, list[str]]:
    """Every file under ``root`` that carries an encoding of the audit secret."""
    found: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        hits = leaked(path.read_bytes())
        if hits:
            found[str(path.relative_to(ROOT))] = hits
    return found


def test_the_scanner_finds_a_planted_secret(tmp_path: Path) -> None:
    """The control: the same search that must come back clean below does find a leak."""
    planted = tmp_path / "fixture.json"
    planted.write_text(json.dumps({"private_key": SECRET_HEX_PREFIXED}), encoding="utf-8")
    assert leaked(planted.read_bytes())


def test_the_vault_flow_emits_no_key_material(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Import and register a key; nothing it writes or logs carries the secret."""
    vault_path = tmp_path / "vault.json"
    identity_path = tmp_path / "identities.json"
    with caplog.at_level(logging.DEBUG):
        handle: KeyHandle = EncryptedLocalVaultStore(vault_path).import_key(
            SECRET_HEX_PREFIXED,
            source_format=IMPORT_EVM_HEX,
            family=FAMILY_EVM,
            owner=OWNER,
            passphrase=PASSPHRASE,
            address=ADDRESS,
            fingerprint=hashlib.sha256(b"public-only-audit-handle").hexdigest(),
        )
        identity = IdentityStore(identity_path).register(
            handle,
            IdentityPolicy(
                label="Audit hot",
                chain="evm",
                max_per_trade_usd=Decimal("10"),
                max_per_day_usd=Decimal("50"),
            ),
        )
        exported = SigningIdentityOut(
            handle_id=identity.handle.handle_id,
            owner=identity.handle.owner,
            custody=identity.handle.custody,
            chain=identity.handle.chain,
            address=identity.handle.address,
            fingerprint=identity.handle.fingerprint,
            policy={
                "label": identity.policy.label,
                "chain": identity.policy.chain,
                "max_per_trade_usd": str(identity.policy.max_per_trade_usd),
                "max_per_day_usd": str(identity.policy.max_per_day_usd),
                "token_allowlist": list(identity.policy.token_allowlist),
                "enabled": identity.policy.enabled,
            },
        )

    # Logs: every record the flow produced, message and arguments together.
    assert leaked(caplog.text.encode()) == []

    # Files: the sealed vault and the public identity file.
    assert leaked(vault_path.read_bytes()) == []
    assert leaked(identity_path.read_bytes()) == []

    # Exports: the handle, the receipt shape and the API model, as a caller could print them.
    assert leaked(repr(handle).encode()) == []
    assert leaked(repr(identity).encode()) == []
    assert leaked(json.dumps(exported.model_dump()).encode()) == []
    receipt_fields = set(ImportReceipt.__dataclass_fields__)
    assert not receipt_fields & {"key", "secret", "seed", "private_key", "material"}

    # The vault is a signer, never an exporter.
    assert not hasattr(EncryptedLocalVaultStore(vault_path), "export")


@pytest.mark.parametrize(
    "directory",
    ("tests/adapters/fixtures", "apps/web/e2e/fixtures", "apps/web/public"),
)
def test_committed_fixtures_and_web_assets_carry_no_key_material(directory: str) -> None:
    """Fixtures and screenshot/asset inputs are scanned as bytes, not by name."""
    root = ROOT / directory
    assert root.is_dir(), f"{directory} moved; update this audit"
    assert scan_tree(root) == {}
