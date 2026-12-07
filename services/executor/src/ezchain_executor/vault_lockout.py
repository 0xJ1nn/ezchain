# SPDX-License-Identifier: AGPL-3.0-or-later
"""A failed-unlock budget in front of a local vault.

A passphrase guess is cheap, so an unlock that can be retried without limit is a weak
credential. This guard counts consecutive wrong-passphrase attempts per owner and, at the
limit, refuses every unlock for a cooldown even when the passphrase is right. A success
clears the count; a cooldown that has expired starts a fresh budget. It stores only owner
strings, counts and monotonic timestamps: no passphrase, key or ciphertext reaches it.

The clock is injected so a test can exercise the cooldown without sleeping. A lock is not
an unlock: locking the vault does not clear a lockout.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ezchain_core import KeyHandle

from .vault_local import LocalVaultStore, VaultStoreError, WrongVaultPassword

MAX_UNLOCK_FAILURES = 5
LOCKOUT_SECONDS = 60.0
LOCKED_OUT_MESSAGE = "too many failed unlocks; the vault is locked out for now"


class VaultLockedOut(VaultStoreError):
    """The failed-unlock budget is exhausted; the cooldown has not elapsed."""

    def __init__(self) -> None:
        super().__init__(LOCKED_OUT_MESSAGE)


@dataclass
class LockoutLocalVaultStore:
    """Count failed unlocks for an inner store and refuse during the cooldown.

    It implements the store's three operations and forwards anything else to the store it
    guards, so a later addition to the protocol (first-run creation is one) is not hidden
    behind this wrapper.
    """

    inner: LocalVaultStore
    max_failures: int = MAX_UNLOCK_FAILURES
    lockout_seconds: float = LOCKOUT_SECONDS
    clock: Callable[[], float] = field(default=time.monotonic, repr=False, compare=False)
    _failures: dict[str, int] = field(default_factory=dict, init=False, repr=False, compare=False)
    _locked_until: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if self.max_failures < 1:
            raise ValueError("a lockout needs at least one allowed attempt")
        if self.lockout_seconds <= 0:
            raise ValueError("a lockout needs a positive cooldown")

    def _refuse_while_locked(self, owner: str) -> None:
        until = self._locked_until.get(owner)
        if until is None:
            return
        if self.clock() < until:
            raise VaultLockedOut()
        self._locked_until.pop(owner, None)
        self._failures.pop(owner, None)

    def unlock(self, handle: KeyHandle, *, owner: str, passphrase: str) -> KeyHandle:
        self._refuse_while_locked(owner)
        try:
            result = self.inner.unlock(handle, owner=owner, passphrase=passphrase)
        except WrongVaultPassword:
            failures = self._failures.get(owner, 0) + 1
            self._failures[owner] = failures
            if failures >= self.max_failures:
                self._locked_until[owner] = self.clock() + self.lockout_seconds
            raise
        self._failures.pop(owner, None)
        return result

    def import_key(self, material: str, **kwargs: Any) -> KeyHandle:
        return self.inner.import_key(material, **kwargs)

    def lock(self, owner: str) -> None:
        self.inner.lock(owner)

    def __getattr__(self, name: str) -> Any:
        if name == "inner":
            raise AttributeError(name)
        return getattr(self.inner, name)


__all__ = [
    "LOCKED_OUT_MESSAGE",
    "LOCKOUT_SECONDS",
    "MAX_UNLOCK_FAILURES",
    "LockoutLocalVaultStore",
    "VaultLockedOut",
]
