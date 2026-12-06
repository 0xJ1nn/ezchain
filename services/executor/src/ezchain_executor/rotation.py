# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rotation and revocation on the signing path, with an audit line per change.

A key that is replaced must stop signing the moment the replacement is recorded, while a
position it opened stays settleable by the new key. This module keeps the active handle
per owner, the handles that may no longer sign, and an appended audit record. It never
holds key material: the vault stays behind :class:`~ezchain_core.vault.Vault`, and the
signer it hands out checks liveness at sign time, so a signer built before a rotation
refuses afterwards.

Rotation and revocation are Red actions (SAFETY.md §1). The executor cannot verify a
bearer token, so the caller mints a :class:`RedActionGrant` only from an authenticated
admin path; without a grant, every rotation and revocation refuses.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from ezchain_core import (
    VAULT_UNKNOWN_HANDLE,
    KeyHandle,
    PreparedTransaction,
    Vault,
    VaultRefused,
    VaultSignature,
    is_fingerprint,
    utcnow,
)

from .vault import VaultTransactionSigner

RED_ACTIONS: tuple[str, ...] = ("rotate_signing_key", "revoke_signing_key")


class RotationRefused(RuntimeError):
    """The key change was refused. ``error`` is a fixed, lowercase transport token."""

    def __init__(self, error: str, message: str | None = None) -> None:
        super().__init__(message or error)
        self.error = error


@runtime_checkable
class AuditSink(Protocol):
    """Where a rotation line goes. A line is public metadata, never a key."""

    def append(self, line: Mapping[str, Any]) -> None: ...


@dataclass
class MemoryAuditLog:
    """An append-only audit list for one process; production injects a durable sink."""

    lines: list[dict[str, Any]] = field(default_factory=list)

    def append(self, line: Mapping[str, Any]) -> None:
        self.lines.append(dict(line))


@dataclass(frozen=True)
class RedActionGrant:
    """Proof that an authenticated admin asked for one Red key action.

    The API mints this only after the ``admin`` scope check; the executor treats its
    presence as that authorisation and never invents one. ``action`` is one of
    :data:`RED_ACTIONS` so a rotate grant cannot revoke and a revoke grant cannot rotate.
    """

    actor: str
    action: str
    granted_at: datetime

    def __post_init__(self) -> None:
        if not self.actor:
            raise RotationRefused("not_authorized", "a Red action is attributed to a person")
        if self.action not in RED_ACTIONS:
            raise RotationRefused("not_authorized", "the grant names an unknown Red action")

    @classmethod
    def for_authenticated_admin(
        cls, *, actor: str, action: str, admin: bool, at: datetime | None = None
    ) -> RedActionGrant:
        """Mint a grant, refusing when the caller did not pass the admin scope check."""
        if not admin:
            raise RotationRefused("not_authorized", "a Red key action needs the admin scope")
        return cls(actor=actor, action=action, granted_at=at or utcnow())


@dataclass(frozen=True)
class RotationRecord:
    """One audit line: what changed, for whom, by whom, and the two public fingerprints."""

    action: str
    owner: str
    actor: str
    reason: str
    recorded_at: datetime
    old_handle_id: str | None = None
    old_fingerprint: str | None = None
    new_handle_id: str | None = None
    new_fingerprint: str | None = None

    def __post_init__(self) -> None:
        if self.action not in RED_ACTIONS:
            raise RotationRefused("bad_request", "the record names an unknown action")
        if not self.owner or not self.actor or not self.reason:
            raise RotationRefused("bad_request", "a rotation record needs its facts")
        for value in (self.old_fingerprint, self.new_fingerprint):
            if value is not None and not is_fingerprint(value):
                raise RotationRefused("bad_request", "a rotation records fingerprints, never keys")

    def to_audit_line(self) -> dict[str, Any]:
        """The public line an audit sink appends. There is no field a key could enter."""
        return {
            "action": self.action,
            "owner": self.owner,
            "actor": self.actor,
            "reason": self.reason,
            "recorded_at": self.recorded_at.isoformat(),
            "old_handle_id": self.old_handle_id,
            "old_fingerprint": self.old_fingerprint,
            "new_handle_id": self.new_handle_id,
            "new_fingerprint": self.new_fingerprint,
        }


@dataclass(frozen=True)
class _LiveVault:
    """A vault that consults the registry on every signature, after a rotation too."""

    registry: KeyRotationRegistry
    vault: Vault

    def sign(
        self, prepared: PreparedTransaction, handle: KeyHandle, *, owner: str
    ) -> VaultSignature:
        if not self.registry.is_active(handle):
            raise VaultRefused(VAULT_UNKNOWN_HANDLE, "the key is not the active signing key")
        return self.vault.sign(prepared, handle, owner=owner)


