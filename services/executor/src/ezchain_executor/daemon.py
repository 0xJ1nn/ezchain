# SPDX-License-Identifier: AGPL-3.0-or-later
"""The vault daemon: the one process that holds a trading key, behind a fixed surface.

The API builds bytes, relays them to this process, and receives a signature, a public
address or a status. It never receives a key, a seed or a passphrase, and the daemon has
no operation that would return one. There are two callers with two per-start secrets:

* the **API** may ask for ``status``, ``address_for_account``, ``lock`` and
  ``sign_approved_transaction``, a signature for one prepared transaction bound to the
  approval the pipeline decoded it from;
* the **operator** on the host may also ``unlock`` a handle and set or revoke the
  per-wallet bounds for unattended orders (ADR-0055). The API never holds the operator
  secret, so it can neither unlock the vault nor widen a bound.

The daemon starts locked. A signing request while locked is refused ``VAULT_LOCKED``, an
unlock authorises exactly the handle whose passphrase it authenticated, and an unlock that
is idle for ``EZCHAIN_VAULT_IDLE_MINUTES`` (default 30) locks itself again. A wrong
passphrase makes the next attempt wait, longer each time.

A signing request says whether a person approved it. One that does not say so is
unattended and must fit the live scope of its wallet. The API makes that statement, so the
scope bounds a faulty strategy or agent, not an API that has been taken over. Scopes live
in this process: after a restart there are none until the operator sets them again.
Every unlock, lock, sign and scope change appends one audit line with public fields only.

The daemon listens on a unix socket owned by the user (mode 0600 in a mode 0700
directory), or on loopback when no socket path is supplied. Every request is signed with
``EZCHAIN_VAULT_DAEMON_SECRET`` or ``EZCHAIN_VAULT_OPERATOR_SECRET``, both generated for
this run. A daemon whose secrets are missing, shorter than 32 bytes or equal refuses to
start rather than listening unprotected.

Nothing here logs a key. Requests carry a handle id and transaction bytes; responses carry
a handle id, a public fingerprint, a signature and public metadata. A refusal is a fixed
transport error, never a prose diagnosis or an echo of the request.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import math
import os
import socket
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import TracebackType
from typing import Any, Self

from ezchain_core import (
    ApprovedIntent,
    PreparedTransaction,
    TransactionDecodeError,
    TransactionDecoder,
    decode_transaction,
    is_fingerprint,
    verify_prepared_transaction,
)
from ezchain_core.reason_codes import VAULT_APPROVAL_DENIED
from ezchain_core.vault import SessionScope

from .vault import SignerSignature, SignerTransport, SignerTransportError

DAEMON_SECRET_ENV = "EZCHAIN_VAULT_DAEMON_SECRET"
OPERATOR_SECRET_ENV = "EZCHAIN_VAULT_OPERATOR_SECRET"
MIN_DAEMON_SECRET_BYTES = 32
MAX_REQUEST_BYTES = 1024 * 1024
REQUEST_TIMEOUT_SECONDS = 5.0
LOOPBACK_HOST = "127.0.0.1"
# A signing request carries a single-use nonce. The per-start secret already makes a
# request from an earlier run useless; the nonce covers a replay inside this run. The
# window bounds the memory a long-running daemon spends remembering them.
NONCE_MAX_CHARS = 128
NONCE_TTL_SECONDS = 300.0

# The whole operation surface. A request for anything else is refused before the signer
# or the account map is consulted, so a caller cannot add an operation.
OPERATIONS: tuple[str, ...] = (
    "address_for_account",
    "lock",
    "revoke_session_scope",
    "set_session_scope",
    "sign_approved_transaction",
    "status",
    "unlock",
)

# Only a request signed with the operator secret may run these.
OPERATOR_OPERATIONS: tuple[str, ...] = ("revoke_session_scope", "set_session_scope", "unlock")
# These change state or sign, so each request carries a single-use nonce. ``lock`` does
# not: replaying it can only lock the vault again.
NONCED_OPERATIONS: tuple[str, ...] = (*OPERATOR_OPERATIONS, "sign_approved_transaction")
IDLE_MINUTES_ENV = "EZCHAIN_VAULT_IDLE_MINUTES"
DEFAULT_IDLE_MINUTES = 30
# The wait after n wrong passphrases in a row is 2**n seconds, up to this bound.
MAX_UNLOCK_WAIT_SECONDS = 300.0
VAULT_LOCKED = "VAULT_LOCKED"
AUDIT_LOG_ENV = "EZCHAIN_VAULT_AUDIT_LOG"

# Transport-level refusals. They are deliberately not taxonomy reason codes: no money
# path branches on them, and the two that can stand in for a signing refusal carry the
# underlying code in ``reason``.
BAD_REQUEST = "bad_request"
UNAUTHORIZED = "unauthorized"
UNKNOWN_OPERATION = "unknown_operation"
UNKNOWN_ACCOUNT = "unknown_account"
NOT_APPROVED = "not_approved"
SIGNER_UNAVAILABLE = "signer_unavailable"
REPLAYED = "replayed"
WATCH_ONLY = "watch_only"
UNLOCK_THROTTLED = "unlock_throttled"


class DaemonRefused(RuntimeError):
    """A daemon request was refused. ``error`` is one of the transport constants.

    The message is fixed and carries no request value, so a refusal can be logged as-is.
    """

    def __init__(self, error: str, message: str | None = None) -> None:
        super().__init__(message or error)
        self.error = error


class DaemonConfigRefused(RuntimeError):
    """The daemon was started without the per-start secret it requires."""

    error = "config_refused"


@dataclass(frozen=True)
class PublicAccount:
    """The public facts the daemon will answer for one opaque handle.

    ``address`` and ``fingerprint`` are public, exactly as they are on a
    :class:`~ezchain_core.vault.KeyHandle`. There is no field a key could be stored in.
    ``signable`` is false for a watch-only identity: it answers its address and refuses
    every signing request before the transport is touched.
    """

    address: str
    fingerprint: str
    signable: bool = True

    def __post_init__(self) -> None:
        if not self.address:
            raise ValueError("a public account needs its address")
        if not is_fingerprint(self.fingerprint):
            raise ValueError("a public account carries a fingerprint, never a key")


@dataclass
class VaultState:
    """What changes while the daemon runs: the unlocked handle and the session scopes."""

    unlocked_at: float | None = None
    unlocked_handle: str | None = None
    failed_unlocks: int = 0
    unlock_allowed_at: float = 0.0
    scopes: dict[str, SessionScope] = field(default_factory=dict)


@dataclass(frozen=True)
class VaultDaemon:
    """The vault process: one fixed operation surface over one signer.

    ``secret`` is the API's per-start credential and ``operator_secret`` the host
    operator's. Both are compared in constant time and never appear in a response. Without
    an operator secret the operator's operations are refused. ``accounts`` is the handle-to-public
    address map the daemon may answer for; an unknown handle refuses exactly like a
    revoked one. ``transport`` is the signer seam from :mod:`ezchain_executor.vault`.
    """

    secret: bytes = field(repr=False)
    transport: SignerTransport
    accounts: Mapping[str, PublicAccount] = field(default_factory=dict)
    operator_secret: bytes | None = field(default=None, repr=False)
    nonce_ttl_seconds: float = NONCE_TTL_SECONDS
    clock: Callable[[], float] = field(default=time.monotonic, repr=False, compare=False)
    # The wall clock a scope's expiry and its day are measured on.
    now: Callable[[], datetime] = field(
        default=lambda: datetime.now(UTC), repr=False, compare=False
    )
    # ADR-0055: the vault starts locked; an idle unlock locks itself again; the session
    # scopes are host-set bounds for unattended orders. ``unlock`` authenticates one handle's
    # passphrase against the vault store; ``on_lock`` makes the signer forget its key;
    # ``audit`` receives public-field lines only.
    unlock: Callable[[str, str], bool] | None = field(default=None, repr=False, compare=False)
    on_lock: Callable[[], None] | None = field(default=None, repr=False, compare=False)
    idle_seconds: float = 60.0 * DEFAULT_IDLE_MINUTES
    audit: Callable[[Mapping[str, Any]], None] | None = field(
        default=None, repr=False, compare=False
    )
    _seen_nonces: dict[str, float] = field(
        default_factory=dict, init=False, repr=False, compare=False
    )
    # The one mutable thing: the lock time and the host-set scopes. The daemon itself
    # stays frozen, so a request can never swap its transport or its secret.
    state: VaultState = field(default_factory=VaultState, compare=False)
    # One native decoder per chain this daemon may sign for. A chain without one can only
    # be signed in the test envelope, which no real network accepts.
    decoders: Mapping[str, TransactionDecoder] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not isinstance(self.secret, bytes) or len(self.secret) < MIN_DAEMON_SECRET_BYTES:
            raise DaemonConfigRefused(
                f"{DAEMON_SECRET_ENV} must hold at least {MIN_DAEMON_SECRET_BYTES} bytes"
            )
        operator = self.operator_secret
        if operator is not None:
            if not isinstance(operator, bytes) or len(operator) < MIN_DAEMON_SECRET_BYTES:
                raise DaemonConfigRefused(
                    f"{OPERATOR_SECRET_ENV} must hold at least {MIN_DAEMON_SECRET_BYTES} bytes"
                )
            if hmac.compare_digest(operator, self.secret):
                raise DaemonConfigRefused(
                    f"{OPERATOR_SECRET_ENV} must differ from {DAEMON_SECRET_ENV}"
                )
        if not math.isfinite(self.idle_seconds) or self.idle_seconds <= 0:
            raise DaemonConfigRefused(f"{IDLE_MINUTES_ENV} must be a finite, positive number")

    @classmethod
    def from_env(
        cls,
        transport: SignerTransport,
        accounts: Mapping[str, PublicAccount] | None = None,
        *,
        unlock: Callable[[str, str], bool] | None = None,
        on_lock: Callable[[], None] | None = None,
        decoders: Mapping[str, TransactionDecoder] | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> Self:
        """Build the daemon from the environment, or refuse to start.

        The secrets are never read from a file the repository ships and never persisted:
        they are generated for this start. Blank counts as absent, because an empty
        environment variable is a configuration mistake, not a credential.
        """
        values = os.environ if environ is None else environ
        raw = values.get(DAEMON_SECRET_ENV, "")
        if not raw.strip():
            raise DaemonConfigRefused(f"{DAEMON_SECRET_ENV} is required to start the vault daemon")
        secret = raw.encode("utf-8")
        operator = values.get(OPERATOR_SECRET_ENV, "")
        if not operator.strip():
            raise DaemonConfigRefused(
                f"{OPERATOR_SECRET_ENV} is required to start the vault daemon"
            )
        idle = values.get(IDLE_MINUTES_ENV, "").strip()
        try:
            idle_seconds = float(idle) * 60.0 if idle else 60.0 * DEFAULT_IDLE_MINUTES
        except ValueError:
            raise DaemonConfigRefused(f"{IDLE_MINUTES_ENV} is not a number: {idle!r}") from None
        audit_path = values.get(AUDIT_LOG_ENV, "").strip()
        audit = _file_audit(Path(audit_path)) if audit_path else None
        return cls(
            secret=secret,
            operator_secret=operator.encode("utf-8"),
            transport=transport,
            accounts=accounts or {},
            idle_seconds=idle_seconds,
            unlock=unlock,
            on_lock=on_lock,
            audit=audit,
            decoders=decoders or {},
        )

    def auth_for(self, body: Mapping[str, Any]) -> str:
        """The MAC the API puts on one request body."""
        return _mac(self.secret, body)

    def operator_auth_for(self, body: Mapping[str, Any]) -> str:
        """The MAC the host operator puts on one request body."""
        if self.operator_secret is None:
            raise DaemonConfigRefused(f"{OPERATOR_SECRET_ENV} is not set")
        return _mac(self.operator_secret, body)

    def handle_request(self, request: object) -> dict[str, Any]:
        """Authenticate, dispatch one operation, and answer.

        A malformed request, a wrong MAC and an unknown operation are all refusals with no
        signer call. The authentication check runs before the operation is read, so a
        caller cannot probe which operations exist without the secret.
        """
        if not isinstance(request, dict):
            return _refusal(BAD_REQUEST)
        auth = request.get("auth")
        body = request.get("body", {})
        if not isinstance(auth, str) or not isinstance(body, dict):
            return _refusal(UNAUTHORIZED)
        given = auth.encode("utf-8")
        operator = self.operator_secret is not None and hmac.compare_digest(
            given, self.operator_auth_for(body).encode("utf-8")
        )
        if not operator and not hmac.compare_digest(given, self.auth_for(body).encode("utf-8")):
            return _refusal(UNAUTHORIZED)
        op = body.get("op")
        if not isinstance(op, str) or op not in OPERATIONS:
            return _refusal(UNKNOWN_OPERATION)
        if op in OPERATOR_OPERATIONS and not operator:
            return _refusal(UNAUTHORIZED)
        if op in NONCED_OPERATIONS:
            refused = self._consume_nonce(body)
            if refused is not None:
                return refused
        if op == "status":
            return self._status()
        if op == "address_for_account":
            return self._address_for_account(body)
        if op == "lock":
            return self._lock()
        if op == "set_session_scope":
            return self._set_scope(body)
        if op == "revoke_session_scope":
            return self._revoke_scope(body)
        if op == "unlock":
            return self._unlock(body)
        if self._idle_locked():
            return _refusal(VAULT_LOCKED)
        return self._sign_approved_transaction(body)

    def _audit(self, event: str, **fields: Any) -> None:
        """One public-field audit line. It can never carry a secret by construction."""
        if self.audit is None:
            return
        self.audit({"event": event, "at": time.time(), **fields})

    def _idle_locked(self) -> bool:
        """True when no unlock is live: never unlocked, or idle past the bound."""
        if self.state.unlocked_at is None:
            return True
        if self.clock() - self.state.unlocked_at > self.idle_seconds:
            self._forget()
            self._audit("auto_lock", reason="idle")
            return True
        return False

    def lock_if_idle(self) -> None:
        """Lock now when the unlock has been idle past its bound."""
        self._idle_locked()

    def _forget(self) -> None:
        """Drop the unlock, and make the signer drop its key."""
        self.state.unlocked_at = None
        self.state.unlocked_handle = None
        if self.on_lock is not None:
            self.on_lock()

    def _unlock(self, body: Mapping[str, Any]) -> dict[str, Any]:
        handle_id = body.get("handle_id")
        passphrase = body.get("passphrase")
        if not isinstance(handle_id, str) or not handle_id:
            return _refusal(BAD_REQUEST)
        if not isinstance(passphrase, str) or not passphrase:
            return _refusal(BAD_REQUEST)
        if handle_id not in self.accounts:
            return _refusal(UNKNOWN_ACCOUNT)
        if self.clock() < self.state.unlock_allowed_at:
            return _refusal(UNLOCK_THROTTLED)
        # One handle is unlocked at a time, so the previous one is forgotten first.
        self._forget()
        if self.unlock is None or not self.unlock(handle_id, passphrase):
            self.state.failed_unlocks += 1
            wait = min(2.0 ** min(self.state.failed_unlocks, 16), MAX_UNLOCK_WAIT_SECONDS)
            self.state.unlock_allowed_at = self.clock() + wait
            self._audit("unlock_refused", handle_id=handle_id)
            return _refusal(UNAUTHORIZED)
        self.state.failed_unlocks = 0
        self.state.unlocked_at = self.clock()
        self.state.unlocked_handle = handle_id
        self._audit("unlock", handle_id=handle_id, address=self.accounts[handle_id].address)
        return {"ok": True, "unlocked": True, "handle_id": handle_id}

    def lock(self) -> None:
        """Forget the unlocked key now, for the process that owns this daemon."""
        self._lock()

    def _lock(self) -> dict[str, Any]:
        self._forget()
        self._audit("lock")
        return {"ok": True, "unlocked": False}

    def _set_scope(self, body: Mapping[str, Any]) -> dict[str, Any]:
        raw = body.get("scope")
        if not isinstance(raw, dict):
            return _refusal(BAD_REQUEST)
        try:
            scope = SessionScope(
                owner=raw["owner"],
                chain=raw["chain"],
                token_allowlist=tuple(raw["token_allowlist"]),
                max_per_trade_usd=Decimal(raw["max_per_trade_usd"]),
                max_per_day_usd=Decimal(raw["max_per_day_usd"]),
                expires_at=datetime.fromisoformat(raw["expires_at"].replace("Z", "+00:00")),
            )
        except (AttributeError, KeyError, TypeError, ValueError, InvalidOperation):
            return _refusal(BAD_REQUEST)
        if scope.expires_at.tzinfo is None:
            return _refusal(BAD_REQUEST)
        # Setting a scope again changes its bounds, not what was already spent today.
        previous = self.state.scopes.get(scope.owner)
        if previous is not None:
            scope = replace(
                scope, day_start=previous.day_start, spent_today_usd=previous.spent_today_usd
            )
        self.state.scopes[scope.owner] = scope
        self._audit(
            "scope_set",
            owner=scope.owner,
            chain=scope.chain,
            tokens=len(scope.token_allowlist),
            max_per_trade_usd=str(scope.max_per_trade_usd),
            max_per_day_usd=str(scope.max_per_day_usd),
            expires_at=scope.expires_at.isoformat(),
        )
        return {"ok": True, "owner": scope.owner}

    def _revoke_scope(self, body: Mapping[str, Any]) -> dict[str, Any]:
        owner = body.get("owner")
        if not isinstance(owner, str) or not owner:
            return _refusal(BAD_REQUEST)
        existed = self.state.scopes.pop(owner, None) is not None
        self._audit("scope_revoked", owner=owner, existed=existed)
        return {"ok": True, "owner": owner, "revoked": existed}

    def _consume_nonce(self, body: Mapping[str, Any]) -> dict[str, Any] | None:
        """Require a fresh single-use nonce on a signing request.

        The nonce is consumed before the approval is checked, so a refused request cannot
        be retried with the same one. Expired entries are pruned on every request, which
        bounds the memory a long-running daemon spends on them.
        """
        nonce = body.get("nonce")
        if not isinstance(nonce, str) or not nonce or len(nonce) > NONCE_MAX_CHARS:
            return _refusal(BAD_REQUEST)
        now = self.clock()
        for value, seen_at in list(self._seen_nonces.items()):
            if now - seen_at > self.nonce_ttl_seconds:
                del self._seen_nonces[value]
        if nonce in self._seen_nonces:
            return _refusal(REPLAYED)
        self._seen_nonces[nonce] = now
        return None

    def _status(self) -> dict[str, Any]:
        """Ready, and the public handles known. Never a key and never a secret."""
        return {
            "ok": True,
            "ready": True,
            "operations": list(OPERATIONS),
            "accounts": sorted(self.accounts),
            "unlocked": not self._idle_locked(),
            "scopes": sorted(self.state.scopes),
            # The bounds the operator set, so a person can read what may be signed while
            # they are away. They are limits, not secrets.
            "scope_bounds": [
                {
                    "owner": owner,
                    "chain": scope.chain,
                    "token_allowlist": list(scope.token_allowlist),
                    "max_per_trade_usd": str(scope.max_per_trade_usd),
                    "max_per_day_usd": str(scope.max_per_day_usd),
                    "expires_at": scope.expires_at.isoformat(),
                }
                for owner, scope in sorted(self.state.scopes.items())
            ],
        }

    def _address_for_account(self, body: Mapping[str, Any]) -> dict[str, Any]:
        handle_id = body.get("handle_id")
        if not isinstance(handle_id, str) or not handle_id:
            return _refusal(BAD_REQUEST)
        account = self.accounts.get(handle_id)
        if account is None:
            return _refusal(UNKNOWN_ACCOUNT)
        return {
            "ok": True,
            "handle_id": handle_id,
            "address": account.address,
            "fingerprint": account.fingerprint,
        }

    def _unattended_scope(
        self, body: Mapping[str, Any], approved: ApprovedIntent
    ) -> tuple[SessionScope | None, Decimal, str | None]:
        """The scope an unattended order is charged to, or why it is refused.

        Only an explicit ``"unattended": false`` is an order a person approved. The scope's
        own rules decide the rest: an exit passes the caps and the token list, never the
        wallet, the chain or the expiry.
        """
        if body.get("unattended") is False:
            return None, Decimal(0), None
        notional = _decimal(body.get("notional_usd"))
        scope = self.state.scopes.get(approved.actor or "")
        if notional is None and approved.side == "sell":
            notional = Decimal(0)
        if scope is None or notional is None:
            return None, Decimal(0), VAULT_APPROVAL_DENIED
        return scope, notional, scope.permits(approved, notional_usd=notional, now=self.now())

    def _decode(
        self, raw: bytes, approved: ApprovedIntent, body: Mapping[str, Any]
    ) -> PreparedTransaction:
        """Read the bytes with this chain's own decoder; without one, the test envelope.

        The decoder is chosen by the approval's chain and configured when the daemon
        starts. The caller can supply the token's decimals and nothing else.
        """
        decoder = self.decoders.get(approved.chain)
        if decoder is None:
            return decode_transaction(raw)
        decimals = body.get("token_decimals")
        if isinstance(decimals, bool) or not isinstance(decimals, int):
            raise TransactionDecodeError("the token's decimals are missing")
        return decoder.decode(raw, approved, token_decimals=decimals)

    def _sign_approved_transaction(self, body: Mapping[str, Any]) -> dict[str, Any]:
        """Bind the bytes to the approval before the signer is touched.

        The approval arrives from the pipeline that priced the order; the prepared bytes
        are decoded here and every bound field is compared before a signature is asked
        for. A caller cannot use this operation to sign an arbitrary payload, and a
        signature for another key is refused rather than trusted.
        """
        handle_id = body.get("handle_id")
        if not isinstance(handle_id, str) or not handle_id:
            return _refusal(BAD_REQUEST)
        account = self.accounts.get(handle_id)
        if account is None:
            return _refusal(UNKNOWN_ACCOUNT)
        if not account.signable:
            return _refusal(WATCH_ONLY)
        # Only the handle the operator authenticated may sign: one unlock does not carry
        # authority for every handle the daemon knows.
        if handle_id != self.state.unlocked_handle:
            return _refusal(VAULT_LOCKED)
        raw = _decode_bytes(body.get("prepared"))
        approved = _approved_from(body.get("approved"))
        if raw is None or approved is None:
            return _refusal(BAD_REQUEST)
        try:
            prepared: PreparedTransaction = self._decode(raw, approved, body)
        except TransactionDecodeError as exc:
            return _refusal(NOT_APPROVED, exc.code)
        code = verify_prepared_transaction(prepared, approved)
        if code is not None:
            return _refusal(NOT_APPROVED, code)
        scope, notional, code = self._unattended_scope(body, approved)
        if code is not None:
            return _refusal(NOT_APPROVED, code)
        try:
            answer = self.transport.sign(handle_id, prepared.raw)
        except SignerTransportError as exc:
            return _refusal(SIGNER_UNAVAILABLE, exc.code)
        except Exception:  # noqa: BLE001 - a broken signer is a refusal, not a crash
            return _refusal(SIGNER_UNAVAILABLE)
        if not isinstance(answer, SignerSignature):
            return _refusal(SIGNER_UNAVAILABLE)
        if answer.fingerprint != account.fingerprint or not answer.signature:
            return _refusal(SIGNER_UNAVAILABLE)
        if scope is not None and approved.side != "sell":
            self.state.scopes[scope.owner] = scope.record(notional_usd=notional, now=self.now())
        self.state.unlocked_at = self.clock()
        self._audit("sign", handle_id=handle_id, fingerprint=answer.fingerprint)
        return {
            "ok": True,
            "handle_id": handle_id,
            "fingerprint": answer.fingerprint,
            "signature": _encode_bytes(answer.signature),
        }


def _mac(secret: bytes, body: Mapping[str, Any]) -> str:
    return hmac.new(secret, _canonical(body), hashlib.sha256).hexdigest()


def _file_audit(path: Path) -> Callable[[Mapping[str, Any]], None]:
    """Append each audit line to a file, flushed and fsynced: public fields only."""

    def write(row: Mapping[str, Any]) -> None:
        line = json.dumps(dict(row), sort_keys=True, separators=(",", ":"), default=str)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    return write


def _canonical(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _encode_bytes(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


def _decode_bytes(value: object) -> bytes | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return None


def _decimal(value: object) -> Decimal | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = Decimal(value)
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


def _approved_from(value: object) -> ApprovedIntent | None:
    """Rebuild the approval the pipeline sent, refusing an incomplete or malformed one."""
    if not isinstance(value, dict):
        return None
    fields = (
        "chain",
        "cluster",
        "mint",
        "side",
        "recipient",
        "program_id",
        "idempotency_key",
    )
    parsed: dict[str, Any] = {}
    for name in fields:
        item = value.get(name)
        if not isinstance(item, str) or not item:
            return None
        parsed[name] = item
    amount = _decimal(value.get("amount"))
    min_out = _decimal(value.get("min_out"))
    if amount is None or min_out is None:
        return None
    actor = value.get("actor")
    if actor is not None and not isinstance(actor, str):
        return None
    try:
        return ApprovedIntent(
            chain=parsed["chain"],
            cluster=parsed["cluster"],
            mint=parsed["mint"],
            side=parsed["side"],
            amount=amount,
            min_out=min_out,
            recipient=parsed["recipient"],
            program_id=parsed["program_id"],
            idempotency_key=parsed["idempotency_key"],
            actor=actor,
        )
    except ValueError:
        return None


def _refusal(error: str, reason: str | None = None) -> dict[str, Any]:
    answer: dict[str, Any] = {"ok": False, "error": error}
    if reason is not None:
        answer["reason"] = reason
    return answer


class VaultDaemonServer:
    """A listening daemon: a unix socket when given a path, loopback otherwise.

    One request per connection, JSON on one line. The socket file is mode 0600 in a
    directory the daemon creates as 0700, so another user cannot reach it; the per-start
    secret then covers a same-user process that guessed the path. ``stop`` closes the
    listener, joins the accept thread and removes the socket file, so a test or a
    shutdown leaves no listener behind.
    """

    def __init__(
        self,
        daemon: VaultDaemon,
        *,
        socket_path: Path | None = None,
        port: int = 0,
    ) -> None:
        self.daemon = daemon
        self.socket_path = socket_path
        self.port = port
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._bound_port = 0

    @property
    def address(self) -> str:
        """How a client reaches this daemon: the socket path, or the loopback address."""
        if self.socket_path is not None:
            return str(self.socket_path)
        return f"{LOOPBACK_HOST}:{self._bound_port}"

    def start(self) -> str:
        """Bind, listen and serve in one thread. Returns :attr:`address`."""
        sock = self._bind()
        sock.listen(8)
        sock.settimeout(0.2)
        self._socket = sock
        self._stop.clear()
        thread = threading.Thread(target=self._serve, name="vault-daemon", daemon=True)
        self._thread = thread
        thread.start()
        return self.address

    def _bind(self) -> socket.socket:
        if self.socket_path is not None:
            if not hasattr(socket, "AF_UNIX"):
                # Windows has no unix sockets: the socket path is what keeps other
                # users out, so the daemon refuses instead of falling back to a
                # loopback port anyone on the host could reach.
                raise DaemonConfigRefused(
                    "a unix socket path is not supported on this platform; use a loopback address"
                )
            self.socket_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.socket_path.unlink(missing_ok=True)
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.bind(str(self.socket_path))
            os.chmod(self.socket_path, 0o600)
            return sock
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((LOOPBACK_HOST, self.port))
        self._bound_port = int(sock.getsockname()[1])
        return sock

    def _serve(self) -> None:
        sock = self._socket
        if sock is None:
            return
        while not self._stop.is_set():
            try:
                connection, _ = sock.accept()
            except TimeoutError:
                # An idle key is forgotten on time, not at the next request.
                self.daemon.lock_if_idle()
                continue
            except OSError:
                break
            with connection:
                self._serve_connection(connection)

    def _serve_connection(self, connection: socket.socket) -> None:
        try:
            # One connection is served at a time, so a silent caller must not hold it.
            connection.settimeout(REQUEST_TIMEOUT_SECONDS)
            stream = connection.makefile("rwb")
            line = stream.readline(MAX_REQUEST_BYTES + 1)
            answer = self._answer(line)
            stream.write(json.dumps(answer, separators=(",", ":")).encode() + b"\n")
            stream.flush()
        except OSError:
            return

    def _answer(self, line: bytes) -> dict[str, Any]:
        if not line or len(line) > MAX_REQUEST_BYTES:
            return _refusal(BAD_REQUEST)
        try:
            request = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _refusal(BAD_REQUEST)
        return self.daemon.handle_request(request)

    def stop(self) -> None:
        """Stop listening and remove the socket file. Safe to call more than once."""
        self._stop.set()
        sock = self._socket
        self._socket = None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=2.0)
        if self.socket_path is not None:
            try:
                self.socket_path.unlink(missing_ok=True)
            except OSError:
                pass

    def close(self) -> None:
        self.stop()

    def __enter__(self) -> Self:
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.stop()


def request_body(operation: str, **fields: Any) -> dict[str, Any]:
    """One request body, for a caller and for a test."""
    return {"op": operation, **fields}


__all__ = [
    "BAD_REQUEST",
    "DAEMON_SECRET_ENV",
    "LOOPBACK_HOST",
    "MAX_REQUEST_BYTES",
    "MIN_DAEMON_SECRET_BYTES",
    "NONCE_MAX_CHARS",
    "NONCE_TTL_SECONDS",
    "NOT_APPROVED",
    "OPERATIONS",
    "OPERATOR_OPERATIONS",
    "OPERATOR_SECRET_ENV",
    "REPLAYED",
    "SIGNER_UNAVAILABLE",
    "UNAUTHORIZED",
    "UNKNOWN_ACCOUNT",
    "UNKNOWN_OPERATION",
    "UNLOCK_THROTTLED",
    "VAULT_LOCKED",
    "WATCH_ONLY",
    "DaemonConfigRefused",
    "DaemonRefused",
    "PublicAccount",
    "VaultDaemon",
    "VaultDaemonServer",
    "request_body",
]
