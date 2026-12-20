# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API's client for the executor's vault daemon.

The daemon owns the key. This process builds a request, authenticates it with the
per-start secret, and receives a signature, a public address or a status. There is no
operation that returns a key, a seed or a passphrase, and no field in the replies here
where one could be stored.

The transport is the user-owned unix socket, or loopback when the deployment supplies an
address. The secret is generated for one daemon start, read from the environment, kept in
a ``SecretStr`` on settings, excluded from this client's repr and redacted by the access
log formatter. It is never written to a file.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import ipaddress
import json
import os
import secrets
import socket
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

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

DAEMON_SECRET_ENV = "EZCHAIN_VAULT_DAEMON_SECRET"
OPERATOR_SECRET_ENV = "EZCHAIN_VAULT_OPERATOR_SECRET"
DAEMON_SOCKET_ENV = "EZCHAIN_VAULT_DAEMON_SOCKET"
DAEMON_ADDRESS_ENV = "EZCHAIN_VAULT_DAEMON_ADDRESS"
MIN_DAEMON_SECRET_BYTES = 32
MAX_ANSWER_BYTES = 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 10.0

# Transport-level refusals, the same vocabulary the daemon answers with. No request value
# is ever echoed in a message.
UNAUTHORIZED = "unauthorized"
UNREACHABLE = "unreachable"
BAD_ANSWER = "bad_answer"


class VaultDaemonConfigRefused(ValueError):
    """The client was configured without a per-start secret or a single transport."""


class VaultDaemonRefused(RuntimeError):
    """A daemon request was refused or could not be completed.

    ``error`` is one of the daemon's transport tokens; ``reason`` carries a reason code
    when the daemon refused a signing request specifically. The message is fixed and
    carries no request value, so it can be logged as-is.
    """

    def __init__(self, error: str, reason: str | None = None) -> None:
        super().__init__(error)
        self.error = error
        self.reason = reason


@dataclass(frozen=True)
class DaemonStatus:
    """Whether the daemon is ready, the public handles it knows, and whether it is unlocked."""

    ready: bool
    operations: tuple[str, ...]
    accounts: tuple[str, ...]
    unlocked: bool


@dataclass(frozen=True)
class DaemonAccount:
    """The public facts behind one opaque handle: an address and a fingerprint."""

    handle_id: str
    address: str
    fingerprint: str


@dataclass(frozen=True)
class DaemonSignature:
    """A signature and the public fingerprint of the key that produced it."""

    handle_id: str
    fingerprint: str
    signature: bytes


