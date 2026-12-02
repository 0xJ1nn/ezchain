# SPDX-License-Identifier: AGPL-3.0-or-later
"""Custody at the executor: one user's handle in, a signature out, or a typed refusal.

The key belongs to the user who added it. It is encrypted at rest under that user's
credential, addressed by an opaque handle that names its owner, and used only for that
owner's orders. The platform protects the key from everyone else — it never leaves this
boundary, no other principal can borrow the handle, no vendor sees it — and never pretends
to protect the user from their own decisions: the disclosure at key-add and at automation
opt-in is where that conversation happens (ADR-0040).

:class:`HardwareSignerVault` is the vendor-agnostic seam. It speaks one small interface,
:class:`SignerTransport`, and everything behind that interface — a USB device, a local
signer daemon on a unix socket, a remote signer — is interchangeable. Nothing here imports
a vendor SDK, holds a seed or logs a key: the only things that cross the seam are a handle
id, transaction bytes, a signature and a public fingerprint.

Fail closed: an unreachable signer, a person declining on the device, an unknown handle,
a locked vault, a watch-only handle or a device that answers for another key all produce
no signature and one stable code from :data:`ezchain_core.vault.VAULT_REASONS`.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Protocol, runtime_checkable

from ezchain_core import (
    CUSTODY_OWNER_MISMATCH,
    VAULT_APPROVAL_DENIED,
    VAULT_LOCKED,
    VAULT_SIGN_FAILED,
    VAULT_UNKNOWN_HANDLE,
    VAULT_UNREACHABLE,
    VAULT_WATCH_ONLY,
    ApprovedIntent,
    KeyHandle,
    PreparedTransaction,
    SignedTransaction,
    Vault,
    VaultRefused,
    VaultSignature,
    verify_prepared_transaction,
)
from ezchain_core.vault import SessionKey, SessionScope

from .signing import SigningRefused


class SignerTransportError(RuntimeError):
    """The signer layer could not or would not sign. ``code`` is a vault reason code."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


class SignerUnreachable(SignerTransportError):
    """The device or signer process did not answer."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(VAULT_UNREACHABLE, message)


class SignerApprovalDenied(SignerTransportError):
    """A person declined the transaction on the device."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(VAULT_APPROVAL_DENIED, message)


