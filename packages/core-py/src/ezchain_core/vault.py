# SPDX-License-Identifier: AGPL-3.0-or-later
"""The custody seam: one user's key handle goes in, a signature comes out.

Custody is the user's. A key is added at runtime by the person who owns it, encrypted at
rest under that person's credential, and used only for that person's orders. The platform's
job is to keep the key safe from everyone else — no plaintext key leaves the vault
boundary, no other principal can address the handle, no third party receives it — never to
gate the owner who asked for the trade.

This module is the contract, not the implementation. It holds the value objects, the
custody and automation vocabulary, the disclosure record and the typed refusal codes; it
never signs, never stores a key and performs no I/O. The signer, the encrypted store and
the hardware bridge live in ``services/executor``.

A handle is opaque and client-safe: an id, its owner, the custody tier that holds it, the
public address and a fingerprint. The fingerprint is a hash of the public key, never a key
(ADR-0040); it is what the ledger records for a fill.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import datetime
from decimal import Decimal
from typing import Literal, Protocol, runtime_checkable

from .reason_codes import (
    AUTOMATION_CONSENT_REQUIRED,
    CUSTODY_OWNER_MISMATCH,
    VAULT_APPROVAL_DENIED,
    VAULT_BOUNDARY_REQUIRED,
    VAULT_LOCKED,
    VAULT_REASONS,
    VAULT_SIGN_FAILED,
    VAULT_UNKNOWN_HANDLE,
    VAULT_UNREACHABLE,
    VAULT_WATCH_ONLY,
)
from .signing import ApprovedIntent, PreparedTransaction, SignedTransaction

# The custody tiers a user may choose. ``hardware`` is one option, not the only path: a
# device approves each signature and the key never reaches the server. ``local_vault``
# keeps the key encrypted at rest under the user's credential. ``watch`` holds no key.
CUSTODY_LOCAL_VAULT = "local_vault"
CUSTODY_HARDWARE = "hardware"
CUSTODY_WATCH = "watch"
CUSTODY_TIERS: tuple[str, ...] = (CUSTODY_LOCAL_VAULT, CUSTODY_HARDWARE, CUSTODY_WATCH)
# A tier that can produce a signature. A watch-only handle can never sign, in any mode.
SIGNABLE_CUSTODY: frozenset[str] = frozenset({CUSTODY_LOCAL_VAULT, CUSTODY_HARDWARE})

Custody = Literal["local_vault", "hardware", "watch"]

# Per-user automation. ``manual`` is the approval queue: a person approves each order.
# ``full_auto`` is an explicit opt-in that skips per-order approval and never skips risk,
# the kill switch or the signed live gate.
AUTOMATION_MANUAL = "manual"
AUTOMATION_FULL = "full_auto"
AUTOMATION_TIERS: tuple[str, ...] = (AUTOMATION_MANUAL, AUTOMATION_FULL)

# The two places the product tells the user what they are doing. Both are recorded against
# the user; the vault line never asks for a confirmation the user already gave.
DISCLOSURE_KEY_ADD = "key_add"
DISCLOSURE_AUTOMATION_OPT_IN = "automation_opt_in"
DISCLOSURE_POINTS: tuple[str, ...] = (DISCLOSURE_KEY_ADD, DISCLOSURE_AUTOMATION_OPT_IN)

# One code per reason a signature was not produced comes from the one taxonomy
# (:mod:`ezchain_core.reason_codes`). An unknown handle and another user's handle answer
# alike, so a caller cannot use the refusal to learn which handles exist. Two codes live
# there beside the vault family: ``CUSTODY_OWNER_MISMATCH`` is the pipeline's principal
# comparison (a signer holds an approval, not the caller's assertion, so a mismatch must not
# degrade to an unknown handle afterwards), and ``AUTOMATION_CONSENT_REQUIRED`` refuses an
# unattended run that has no consent record for that user and automation.

# Ed25519 is 64 bytes and a DER-encoded secp256k1 signature is at most 72; anything beyond
# this is not a signature for a transaction this project builds.
MAX_SIGNATURE_BYTES = 512

_FINGERPRINT = re.compile(r"^[0-9a-f]{64}$")


def is_fingerprint(value: str) -> bool:
    """True when ``value`` is a SHA-256 hex digest and therefore a hash, never a key."""
    return isinstance(value, str) and _FINGERPRINT.match(value) is not None


class VaultRefused(RuntimeError):
    """No signature was produced. ``code`` is one of :data:`VAULT_REASONS`."""

    def __init__(self, code: str, message: str | None = None) -> None:
        if code not in VAULT_REASONS:
            raise ValueError(f"unknown vault reason: {code}")
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True)
class KeyHandle:
    """One user's key, addressed without exposing it.

    ``handle_id`` is opaque and safe to log; ``owner`` is the principal that may use it;
    ``address`` and ``fingerprint`` are public facts. There is deliberately no field a
    private key, seed or passphrase could be stored in.
    """

    handle_id: str
    owner: str
    custody: Custody
    chain: str
    address: str
    fingerprint: str

    def __post_init__(self) -> None:
        if not self.handle_id:
            raise ValueError("a key handle needs an id")
        if not self.owner:
            raise ValueError("a key handle belongs to a user")
        if self.custody not in CUSTODY_TIERS:
            raise ValueError(f"unknown custody tier: {self.custody!r}")
        if not self.chain:
            raise ValueError("a key handle needs a chain")
        if not self.address:
            raise ValueError("a key handle needs the public address it signs for")
        if not is_fingerprint(self.fingerprint):
            raise ValueError("a fingerprint is a SHA-256 hash of the public key, never a key")

    @property
    def signable(self) -> bool:
        return self.custody in SIGNABLE_CUSTODY


@dataclass(frozen=True)
class VaultSignature:
    """A signature over one prepared transaction, and nothing else.

    The fields are exactly what a caller may rely on: which handle signed, the fingerprint
    to carry to the ledger, and the signature bytes. A vault that returned key material
    would have nowhere to put it.
    """

    handle_id: str
    fingerprint: str
    signature: bytes

    def __post_init__(self) -> None:
        if not self.handle_id:
            raise ValueError("a signature names the handle that produced it")
        if not is_fingerprint(self.fingerprint):
            raise ValueError("a signature carries a key fingerprint, never a key")
        if not self.signature:
            raise ValueError("a signature cannot be empty")
        if len(self.signature) > MAX_SIGNATURE_BYTES:
            raise ValueError("the signature is larger than a transaction signature can be")


@dataclass(frozen=True)
class RiskDisclosure:
    """The user was told what the choice means, and when.

    Recorded at the two points the product discloses: adding a key (what custody of that
    key means) and opting into full automation (orders may be placed without a per-order
    approval). ``version`` names the disclosure text shown, so a later wording change does
    not rewrite what a user agreed to.
    """

    point: str
    user: str
    acknowledged_at: datetime
    version: str

    def __post_init__(self) -> None:
        if self.point not in DISCLOSURE_POINTS:
            raise ValueError(f"unknown disclosure point: {self.point!r}")
        if not self.user:
            raise ValueError("a disclosure is recorded against the user who read it")
        if not self.version:
            raise ValueError("a disclosure names the text version it showed")


@dataclass(frozen=True)
class AutomationSetting:
    """One user's automation tier, with the opt-in disclosure it requires.

    ``manual`` needs no opt-in disclosure: a person approves each order through the
    approval queue. ``full_auto`` is refused without the automation disclosure for that
    same user, so the platform never runs unattended orders for someone who was not told.
    """

    user: str
    tier: str
    disclosure: RiskDisclosure | None = None

    def __post_init__(self) -> None:
        if not self.user:
            raise ValueError("an automation setting belongs to a user")
        if self.tier not in AUTOMATION_TIERS:
            raise ValueError(f"unknown automation tier: {self.tier!r}")
        if self.tier == AUTOMATION_FULL:
            if self.disclosure is None:
                raise ValueError("full automation needs the automation opt-in disclosure")
            if self.disclosure.point != DISCLOSURE_AUTOMATION_OPT_IN:
                raise ValueError("full automation needs the automation opt-in disclosure")
            if self.disclosure.user != self.user:
                raise ValueError("the opt-in disclosure belongs to another user")

    @property
    def requires_approval(self) -> bool:
        """True when each order waits for a person: the manual tier."""
        return self.tier == AUTOMATION_MANUAL


@dataclass(frozen=True)
class CexCredential:
    """A user's exchange API credential, addressed without exposing its secret.

    ``key_reference`` is an opaque OS-keychain reference, never a key or token. The
    withdrawal permission is observed at setup and may be unknown; an unknown permission is
    reported as a warning, never treated as proof that the key is trade-only. Every use is
    authorised by the vault for a trade operation only.
    """

    venue: str
    owner: str
    key_reference: str
    fingerprint: str
    can_withdraw: bool | None
    checked_at: datetime

    def __post_init__(self) -> None:
        if not self.venue or not self.owner or not self.key_reference:
            raise ValueError("a CEX credential needs a venue, owner and keychain reference")
        if not is_fingerprint(self.fingerprint):
            raise ValueError("a credential carries a public fingerprint, never a key")
        if self.can_withdraw is not None and not isinstance(self.can_withdraw, bool):
            raise ValueError("withdrawal permission is true, false or unknown")
        if not isinstance(self.checked_at, datetime):
            raise ValueError("credential setup needs the time the permission was checked")


@dataclass(frozen=True)
class CexSetupNotice:
    """A warning shown where the user adds the key; it never blocks the trade path."""

    code: str
    message: str


@runtime_checkable
class Vault(Protocol):
    """Signs one prepared transaction with one user's own key.

    The caller has already bound the bytes to the approved intent and names the
    authenticated principal the order belongs to. A vault returns a signature or raises
    :class:`VaultRefused`; it has no operation that returns a key, a seed or a passphrase.
    """

    def sign(
        self, prepared: PreparedTransaction, handle: KeyHandle, *, owner: str
    ) -> VaultSignature: ...


@runtime_checkable
class VaultBackedSigner(Protocol):
    """A :class:`~ezchain_core.signing.TransactionSigner` that signs through the vault seam.

    The handle is the authenticated user's own key, so the pipeline can tell a real
    custody path from a bare in-memory signer: a non-paper pipeline requires this shape.

    ``handle`` is checked for its type, not merely for the attribute's existence: a
    ``runtime_checkable`` protocol only proves that some ``handle`` is present, and a
    signer carrying something that is not a :class:`KeyHandle` has no owner to compare,
    so the pipeline refuses it rather than dereferencing it.
    """

    handle: KeyHandle

    def sign(
        self, prepared: PreparedTransaction, approved: ApprovedIntent
    ) -> SignedTransaction: ...


@dataclass(frozen=True)
class SessionScope:
    """The bounds a user gives a local session key for unattended orders.

    The scope is data, not a permission the platform grants: chain and token allow-list are
    exact, the per-trade and per-day caps are USD notional from the quote, and the key dies
    at ``expires_at``. An agent or strategy **buy** outside any one of them is refused, while
    the user placing the same order by hand is free to go past their own warning. A sell is
    bounded by the position it closes, so the entry bounds do not apply to it and it charges
    no budget. The daily spend is a persisted counter in this value object, so a restart
    cannot reset the cap.
    """

    owner: str
    chain: str
    token_allowlist: tuple[str, ...]
    max_per_trade_usd: Decimal
    max_per_day_usd: Decimal
    expires_at: datetime
    day_start: datetime | None = None
    spent_today_usd: Decimal = Decimal(0)

    def __post_init__(self) -> None:
        if not self.owner:
            raise ValueError("a session scope belongs to a user")
        if not self.chain:
            raise ValueError("a session scope names one chain")
        if not self.token_allowlist:
            raise ValueError("a session scope needs at least one allowed token")
        if any(not token for token in self.token_allowlist):
            raise ValueError("a session allow-list cannot contain an empty token")
        if not isinstance(self.expires_at, datetime):
            raise ValueError("a session scope needs an expiry")
        for cap in (self.max_per_trade_usd, self.max_per_day_usd):
            if not cap.is_finite() or cap <= 0:
                raise ValueError("session caps must be positive, finite USD amounts")
        if self.max_per_trade_usd > self.max_per_day_usd:
            raise ValueError("the per-trade cap cannot exceed the per-day cap")
        if not self.spent_today_usd.is_finite() or self.spent_today_usd < 0:
            raise ValueError("spend cannot be negative")
        if self.spent_today_usd and self.day_start is None:
            raise ValueError("spend needs the day it was recorded on")

    def _spent(self, now: datetime) -> Decimal:
        """Today's spend, or zero when the counter belongs to an earlier day."""
        if self.day_start is None or self.day_start.date() != now.date():
            return Decimal(0)
        return self.spent_today_usd

    def permits(
        self, approved: ApprovedIntent, *, notional_usd: Decimal, now: datetime
    ) -> str | None:
        """The first bound this order crosses, or ``None`` when it is inside all of them.

        ``notional_usd`` is the quote's USD value, never ``approved.amount``, which is a
        token quantity on a sell. Unknown money is refused: a non-finite or non-positive
        notional cannot be shown to be inside a cap.
        """
        if not notional_usd.is_finite() or notional_usd <= 0:
            return VAULT_APPROVAL_DENIED
        if now >= self.expires_at:
            return VAULT_UNKNOWN_HANDLE
        if approved.actor != self.owner:
            return CUSTODY_OWNER_MISMATCH
        if approved.chain != self.chain:
            return VAULT_APPROVAL_DENIED
        # An exit adds no risk: it is bounded by the position it closes, so the entry
        # bounds (token allow-list and both USD caps) do not apply. Keeping them here
        # would let an agent enter a position and then be unable to take it out. The
        # custody facts above still bind, and only a buy consumes the daily cap.
        if approved.side == "sell":
            return None
        if approved.mint not in self.token_allowlist:
            return VAULT_APPROVAL_DENIED
        if notional_usd > self.max_per_trade_usd:
            return VAULT_APPROVAL_DENIED
        if self._spent(now) + notional_usd > self.max_per_day_usd:
            return VAULT_APPROVAL_DENIED
        return None

    def record(self, *, notional_usd: Decimal, now: datetime) -> SessionScope:
        """A new scope with spend added to the right day; the original is never mutated."""
        spent = (self._spent(now) + notional_usd) if notional_usd.is_finite() else self._spent(now)
        return replace(self, day_start=now, spent_today_usd=spent)


