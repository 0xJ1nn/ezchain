# SPDX-License-Identifier: AGPL-3.0-or-later
"""The signer process: one unlocked key from the local vault, behind the daemon's rules.

``ezchain-vault serve`` starts here. The process begins locked. An unlock opens one sealed
record, proves that the opened key really is the account the file names, and keeps that one
key in this process until a lock, an idle timeout or the process ends. The key never leaves
it: the only thing a caller gets back is a signature over bytes the daemon has already read
and compared with the approval.

Only Solana keys sign. A record of another family answers its public address and refuses.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from ezchain_core import TransactionDecoder

from .daemon import VAULT_LOCKED, PublicAccount, VaultDaemon
from .vault import SignerSignature, SignerTransportError
from .vault_local import (
    FAMILY_SVM,
    EncryptedLocalVaultStore,
    VaultRecord,
    VaultStoreError,
    base58_encode,
    open_record,
)

PRIORITY_FEE_ENV = "EZCHAIN_LIVE_MAX_PRIORITY_FEE_LAMPORTS"
_SOLANA_PATH = (44, 501, 0, 0)

# Builds the chain decoders for a priority-fee cap in lamports. The caller supplies it: this
# package holds the key and imports no venue code.
DecoderFactory = Callable[[int], Mapping[str, TransactionDecoder]]


class LocalKeyTransport:
    """Signs with the one key an unlock opened, and holds nothing while locked."""

    def __init__(self, records: Mapping[str, VaultRecord]) -> None:
        self._records = dict(records)
        self._handle_id: str | None = None
        self._key: Any = None

    def unlock(self, handle_id: str, passphrase: str) -> bool:
        """Open one record. A wrong passphrase or a key that is not the account is a refusal."""
        self.forget()
        record = self._records.get(handle_id)
        if record is None or record.family != FAMILY_SVM:
            return False
        try:
            key = _solana_key(open_record(record, passphrase), record)
        except VaultStoreError:
            return False
        if key is None:
            return False
        self._handle_id, self._key = handle_id, key
        return True

    def forget(self) -> None:
        self._handle_id = None
        self._key = None

    def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
        if self._key is None or handle_id != self._handle_id:
            raise SignerTransportError(VAULT_LOCKED, "no key is unlocked for this handle")
        return SignerSignature(
            signature=self._key.sign(payload),
            fingerprint=self._records[handle_id].fingerprint,
        )


def _solana_key(secret: bytes, record: VaultRecord) -> Any:
    """The ed25519 key whose public half is the record's address, or ``None``.

    The vault seals a keypair, a bare seed or a BIP39 seed, and the last looks like the
    first. Each reading is tried and only the one that reproduces the recorded address and
    fingerprint is used, so a mislabelled record can never sign for another account.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    for seed in (secret[:32], _slip10(secret, _SOLANA_PATH)):
        if len(seed) != 32:
            continue
        key = Ed25519PrivateKey.from_private_bytes(seed)
        public = key.public_key().public_bytes_raw()
        if (
            base58_encode(public) == record.address
            and hashlib.sha256(public).hexdigest() == record.fingerprint
        ):
            return key
    return None


def _slip10(seed: bytes, path: tuple[int, ...]) -> bytes:
    """SLIP-0010 for ed25519, where every step is hardened."""
    node = hmac.new(b"ed25519 seed", seed, hashlib.sha512).digest()
    for index in path:
        data = b"\x00" + node[:32] + (index | 0x80000000).to_bytes(4, "big")
        node = hmac.new(node[32:], data, hashlib.sha512).digest()
    return node[:32]


def priority_fee_cap(environ: Mapping[str, str]) -> int:
    """The operator's own fee cap for this process. A request cannot carry another one."""
    raw = environ.get(PRIORITY_FEE_ENV, "").strip() or "0"
    if not raw.isascii() or not raw.isdigit():
        raise ValueError(f"{PRIORITY_FEE_ENV} must be a whole number of lamports")
    return int(raw)


def build_daemon(
    vault: Path, environ: Mapping[str, str], *, decoders: DecoderFactory
) -> VaultDaemon:
    """A locked daemon over one vault file. It refuses to start over an empty vault."""
    records = {record.id: record for record in EncryptedLocalVaultStore(path=vault).records()}
    if not records:
        raise ValueError("the vault file holds no key; import one first")
    transport = LocalKeyTransport(records)
    return VaultDaemon.from_env(
        transport,
        {
            record.id: PublicAccount(
                record.address, record.fingerprint, signable=record.family == FAMILY_SVM
            )
            for record in records.values()
        },
        unlock=transport.unlock,
        on_lock=transport.forget,
        decoders=decoders(priority_fee_cap(environ)),
        environ=environ,
    )


def forbid_core_dumps() -> None:
    """A crash must not write the unlocked key to disk. Platforms without the limit skip it."""
    try:
        import resource
    except ImportError:
        return
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


__all__ = [
    "PRIORITY_FEE_ENV",
    "DecoderFactory",
    "LocalKeyTransport",
    "build_daemon",
    "forbid_core_dumps",
    "priority_fee_cap",
]