class SignerHandleUnknown(SignerTransportError):
    """The signer holds no key for that handle."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(VAULT_UNKNOWN_HANDLE, message)


class SignerLocked(SignerTransportError):
    """The signer is present but locked, so it will not sign."""

    def __init__(self, message: str | None = None) -> None:
        super().__init__(VAULT_LOCKED, message)


@dataclass(frozen=True)
class SignerSignature:
    """What a signer layer returns: the signature and the public key it belongs to.

    The fingerprint is a SHA-256 hash of the public key, so comparing it proves the device
    signed for the handle that was asked for without either side handling key material.
    """

    signature: bytes
    fingerprint: str


@runtime_checkable
class SignerTransport(Protocol):
    """The one call the executor makes into a signer process or a device.

    Implementations own the vendor-specific details (USB HID, a unix socket, a remote
    signer) and raise a :class:`SignerTransportError` subclass for every non-signature.
    They never return key material because there is nowhere to put it.
    """

    def sign(self, handle_id: str, payload: bytes) -> SignerSignature: ...


@dataclass(frozen=True)
class HardwareSignerVault:
    """The vault a user's handle is used through, over a swappable signer layer.

    ``owner`` is the authenticated principal whose order is being signed. A handle that
    belongs to someone else refuses with the same code as an unknown handle, so a caller
    cannot probe which handles exist. The signature that returns must name this handle's
    fingerprint; one for another key is refused rather than trusted.

    The executor never supplies ``owner`` itself: the pipeline passes the principal it took
    from the priced order, so this check is the last one behind the pipeline's own.
    """

    transport: SignerTransport

    def sign(
        self, prepared: PreparedTransaction, handle: KeyHandle, *, owner: str
    ) -> VaultSignature:
        if not owner or handle.owner != owner:
            raise VaultRefused(VAULT_UNKNOWN_HANDLE, "the handle does not belong to this user")
        if not handle.signable:
            raise VaultRefused(VAULT_WATCH_ONLY, "a watch-only handle cannot sign")
        if not isinstance(prepared.raw, bytes) or not prepared.raw:
            raise VaultRefused(VAULT_SIGN_FAILED, "there are no transaction bytes to sign")
        try:
            answer = self.transport.sign(handle.handle_id, prepared.raw)
        except SignerTransportError as exc:
            raise VaultRefused(exc.code) from None
        except Exception:  # noqa: BLE001 - a broken transport is a refusal, not a crash
            raise VaultRefused(VAULT_SIGN_FAILED) from None
        if answer.fingerprint != handle.fingerprint:
            raise VaultRefused(VAULT_SIGN_FAILED, "the signer answered for another key")
        if not answer.signature:
            raise VaultRefused(VAULT_SIGN_FAILED, "the signer returned no signature")
        return VaultSignature(
            handle_id=handle.handle_id,
            fingerprint=handle.fingerprint,
            signature=answer.signature,
        )


@dataclass(frozen=True)
class VaultTransactionSigner:
    """A :class:`~ezchain_core.signing.TransactionSigner` that signs through the vault.

    It binds the decoded bytes to the approval before the vault is touched (defence in
    depth behind the pipeline's own check), so a caller that skips the pipeline still
    cannot sign what was not approved. The handle it carries is what marks a pipeline as
    custody-backed: a non-paper pipeline refuses a signer without one.

    The owner is never constructor state. It is taken from the approval the pipeline built
    from the priced order, and a handle belonging to another principal refuses before the
    vault is called: an executor that trusted an owner field on itself could sign one
    user's order with another user's key.
    """

    vault: Vault
    handle: KeyHandle

    def sign(self, prepared: PreparedTransaction, approved: ApprovedIntent) -> SignedTransaction:
        code = verify_prepared_transaction(prepared, approved)
        if code is not None:
            raise SigningRefused(code)
        if not approved.actor or approved.actor != self.handle.owner:
            raise SigningRefused(CUSTODY_OWNER_MISMATCH)
        try:
            signed = self.vault.sign(prepared, self.handle, owner=approved.actor)
        except VaultRefused as exc:
            raise SigningRefused(exc.code) from None
        try:
            return SignedTransaction(
                raw=prepared.raw,
                signature=signed.signature,
                approved=approved,
                payload_digest=prepared.payload_digest,
            )
        except ValueError:
            raise SigningRefused(VAULT_SIGN_FAILED) from None

    @property
    def fingerprint(self) -> str:
        """The public fingerprint the ledger records for a fill (never a key)."""
        return self.handle.fingerprint


@runtime_checkable
class SessionKeyStore(Protocol):
    """Persistence for the public half of a session key.

    The secret never enters this interface: it stays in the OS keychain, reached through
    :class:`SignerTransport`. What is persisted here is the opaque handle, its scope and
    the spend counter, so a restart cannot widen a scope or reset a daily cap.
    """

    def put(self, key: SessionKey) -> None: ...

    def get(self, handle_id: str, owner: str) -> SessionKey | None: ...

    def all_for(self, owner: str) -> tuple[SessionKey, ...]: ...


class MemorySessionKeyStore:
    """An in-memory store for tests and for a single-process deployment seam."""

    def __init__(self) -> None:
        self._keys: dict[tuple[str, str], SessionKey] = {}

    def put(self, key: SessionKey) -> None:
        self._keys[(key.handle.handle_id, key.scope.owner)] = key

    def get(self, handle_id: str, owner: str) -> SessionKey | None:
        return self._keys.get((handle_id, owner))

    def all_for(self, owner: str) -> tuple[SessionKey, ...]:
        return tuple(key for (_, key_owner), key in self._keys.items() if key_owner == owner)


@dataclass(frozen=True)
class SessionKeyVault:
    """Signs unattended orders only inside the session key's scope.

    An agent or strategy supplies the quote's USD notional with each request. The scope is
    checked before the signer is touched. ``reserve`` records the spend in the same step,
    because an unattended order signs through the pipeline's own boundary and never reaches
    ``sign``; a refusal writes nothing, and an order that fails after authorization still
    counts against the day. Revocation is one operation and takes effect on the next request
    because the key is read each time.
    """

    store: SessionKeyStore
    transport: SignerTransport

    def create(self, handle: KeyHandle, scope: SessionScope) -> SessionKey:
        """Register a scope for an existing key handle; no secret is created here."""
        if not handle.signable:
            raise VaultRefused(VAULT_WATCH_ONLY, "a watch-only handle cannot hold a session key")
        key = SessionKey(handle=handle, scope=scope)
        self.store.put(key)
        return key

    def authorize(
        self,
        *,
        handle_id: str,
        owner: str,
        approved: ApprovedIntent,
        notional_usd: Decimal,
        now: datetime,
    ) -> SessionKey:
        """The key that may sign, or a typed refusal before any signer is called."""
        key = self.store.get(handle_id, owner)
        if key is None or not key.active(now):
            raise VaultRefused(
                VAULT_UNKNOWN_HANDLE, "the session key is unknown, expired or revoked"
            )
        code = key.scope.permits(approved, notional_usd=notional_usd, now=now)
        if code is not None:
            raise VaultRefused(code, "the order is outside the session key's scope")
        return key

    def reserve(
        self,
        *,
        handle_id: str,
        owner: str,
        approved: ApprovedIntent,
        notional_usd: Decimal,
        now: datetime,
    ) -> SessionKey:
        """Authorize, and record the spend in the same step.

        The pipeline signs through its own boundary, so ``sign`` never runs for an
        unattended order: without this, the per-day counter stayed at zero and the daily
        cap could not bind. Reading the key, checking it and writing the new counter is one
        synchronous call, so two orders in a row see each other's spend. A refusal raises
        before anything is written. An exit adds no risk and charges no budget; only a buy
        that passes the scope consumes the cap.
        """
        key = self.authorize(
            handle_id=handle_id,
            owner=owner,
            approved=approved,
            notional_usd=notional_usd,
            now=now,
        )
        if approved.side == "buy":
            self.store.put(replace(key, scope=key.scope.record(notional_usd=notional_usd, now=now)))
        return key

    def sign(
        self,
        prepared: PreparedTransaction,
        *,
        handle_id: str,
        owner: str,
        approved: ApprovedIntent,
        notional_usd: Decimal,
        now: datetime,
    ) -> VaultSignature:
        """Check the scope, sign through the OS-keychain transport, then record spend."""
        key = self.authorize(
            handle_id=handle_id,
            owner=owner,
            approved=approved,
            notional_usd=notional_usd,
            now=now,
        )
        if not key.handle.signable:
            raise VaultRefused(VAULT_WATCH_ONLY, "a watch-only handle cannot sign")
        answer = self.transport.sign(handle_id, prepared.raw)
        if answer.fingerprint != key.handle.fingerprint or not answer.signature:
            raise VaultRefused(VAULT_SIGN_FAILED, "the signer answered for another key")
        if approved.side == "buy":
            # An exit adds no risk and charges no budget, on this path as on ``reserve``.
            self.store.put(replace(key, scope=key.scope.record(notional_usd=notional_usd, now=now)))
        return VaultSignature(
            handle_id=handle_id,
            fingerprint=key.handle.fingerprint,
            signature=answer.signature,
        )

    def revoke(self, *, handle_id: str, owner: str, now: datetime) -> None:
        """Revoke in one step; the next request sees the change because it rereads the key."""
        key = self.store.get(handle_id, owner)
        if key is None:
            raise VaultRefused(VAULT_UNKNOWN_HANDLE, "the session key is unknown")
        self.store.put(replace(key, revoked_at=now))


__all__ = [
    "HardwareSignerVault",
    "MemorySessionKeyStore",
    "SessionKeyStore",
    "SessionKeyVault",
    "SignerApprovalDenied",
    "SignerHandleUnknown",
    "SignerLocked",
    "SignerSignature",
    "SignerTransport",
    "SignerTransportError",
    "SignerUnreachable",
    "VaultTransactionSigner",
]