@dataclass(frozen=True)
class VaultDaemonClient:
    """The daemon's operations, over one authenticated transport.

    ``secret`` is the per-start credential both sides were given; it is excluded from the
    repr so a log line or a traceback cannot print it. The API's secret cannot unlock the
    vault or change a scope: the daemon answers those only to the operator's secret, which
    :meth:`for_operator` reads on the host. Exactly one of ``socket_path`` and
    ``address`` names the transport.
    """

    secret: bytes = field(repr=False)
    socket_path: Path | None = None
    address: str | None = None
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

    def __post_init__(self) -> None:
        if not isinstance(self.secret, bytes) or len(self.secret) < MIN_DAEMON_SECRET_BYTES:
            raise VaultDaemonConfigRefused(
                f"{DAEMON_SECRET_ENV} must hold at least {MIN_DAEMON_SECRET_BYTES} bytes"
            )
        if (self.socket_path is None) == (self.address is None):
            raise VaultDaemonConfigRefused(
                f"exactly one of {DAEMON_SOCKET_ENV} and {DAEMON_ADDRESS_ENV} is required"
            )
        if self.address is not None:
            parts = _address_parts(self.address)
            if parts is not None and not _is_loopback(parts[0]):
                raise VaultDaemonConfigRefused(f"{DAEMON_ADDRESS_ENV} must name a loopback address")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> VaultDaemonClient:
        """Read this start's API secret and transport; a blank secret refuses."""
        return cls._from_env(DAEMON_SECRET_ENV, environ)

    @classmethod
    def for_operator(cls, environ: Mapping[str, str] | None = None) -> VaultDaemonClient:
        """The host operator's client: it alone may unlock and set or revoke a scope."""
        return cls._from_env(OPERATOR_SECRET_ENV, environ)

    @classmethod
    def _from_env(cls, name: str, environ: Mapping[str, str] | None) -> VaultDaemonClient:
        values = os.environ if environ is None else environ
        raw = values.get(name, "")
        if not raw.strip():
            raise VaultDaemonConfigRefused(f"{name} is required")
        socket_value = values.get(DAEMON_SOCKET_ENV, "").strip()
        address_value = values.get(DAEMON_ADDRESS_ENV, "").strip()
        return cls(
            secret=raw.encode("utf-8"),
            socket_path=Path(socket_value) if socket_value else None,
            address=address_value or None,
        )

    @classmethod
    def from_settings(cls, settings: object) -> VaultDaemonClient:
        """The same configuration from the API's validated settings."""
        raw = getattr(settings, "vault_daemon_secret", None)
        if raw is None:
            raise VaultDaemonConfigRefused(f"{DAEMON_SECRET_ENV} is required")
        secret = raw.get_secret_value() if hasattr(raw, "get_secret_value") else str(raw)
        socket_value = getattr(settings, "vault_daemon_socket", None)
        address_value = getattr(settings, "vault_daemon_address", None)
        return cls(
            secret=secret.encode("utf-8"),
            socket_path=Path(socket_value) if socket_value else None,
            address=address_value or None,
        )

    def _request(self, body: dict[str, Any]) -> dict[str, Any]:
        """Authenticate one body, send it, and parse the daemon's one-line answer."""
        envelope = {
            "auth": hmac.new(self.secret, _canonical(body), hashlib.sha256).hexdigest(),
            "body": body,
        }
        answer = self._send(json.dumps(envelope, separators=(",", ":")).encode() + b"\n")
        if not isinstance(answer, dict):
            raise VaultDaemonRefused(BAD_ANSWER)
        if answer.get("ok") is not True:
            error = answer.get("error")
            reason = answer.get("reason")
            raise VaultDaemonRefused(
                error if isinstance(error, str) and error else BAD_ANSWER,
                reason if isinstance(reason, str) and reason else None,
            )
        return answer

    def _send(self, payload: bytes) -> object:
        try:
            with self._connect() as connection:
                connection.settimeout(self.timeout_seconds)
                connection.sendall(payload)
                line = connection.makefile("rb").readline(MAX_ANSWER_BYTES + 1)
        except OSError:
            raise VaultDaemonRefused(UNREACHABLE) from None
        if not line or len(line) > MAX_ANSWER_BYTES:
            raise VaultDaemonRefused(BAD_ANSWER)
        try:
            return json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise VaultDaemonRefused(BAD_ANSWER) from None

    def _connect(self) -> socket.socket:
        if self.socket_path is not None:
            connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                connection.connect(str(self.socket_path))
            except OSError:
                connection.close()
                raise
            return connection
        parts = _address_parts(str(self.address))
        if parts is None:
            raise VaultDaemonRefused(UNREACHABLE)
        return socket.create_connection(parts, timeout=self.timeout_seconds)

    def status(self) -> DaemonStatus:
        """Ready, the operation surface, and the public handles; never a key."""
        answer = self._request({"op": "status"})
        operations = answer.get("operations")
        accounts = answer.get("accounts")
        return DaemonStatus(
            ready=answer.get("ready") is True,
            operations=tuple(item for item in operations if isinstance(item, str))
            if isinstance(operations, list)
            else (),
            accounts=tuple(item for item in accounts if isinstance(item, str))
            if isinstance(accounts, list)
            else (),
            unlocked=answer.get("unlocked") is True,
        )

    def unlock(self, *, handle_id: str, passphrase: str) -> dict[str, Any]:
        """Ask the daemon to unlock one handle. The passphrase crosses the socket once."""
        if not handle_id or not passphrase:
            raise VaultDaemonRefused(BAD_ANSWER)
        return self._request(
            {
                "op": "unlock",
                "handle_id": handle_id,
                "passphrase": passphrase,
                "nonce": secrets.token_hex(16),
            }
        )

    def lock(self) -> dict[str, Any]:
        """Lock the daemon: a later signing request is refused VAULT_LOCKED."""
        return self._request({"op": "lock"})

    def set_session_scope(self, *, scope: Any) -> dict[str, Any]:
        """Set one wallet's unattended-order bounds (host-only caller)."""
        return self._request(
            {
                "op": "set_session_scope",
                "scope": {
                    "owner": scope.owner,
                    "chain": scope.chain,
                    "token_allowlist": list(scope.token_allowlist),
                    "max_per_trade_usd": str(scope.max_per_trade_usd),
                    "max_per_day_usd": str(scope.max_per_day_usd),
                    "expires_at": scope.expires_at.isoformat(),
                },
                "nonce": secrets.token_hex(16),
            }
        )

    def revoke_session_scope(self, *, owner: str) -> dict[str, Any]:
        if not owner:
            raise VaultDaemonRefused(BAD_ANSWER)
        return self._request(
            {"op": "revoke_session_scope", "owner": owner, "nonce": secrets.token_hex(16)}
        )

    def address_for_account(self, handle_id: str) -> DaemonAccount:
        """The public address and fingerprint behind an opaque handle."""
        if not handle_id:
            raise VaultDaemonRefused(BAD_ANSWER)
        answer = self._request({"op": "address_for_account", "handle_id": handle_id})
        address = answer.get("address")
        fingerprint = answer.get("fingerprint")
        if not isinstance(address, str) or not isinstance(fingerprint, str):
            raise VaultDaemonRefused(BAD_ANSWER)
        return DaemonAccount(handle_id=handle_id, address=address, fingerprint=fingerprint)

    def sign_approved_transaction(
        self,
        handle_id: str,
        prepared: PreparedTransaction,
        approved: ApprovedIntent,
        *,
        unattended: bool = True,
        notional_usd: Decimal | None = None,
    ) -> DaemonSignature:
        """Ask for a signature over prepared bytes bound to the approval that produced them.

        The daemon re-decodes the bytes and compares every bound field with the approval,
        so a caller cannot use this to sign an arbitrary payload. A fresh nonce is sent
        with each request so a captured one is not replayable by a daemon that tracks it.

        ``unattended=False`` says a person approved this order. Otherwise the daemon holds
        it to the wallet's session scope and needs ``notional_usd``, the quote's value.
        """
        if not handle_id or not isinstance(prepared.raw, bytes) or not prepared.raw:
            raise VaultDaemonRefused(BAD_ANSWER)
        answer = self._request(
            {
                "op": "sign_approved_transaction",
                "handle_id": handle_id,
                "prepared": base64.b64encode(prepared.raw).decode("ascii"),
                "approved": _approved_body(approved),
                "unattended": unattended,
                "notional_usd": None if notional_usd is None else str(notional_usd),
                "nonce": secrets.token_hex(16),
            }
        )
        signature = _decode_bytes(answer.get("signature"))
        fingerprint = answer.get("fingerprint")
        if signature is None or not isinstance(fingerprint, str):
            raise VaultDaemonRefused(BAD_ANSWER)
        return DaemonSignature(handle_id=handle_id, fingerprint=fingerprint, signature=signature)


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


