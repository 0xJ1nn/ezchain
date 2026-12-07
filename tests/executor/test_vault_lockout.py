# SPDX-License-Identifier: AGPL-3.0-or-later
"""A failed-unlock budget: repeated passphrase guesses lock the vault for a cooldown.

The inner store is a test-only stub with one known passphrase; no key exists here. The
clock is injected so the cooldown is exercised without sleeping.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import pytest

from ezchain_core import KeyHandle
from ezchain_executor import (
    LOCKOUT_SECONDS,
    MAX_UNLOCK_FAILURES,
    LockoutLocalVaultStore,
    VaultLockedOut,
    VaultStoreError,
    WrongVaultPassword,
)

PASSPHRASE = "this-is-a-test-vault-passphrase"
OWNER = "user:alice"
OTHER = "user:bob"


def handle() -> KeyHandle:
    return KeyHandle(
        handle_id="h-lockout-1",
        owner=OWNER,
        custody="local_vault",
        chain="solana",
        address="Wallet11111111111111111111111111111111111111",
        fingerprint=hashlib.sha256(b"public-only-test-material").hexdigest(),
    )


@dataclass
class FakeStore:
    """One known passphrase and a count of successful unlocks; no key material."""

    passphrase: str = field(default=PASSPHRASE, repr=False)
    unlocks: int = 0
    locked: list[str] = field(default_factory=list)

    def unlock(self, handle: KeyHandle, *, owner: str, passphrase: str) -> KeyHandle:
        if passphrase != self.passphrase:
            raise WrongVaultPassword()
        self.unlocks += 1
        return handle

    def import_key(self, material: str, **kwargs: object) -> KeyHandle:
        raise NotImplementedError

    def lock(self, owner: str) -> None:
        self.locked.append(owner)


@dataclass
class Clock:
    now: float = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def guarded(inner: FakeStore, clock: Clock) -> LockoutLocalVaultStore:
    return LockoutLocalVaultStore(inner, clock=clock)


def test_a_correct_passphrase_unlocks_below_the_limit() -> None:
    inner = FakeStore()
    vault = guarded(inner, Clock())
    assert vault.unlock(handle(), owner=OWNER, passphrase=PASSPHRASE) == handle()
    assert inner.unlocks == 1


def test_repeated_wrong_passphrases_lock_the_vault_even_for_the_right_one() -> None:
    inner = FakeStore()
    clock = Clock()
    vault = guarded(inner, clock)
    for _ in range(MAX_UNLOCK_FAILURES):
        with pytest.raises(WrongVaultPassword):
            vault.unlock(handle(), owner=OWNER, passphrase="wrong")
    with pytest.raises(VaultLockedOut):
        vault.unlock(handle(), owner=OWNER, passphrase=PASSPHRASE)
    assert inner.unlocks == 0


def test_the_lockout_expires_after_the_cooldown() -> None:
    inner = FakeStore()
    clock = Clock()
    vault = guarded(inner, clock)
    for _ in range(MAX_UNLOCK_FAILURES):
        with pytest.raises(WrongVaultPassword):
            vault.unlock(handle(), owner=OWNER, passphrase="wrong")
    clock.advance(LOCKOUT_SECONDS + 0.1)
    assert vault.unlock(handle(), owner=OWNER, passphrase=PASSPHRASE) == handle()


def test_a_success_resets_the_failure_count() -> None:
    inner = FakeStore()
    vault = guarded(inner, Clock())
    for _ in range(MAX_UNLOCK_FAILURES - 1):
        with pytest.raises(WrongVaultPassword):
            vault.unlock(handle(), owner=OWNER, passphrase="wrong")
    vault.unlock(handle(), owner=OWNER, passphrase=PASSPHRASE)
    # The budget starts again: one more failure is not a lockout.
    with pytest.raises(WrongVaultPassword):
        vault.unlock(handle(), owner=OWNER, passphrase="wrong")
    assert vault.unlock(handle(), owner=OWNER, passphrase=PASSPHRASE) == handle()


def test_the_budget_is_per_owner() -> None:
    inner = FakeStore()
    vault = guarded(inner, Clock())
    for _ in range(MAX_UNLOCK_FAILURES):
        with pytest.raises(WrongVaultPassword):
            vault.unlock(handle(), owner=OWNER, passphrase="wrong")
    # Another owner's handle is not locked out by alice's guesses.
    other = KeyHandle(
        handle_id="h-lockout-2",
        owner=OTHER,
        custody="local_vault",
        chain="solana",
        address="Wallet11111111111111111111111111111111111111",
        fingerprint=hashlib.sha256(b"public-only-test-material").hexdigest(),
    )
    assert vault.unlock(other, owner=OTHER, passphrase=PASSPHRASE) == other


def test_lock_does_not_clear_a_lockout() -> None:
    inner = FakeStore()
    vault = guarded(inner, Clock())
    for _ in range(MAX_UNLOCK_FAILURES):
        with pytest.raises(WrongVaultPassword):
            vault.unlock(handle(), owner=OWNER, passphrase="wrong")
    vault.lock(OWNER)
    assert inner.locked == [OWNER]
    with pytest.raises(VaultLockedOut):
        vault.unlock(handle(), owner=OWNER, passphrase=PASSPHRASE)


def test_the_lockout_error_and_repr_carry_no_passphrase() -> None:
    vault = guarded(FakeStore(), Clock())
    assert issubclass(VaultLockedOut, VaultStoreError)
    rendered = repr(vault) + str(VaultLockedOut())
    assert PASSPHRASE not in rendered
