# SPDX-License-Identifier: AGPL-3.0-or-later
"""CEX credentials: an opaque keychain reference and a trade-only gate.

The user's exchange API key stays in the OS keychain. This module sees only an opaque
reference and a public fingerprint, never a secret. Withdrawal permission is observed at
setup: when it is enabled, or when the platform could not read it, the user gets a warning
at the place they are adding the key. That warning never blocks a trade, and it never turns
an unknown permission into a pass — the vault refuses anything but a trade operation.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

from ezchain_core import VAULT_APPROVAL_DENIED, VAULT_UNKNOWN_HANDLE, VaultRefused
from ezchain_core.reason_codes import (
    CEX_WITHDRAWAL_PERMISSION_ENABLED,
    CEX_WITHDRAWAL_PERMISSION_UNKNOWN,
)
from ezchain_core.vault import CexCredential, CexSetupNotice

# Only trade operations are representable here. There is no withdraw method to call and no
# string a caller could pass to reach one: the type itself is the first gate.
CexOperation = Literal["trade"]


@runtime_checkable
class CexKeyStore(Protocol):
    """Persistence for public credential references; no key material crosses it."""

    def put(self, credential: CexCredential) -> None: ...

    def get(self, venue: str, owner: str) -> CexCredential | None: ...


class MemoryCexKeyStore:
    """An in-memory store for tests and single-process wiring only.

    It is module-level mutable state with no durability and no cross-process visibility, so
    two API workers would disagree about whether a credential exists. Do not wire it into a
    deployment: a real install needs a durable store before this flow leaves tests.
    """

    def __init__(self) -> None:
        self._credentials: dict[tuple[str, str], CexCredential] = {}

    def put(self, credential: CexCredential) -> None:
        self._credentials[(credential.venue, credential.owner)] = credential

    def get(self, venue: str, owner: str) -> CexCredential | None:
        return self._credentials.get((venue, owner))


@dataclass(frozen=True)
class CexKeyVault:
    """Register credentials with a warning, then allow only trade operations."""

    store: CexKeyStore

    def register(self, credential: CexCredential) -> tuple[CexSetupNotice, ...]:
        """Store the reference and return warnings for the user at setup time."""
        notices: list[CexSetupNotice] = []
        if credential.can_withdraw is True:
            notices.append(
                CexSetupNotice(
                    code=CEX_WITHDRAWAL_PERMISSION_ENABLED,
                    message=(
                        "This key can withdraw funds. Remove withdrawal permission or use a "
                        "trade-only key; ezCHAIN will still never call a withdrawal."
                    ),
                )
            )
        elif credential.can_withdraw is None:
            notices.append(
                CexSetupNotice(
                    code=CEX_WITHDRAWAL_PERMISSION_UNKNOWN,
                    message=(
                        "Withdrawal permission could not be read. Use a trade-only key; "
                        "unknown is never treated as safe."
                    ),
                )
            )
        self.store.put(credential)
        return tuple(notices)

    def authorize(self, venue: str, owner: str, *, operation: CexOperation) -> CexCredential:
        """The credential for a trade, or a refusal before any request is built."""
        credential = self.store.get(venue, owner)
        if credential is None:
            raise VaultRefused(VAULT_UNKNOWN_HANDLE, "no credential for this venue and user")
        if operation != "trade":
            # Defensive: the type already prevents another operation, but a caller from
            # untyped code must not reach a venue with a key it was not authorised for.
            raise VaultRefused(VAULT_APPROVAL_DENIED, "this credential is trade-only")
        return credential
