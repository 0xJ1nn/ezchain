# SPDX-License-Identifier: AGPL-3.0-or-later
"""OS-keychain storage for session-key material and CEX credentials.

The keychain holds secrets; this process holds only opaque references and public
fingerprints. Nothing here creates a key, and nothing here can sign without a caller-
supplied signer: the signer is the only place bytes become a signature, and it is injected
so tests use a test vector rather than a device or a real credential.

The `keyring` package is an optional, pinned extra (`requirements-keyring.lock`). It is
imported lazily, so importing this module never reaches the real keychain. Tests inject
:class:`InMemoryKeyringBackend` and never open a system keyring. Ownership is enforced by
the vault before a handle reaches this layer; the service name is a prefix plus the owner,
and the user name is the opaque handle, so one user's secret is not addressable by another
user's handle even if that handle id is known.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass
from typing import Protocol, cast, runtime_checkable

from ezchain_core import VAULT_SIGN_FAILED, VAULT_UNKNOWN_HANDLE, VaultRefused

from .vault import SignerSignature

SERVICE_PREFIX = "ezchain:"
SESSION_SERVICE = "session"


@runtime_checkable
class KeyringBackend(Protocol):
    """The narrow part of a keyring backend this vault uses."""

    def get_password(self, service: str, username: str) -> str | None: ...

    def set_password(self, service: str, username: str, password: str) -> None: ...

    def delete_password(self, service: str, username: str) -> None: ...


class InMemoryKeyringBackend:
    """A keyring for tests, holding only obviously-invalid test vectors."""

    def __init__(self) -> None:
        self._secrets: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, username: str) -> str | None:
        return self._secrets.get((service, username))

    def set_password(self, service: str, username: str, password: str) -> None:
        self._secrets[(service, username)] = password

    def delete_password(self, service: str, username: str) -> None:
        self._secrets.pop((service, username), None)


class OsKeyringBackend:
    """The real OS keychain, imported only when a deployment asks for it."""

    def __init__(self) -> None:
        import keyring  # type: ignore[import-not-found]  # optional pinned extra: ezchain-api[keyring]

        self._keyring: KeyringBackend = cast(KeyringBackend, keyring)

    def get_password(self, service: str, username: str) -> str | None:
        return self._keyring.get_password(service, username)

    def set_password(self, service: str, username: str, password: str) -> None:
        self._keyring.set_password(service, username, password)

    def delete_password(self, service: str, username: str) -> None:
        self._keyring.delete_password(service, username)


@dataclass(frozen=True)
class SecretRef:
    """Where a secret lives and its public fingerprint; never the secret itself."""

    service: str
    username: str
    fingerprint: str


def _service(kind: str, owner: str) -> str:
    if not owner or not kind:
        raise VaultRefused(VAULT_UNKNOWN_HANDLE, "a keychain service needs a kind and an owner")
    return f"{SERVICE_PREFIX}{kind}:{owner}"


def _encode(secret: bytes) -> str:
    return base64.b64encode(secret).decode("ascii")


def _decode(stored: str) -> bytes:
    try:
        return base64.b64decode(stored, validate=True)
    except (binascii.Error, ValueError):
        raise VaultRefused(VAULT_SIGN_FAILED, "the stored keychain value is unreadable") from None


@dataclass(frozen=True)
class KeychainSecretStore:
    """Store and read secret bytes by opaque handle, through a keyring backend.

    The public fingerprint is supplied by the caller from the key handle, never derived
    from the secret here: it identifies the public key the vault will compare against.
    A value that cannot be decoded refuses; a missing value is reported as missing, never
    as an empty or zero secret.
    """

    backend: KeyringBackend
    kind: str

    def put(self, *, handle_id: str, owner: str, secret: bytes, fingerprint: str) -> SecretRef:
        if not handle_id or not isinstance(secret, bytes) or not secret:
            raise VaultRefused(VAULT_SIGN_FAILED, "there are no secret bytes to store")
        service = _service(self.kind, owner)
        self.backend.set_password(service, handle_id, _encode(secret))
        return SecretRef(
            service=service,
            username=handle_id,
            fingerprint=fingerprint,
        )

    def read(self, *, handle_id: str, owner: str) -> bytes:
        if not handle_id:
            raise VaultRefused(VAULT_UNKNOWN_HANDLE, "a keychain read needs a handle")
        stored = self.backend.get_password(_service(self.kind, owner), handle_id)
        if stored is None:
            raise VaultRefused(VAULT_UNKNOWN_HANDLE, "no secret is held for this handle")
        return _decode(stored)

    def delete(self, *, handle_id: str, owner: str) -> None:
        if not handle_id:
            raise VaultRefused(VAULT_UNKNOWN_HANDLE, "a keychain delete needs a handle")
        self.backend.delete_password(_service(self.kind, owner), handle_id)


@runtime_checkable
class SecretSigner(Protocol):
    """Turn keychain bytes and a payload into a signature, with a public fingerprint."""

    def __call__(self, secret: bytes, payload: bytes) -> SignerSignature: ...


@dataclass(frozen=True)
class BoundKeychainSignerTransport:
    """A signer transport bound to one owner and one handle.

    The vault has already checked that the handle belongs to this owner. Binding both here
    means the narrow ``sign(handle_id, payload)`` interface cannot be pointed at another
    user's secret by a caller that guesses a handle id.
    """

    store: KeychainSecretStore
    signer: SecretSigner
    owner: str
    handle_id: str

    def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
        if handle_id != self.handle_id:
            raise VaultRefused(VAULT_UNKNOWN_HANDLE, "this transport is bound to another handle")
        if not isinstance(payload, bytes) or not payload:
            raise VaultRefused(VAULT_SIGN_FAILED, "there are no transaction bytes to sign")
        secret = self.store.read(handle_id=self.handle_id, owner=self.owner)
        return self.signer(secret, payload)


@runtime_checkable
class CexCredentialLike(Protocol):
    """The public shape of a CEX credential; no secret field exists on it."""

    @property
    def venue(self) -> str: ...

    @property
    def owner(self) -> str: ...

    @property
    def key_reference(self) -> str: ...

    @property
    def fingerprint(self) -> str: ...


@dataclass(frozen=True)
class CexKeychainStore:
    """CEX API credentials: a public reference here, the secret in the OS keychain.

    ``put(credential, secret=...)`` writes the secret under a service scoped to the venue
    and owner and returns a :class:`SecretRef`; ``get`` reads the secret back, because the
    executor's venue adapter is the one place that needs the bytes to sign a request. This
    is a CEX-oriented store for a later adapter, not the ``CexKeyStore`` port that the CEX
    branch defines: the port's ``put``/``get`` take no ``secret`` or ``reference`` keyword,
    so wiring this class as that port would raise rather than silently pass. Withdrawal
    permission is checked by the vault at setup, not by this store.
    """

    backend: KeyringBackend

    def put(self, credential: CexCredentialLike, *, secret: str) -> SecretRef:
        if not secret:
            raise VaultRefused(VAULT_SIGN_FAILED, "there are no credential bytes to store")
        service = _service(f"cex:{credential.venue}", credential.owner)
        self.backend.set_password(service, credential.key_reference, secret)
        return SecretRef(
            service=service,
            username=credential.key_reference,
            fingerprint=credential.fingerprint,
        )

    def get(self, venue: str, owner: str, *, reference: str) -> str | None:
        if not venue or not owner or not reference:
            return None
        return self.backend.get_password(_service(f"cex:{venue}", owner), reference)

    def delete(self, venue: str, owner: str, *, reference: str) -> None:
        self.backend.delete_password(_service(f"cex:{venue}", owner), reference)


__all__ = [
    "BoundKeychainSignerTransport",
    "CexCredentialLike",
    "CexKeychainStore",
    "InMemoryKeyringBackend",
    "KeychainSecretStore",
    "KeyringBackend",
    "OsKeyringBackend",
    "SecretRef",
    "SecretSigner",
]