@dataclass
class KeyRotationRegistry:
    """The active signing key per owner, the revoked set, and an audit line per change.

    ``register`` adds the key an owner already imported. ``rotate`` replaces it while the
    old handle becomes unsignable; ``revoke`` stops it without a replacement. The signer
    is built over a vault that checks liveness at sign time, so an object created before a
    rotation cannot sign after it.
    """

    vault: Vault
    audit: AuditSink
    _current: dict[str, KeyHandle] = field(default_factory=dict, init=False)
    _revoked: set[str] = field(default_factory=set, init=False)

    def register(self, handle: KeyHandle) -> None:
        """Make an already-owned handle the active key for its owner."""
        if not handle.signable:
            raise RotationRefused("not_signable", "a watch-only handle cannot be an active key")
        if handle.handle_id in self._revoked:
            raise RotationRefused("key_revoked", "a revoked handle cannot become active again")
        self._current[handle.owner] = handle

    def current(self, owner: str) -> KeyHandle | None:
        return self._current.get(owner)

    def is_active(self, handle: KeyHandle) -> bool:
        """True only for the owner's current, non-revoked, signable handle."""
        if handle.handle_id in self._revoked or not handle.signable:
            return False
        current = self._current.get(handle.owner)
        return current is not None and current.handle_id == handle.handle_id

    def signer(self, owner: str) -> VaultTransactionSigner:
        """A signer for the owner's active key; refuses when there is none."""
        handle = self._current.get(owner)
        if handle is None:
            raise RotationRefused("no_active_key", "this owner has no active signing key")
        return VaultTransactionSigner(
            vault=_LiveVault(registry=self, vault=self.vault), handle=handle
        )

    def rotate(
        self,
        owner: str,
        new_handle: KeyHandle,
        *,
        grant: RedActionGrant,
        reason: str,
        at: datetime | None = None,
    ) -> RotationRecord:
        """Replace the active key, then refuse every signature by the old one."""
        _require_grant(grant, "rotate_signing_key")
        old = self._current.get(owner)
        if old is None:
            raise RotationRefused("no_active_key", "this owner has no active signing key")
        if not reason.strip():
            raise RotationRefused("bad_request", "a rotation needs a reason")
        if new_handle.owner != owner:
            raise RotationRefused("not_authorized", "the new key belongs to another owner")
        if new_handle.chain != old.chain:
            raise RotationRefused("chain_mismatch", "a rotation stays on the same chain")
        if not new_handle.signable:
            raise RotationRefused("not_signable", "a watch-only handle cannot sign")
        if new_handle.fingerprint == old.fingerprint:
            raise RotationRefused("same_key", "a rotation needs a different key")

        record = RotationRecord(
            action="rotate_signing_key",
            owner=owner,
            actor=grant.actor,
            reason=reason.strip(),
            recorded_at=at or utcnow(),
            old_handle_id=old.handle_id,
            old_fingerprint=old.fingerprint,
            new_handle_id=new_handle.handle_id,
            new_fingerprint=new_handle.fingerprint,
        )
        # The audit line is written before the active key moves: a sink that refuses
        # leaves the old key in service rather than rotating without evidence.
        self.audit.append(record.to_audit_line())
        self._current[owner] = new_handle
        self._revoked.add(old.handle_id)
        return record

    def revoke(
        self,
        owner: str,
        *,
        grant: RedActionGrant,
        reason: str,
        at: datetime | None = None,
    ) -> RotationRecord:
        """Stop the active key from signing without naming a replacement."""
        _require_grant(grant, "revoke_signing_key")
        old = self._current.get(owner)
        if old is None:
            raise RotationRefused("no_active_key", "this owner has no active signing key")
        if not reason.strip():
            raise RotationRefused("bad_request", "a revocation needs a reason")
        record = RotationRecord(
            action="revoke_signing_key",
            owner=owner,
            actor=grant.actor,
            reason=reason.strip(),
            recorded_at=at or utcnow(),
            old_handle_id=old.handle_id,
            old_fingerprint=old.fingerprint,
        )
        # Evidence first: a sink that refuses leaves the key active, not silently revoked.
        self.audit.append(record.to_audit_line())
        self._current.pop(owner, None)
        self._revoked.add(old.handle_id)
        return record


def _require_grant(grant: RedActionGrant, action: str) -> None:
    if grant.action != action:
        raise RotationRefused("not_authorized", "the grant names a different Red action")


def audit_line_json(record: RotationRecord) -> str:
    """The canonical one-line JSON an operator log can append."""
    return json.dumps(record.to_audit_line(), sort_keys=True, separators=(",", ":"))


__all__ = [
    "RED_ACTIONS",
    "AuditSink",
    "KeyRotationRegistry",
    "MemoryAuditLog",
    "RedActionGrant",
    "RotationRecord",
    "RotationRefused",
    "audit_line_json",
]
