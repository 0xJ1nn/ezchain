# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API's signing path through the executor's vault daemon.

The daemon owns the key. The socket client lives in ``ezchain_executor.daemon_client`` and
is re-exported here; the API configures it with the API's per-start secret, kept in a
``SecretStr`` on settings and redacted by the access log formatter. ``VaultDaemonSigner``
binds an approval to its prepared bytes before the daemon is contacted, and keeps only the
signature. No reply has a field a key could be stored in.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from ezchain_core import (
    CUSTODY_OWNER_MISMATCH,
    TRANSACTION_APPROVAL_MISMATCH,
    VAULT_SIGN_FAILED,
    VAULT_WATCH_ONLY,
    ApprovedIntent,
    KeyHandle,
    PreparedTransaction,
    SignedTransaction,
    verify_prepared_transaction,
)
from ezchain_executor import SigningRefused
from ezchain_executor.daemon_client import (
    BAD_ANSWER,
    DAEMON_ADDRESS_ENV,
    DAEMON_SECRET_ENV,
    DAEMON_SOCKET_ENV,
    MIN_DAEMON_SECRET_BYTES,
    OPERATOR_SECRET_ENV,
    UNAUTHORIZED,
    UNREACHABLE,
    DaemonAccount,
    DaemonSignature,
    DaemonStatus,
    VaultDaemonClient,
    VaultDaemonConfigRefused,
    VaultDaemonRefused,
)


@dataclass(frozen=True)
class VaultDaemonSigner:
    """The API's signing path: bind the intent, relay it, and keep only the signature.

    It repeats the binding check before the daemon is contacted (defence in depth behind
    the daemon's own), and it refuses a handle that is watch-only or belongs to another
    principal. The returned value has no field a key could live in.
    """

    client: VaultDaemonClient

    def sign(
        self,
        prepared: PreparedTransaction,
        approved: ApprovedIntent,
        handle: KeyHandle,
        *,
        unattended: bool = True,
        notional_usd: Decimal | None = None,
    ) -> SignedTransaction:
        code = verify_prepared_transaction(prepared, approved)
        if code is not None:
            raise SigningRefused(code)
        if not approved.actor or approved.actor != handle.owner:
            raise SigningRefused(CUSTODY_OWNER_MISMATCH)
        if approved.chain != handle.chain:
            raise SigningRefused(TRANSACTION_APPROVAL_MISMATCH)
        if not handle.signable:
            raise SigningRefused(VAULT_WATCH_ONLY)
        answer = self.client.sign_approved_transaction(
            handle.handle_id,
            prepared,
            approved,
            unattended=unattended,
            notional_usd=notional_usd,
        )
        if answer.fingerprint != handle.fingerprint:
            raise SigningRefused(VAULT_SIGN_FAILED)
        try:
            return SignedTransaction(
                raw=prepared.raw,
                signature=answer.signature,
                approved=approved,
                payload_digest=prepared.payload_digest,
            )
        except ValueError:
            raise SigningRefused(VAULT_SIGN_FAILED) from None


__all__ = [
    "BAD_ANSWER",
    "DAEMON_ADDRESS_ENV",
    "DAEMON_SECRET_ENV",
    "DAEMON_SOCKET_ENV",
    "DaemonAccount",
    "DaemonSignature",
    "DaemonStatus",
    "MIN_DAEMON_SECRET_BYTES",
    "OPERATOR_SECRET_ENV",
    "UNAUTHORIZED",
    "UNREACHABLE",
    "VaultDaemonClient",
    "VaultDaemonConfigRefused",
    "VaultDaemonRefused",
    "VaultDaemonSigner",
]