def _canonical(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _address_parts(address: str) -> tuple[str, int] | None:
    """Split ``host:port``; an IPv6 host may be bracketed. ``None`` when malformed."""
    host, _, port = address.rpartition(":")
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]
    if not host or not port.isdigit():
        return None
    return host, int(port)


def _is_loopback(host: str) -> bool:
    """Whether the transport host stays on this machine; only ``localhost`` is a name."""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _decode_bytes(value: object) -> bytes | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return None


def _approved_body(value: ApprovedIntent) -> dict[str, Any]:
    """The public fields the daemon rebuilds the approval from. No key can enter here."""
    return {
        "chain": value.chain,
        "cluster": value.cluster,
        "mint": value.mint,
        "side": value.side,
        "amount": str(value.amount),
        "min_out": str(value.min_out),
        "recipient": value.recipient,
        "program_id": value.program_id,
        "idempotency_key": value.idempotency_key,
        "actor": value.actor,
    }


__all__ = [
    "BAD_ANSWER",
    "DAEMON_ADDRESS_ENV",
    "DAEMON_SECRET_ENV",
    "DAEMON_SOCKET_ENV",
    "OPERATOR_SECRET_ENV",
    "MIN_DAEMON_SECRET_BYTES",
    "UNAUTHORIZED",
    "UNREACHABLE",
    "DaemonAccount",
    "DaemonSignature",
    "DaemonStatus",
    "VaultDaemonClient",
    "VaultDaemonConfigRefused",
    "VaultDaemonRefused",
    "VaultDaemonSigner",
]
