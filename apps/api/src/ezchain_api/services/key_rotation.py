# SPDX-License-Identifier: AGPL-3.0-or-later
"""Authenticated rotation and revocation with a durable audit line.

Rotation and revocation are Red actions (SAFETY.md §1). The executor's
:class:`~ezchain_executor.KeyRotationRegistry` owns the state machine; this module is the
API edge around it. It mints the grant only after the caller's admin scope check, writes
the audit line to the database before the key moves, and refuses to re-register a handle
that the audit table says was ever revoked.

The registry itself is process state. A request names the current public handle, which is
re-registered after a restart; the audit table is the durable half, so a revoked key stays
revoked across processes even though the in-memory set is rebuilt.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ezchain_core import (
    VAULT_SIGN_FAILED,
    KeyHandle,
    PreparedTransaction,
    Vault,
    VaultRefused,
    VaultSignature,
)
from ezchain_executor import (
    KeyRotationRegistry,
    RedActionGrant,
    RotationRecord,
    RotationRefused,
    VaultTransactionSigner,
)

from ..models import KeyRotationAuditRow, new_id


def _text(line: Mapping[str, Any], name: str) -> str:
    value = line.get(name)
    if not isinstance(value, str) or not value:
        raise RotationRefused("bad_request", f"the audit line is missing {name}")
    return value


def _optional(line: Mapping[str, Any], name: str) -> str | None:
    value = line.get(name)
    if value is None:
        return None
    if not isinstance(value, str):
        raise RotationRefused("bad_request", f"the audit line has an invalid {name}")
    return value


def _moment(line: Mapping[str, Any]) -> datetime:
    value = line.get("recorded_at")
    if not isinstance(value, str):
        raise RotationRefused("bad_request", "the audit line is missing recorded_at")
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        raise RotationRefused("bad_request", "the audit line has an invalid recorded_at") from None


@dataclass(frozen=True)
class DatabaseAuditSink:
    """Append one rotation line to the database, committed before the key moves.

    It opens its own session so a request that later refuses cannot roll the evidence
    back. The table is append-only at the ORM seam; there is no update or delete path.
    """

    session_factory: Callable[[], Session]

    def append(self, line: Mapping[str, Any]) -> None:
        row = KeyRotationAuditRow(
            id=new_id(),
            action=_text(line, "action"),
            owner=_text(line, "owner"),
            actor=_text(line, "actor"),
            reason=_text(line, "reason"),
            recorded_at=_moment(line),
            old_handle_id=_optional(line, "old_handle_id"),
            old_fingerprint=_optional(line, "old_fingerprint"),
            new_handle_id=_optional(line, "new_handle_id"),
            new_fingerprint=_optional(line, "new_fingerprint"),
        )
        with self.session_factory() as session:
            session.add(row)
            session.commit()


@dataclass
class KeyRotationService:
    """The API's one path for a Red key action.

    ``vault`` is the executor vault the registry signs through. It is optional because a
    deployment may wire rotation and its audit before a signing client exists; asking for
    a signer without one is a typed refusal, never a silent no-op.
    """

    session_factory: Callable[[], Session]
    vault: Vault | None = None
    _registry: KeyRotationRegistry = field(init=False, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        sink = DatabaseAuditSink(self.session_factory)
        vault = self.vault if self.vault is not None else _UnavailableVault()
        self._registry = KeyRotationRegistry(vault, sink)

    def register(self, handle: KeyHandle) -> None:
        """Make an owned handle active, unless the audit table says it was revoked.

        The in-memory registry only knows this process's history. The database check is
        what keeps a handle revoked after a restart, when the set has been rebuilt from
        nothing.
        """
        with self._lock:
            with self.session_factory() as session:
                if _was_revoked(session, handle.handle_id):
                    raise RotationRefused(
                        "key_revoked", "a revoked handle cannot become active again"
                    )
            self._registry.register(handle)

    def current(self, owner: str) -> KeyHandle | None:
        with self._lock:
            return self._registry.current(owner)

    def signer(self, owner: str) -> VaultTransactionSigner:
        if self.vault is None:
            raise RotationRefused("no_signing_client", "this API has no vault signing client")
        with self._lock:
            return self._registry.signer(owner)

    def rotate(
        self,
        *,
        actor: str,
        admin: bool,
        owner: str,
        current: KeyHandle,
        new: KeyHandle,
        reason: str,
    ) -> RotationRecord:
        """Mint the Red grant from the admin check, then rotate the active key."""
        grant = RedActionGrant.for_authenticated_admin(
            actor=actor, action="rotate_signing_key", admin=admin
        )
        with self._lock:
            self._ensure_current(owner, current)
            return self._registry.rotate(owner, new, grant=grant, reason=reason)

    def revoke(
        self, *, actor: str, admin: bool, owner: str, current: KeyHandle, reason: str
    ) -> RotationRecord:
        """Mint the Red grant from the admin check, then stop the active key."""
        grant = RedActionGrant.for_authenticated_admin(
            actor=actor, action="revoke_signing_key", admin=admin
        )
        with self._lock:
            self._ensure_current(owner, current)
            return self._registry.revoke(owner, grant=grant, reason=reason)

    def audit_lines(self, limit: int = 50) -> list[KeyRotationAuditRow]:
        """The durable history, newest first."""
        with self.session_factory() as session:
            return list(
                session.scalars(
                    select(KeyRotationAuditRow)
                    .order_by(KeyRotationAuditRow.recorded_at.desc())
                    .limit(limit)
                )
            )

    def _ensure_current(self, owner: str, current: KeyHandle) -> None:
        """Re-register the named key after a restart, or refuse a stale name."""
        if current.owner != owner:
            raise RotationRefused("not_authorized", "the key belongs to another owner")
        existing = self._registry.current(owner)
        if existing is None:
            with self.session_factory() as session:
                if _was_revoked(session, current.handle_id):
                    raise RotationRefused(
                        "key_revoked", "a revoked handle cannot become active again"
                    )
            self._registry.register(current)
        elif existing.handle_id != current.handle_id:
            raise RotationRefused("not_authorized", "the named key is not the active key")


def _was_revoked(session: Session, handle_id: str) -> bool:
    return (
        session.scalar(
            select(KeyRotationAuditRow.id)
            .where(KeyRotationAuditRow.old_handle_id == handle_id)
            .limit(1)
        )
        is not None
    )


@dataclass(frozen=True)
class _UnavailableVault:
    """A vault that refuses every signature: no signing client is wired in this API."""

    def sign(
        self, prepared: PreparedTransaction, handle: KeyHandle, *, owner: str
    ) -> VaultSignature:
        raise VaultRefused(VAULT_SIGN_FAILED, "this API has no vault signing client")


__all__ = ["DatabaseAuditSink", "KeyRotationService"]