@dataclass(frozen=True)
class SessionKey:
    """A local session key bound to one handle and one scope.

    The handle is public and opaque; the secret stays in the OS keychain through the
    executor's signer transport, so there is nowhere in this value for key material.
    """

    handle: KeyHandle
    scope: SessionScope
    revoked_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.handle.owner != self.scope.owner:
            raise ValueError("a session key and its scope belong to the same user")
        if self.handle.chain != self.scope.chain:
            raise ValueError("a session key and its scope name the same chain")

    @property
    def revoked(self) -> bool:
        return self.revoked_at is not None

    def active(self, now: datetime) -> bool:
        return not self.revoked and now < self.scope.expires_at


__all__ = [
    "AUTOMATION_CONSENT_REQUIRED",
    "AUTOMATION_FULL",
    "AUTOMATION_MANUAL",
    "AUTOMATION_TIERS",
    "CUSTODY_HARDWARE",
    "CUSTODY_LOCAL_VAULT",
    "CUSTODY_OWNER_MISMATCH",
    "CUSTODY_TIERS",
    "CUSTODY_WATCH",
    "CexCredential",
    "CexSetupNotice",
    "DISCLOSURE_AUTOMATION_OPT_IN",
    "DISCLOSURE_KEY_ADD",
    "DISCLOSURE_POINTS",
    "MAX_SIGNATURE_BYTES",
    "SIGNABLE_CUSTODY",
    "VAULT_APPROVAL_DENIED",
    "VAULT_BOUNDARY_REQUIRED",
    "VAULT_LOCKED",
    "VAULT_REASONS",
    "VAULT_SIGN_FAILED",
    "VAULT_UNKNOWN_HANDLE",
    "VAULT_UNREACHABLE",
    "VAULT_WATCH_ONLY",
    "AutomationSetting",
    "Custody",
    "KeyHandle",
    "RiskDisclosure",
    "SessionKey",
    "SessionScope",
    "Vault",
    "VaultBackedSigner",
    "VaultRefused",
    "VaultSignature",
    "is_fingerprint",
]
