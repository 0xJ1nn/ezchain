# SPDX-License-Identifier: AGPL-3.0-or-later
"""The optional PIN that gates a person's highest-consequence agent actions.

A PIN is off until a person sets one. When it is set, approving a held order, turning
Bypass on and preparing or submitting a live order require it in addition to their normal
hold. Only a person may set or clear it, and the stored value is a salted scrypt hash:
no route returns it, and nothing here logs the PIN or the hash.

A missing row means no PIN, and then the action needs only its hold. An unreadable row is
not "no PIN": verification fails closed with ``PERMISSION_PIN_INVALID``.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import time
from datetime import datetime

from sqlalchemy.orm import Session

from ..actor import ACTOR_HUMAN, OrderActor
from ..models import AgentPinRow

PIN_HEADER = "x-ezchain-pin"
PIN_MIN_LENGTH = 4
PIN_MAX_LENGTH = 6
_DIGITS = re.compile(r"^\d{4,6}$")
# scrypt at n=2**14, r=8, p=1 is the interactive-login profile: memory-hard enough that a
# six-digit space cannot be walked at line rate, cheap enough for one approval.
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SALT_BYTES = 16
_DIGEST_BYTES = 32
# A PIN is a six-digit space at most, so a failed verification has its own budget. The
# shared write limiter cannot serve: a key or a deployment may set it to zero, and it is
# spent by every write, not by guesses.
PIN_ATTEMPT_LIMIT = 5
PIN_ATTEMPT_WINDOW_SECONDS = 60.0
_MAX_ATTEMPT_KEYS = 10_000


class PinError(Exception):
    """A typed PIN refusal. ``code`` is a stable reason code."""

    status_code = 403

    def __init__(self, code: str, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        if status_code is not None:
            self.status_code = status_code


class PinAttemptLimiter:
    """A PIN-specific fixed-window budget, keyed by the person, always on.

    Only a failed verification spends it and a correct PIN clears it, so a person who
    mistypes a few times is not locked out by ordinary writes, and a caller cannot
    widen it through the shared write budget. It lives in this process; a restart is a
    fresh window, which is the same bound a fixed-window limiter gives every key.
    """

    def __init__(
        self, limit: int = PIN_ATTEMPT_LIMIT, window: float = PIN_ATTEMPT_WINDOW_SECONDS
    ) -> None:
        self._limit = limit
        self._window = window
        self._spent: dict[str, tuple[int, float]] = {}

    def check(self, user: str) -> None:
        """Refuse when this person's window is spent."""
        spent = self._spent.get(user)
        if spent is None:
            return
        count, start = spent
        if time.monotonic() - start >= self._window:
            del self._spent[user]
            return
        if count >= self._limit:
            raise PinError(
                "PERMISSION_PIN_LOCKED",
                "too many PIN attempts; wait a minute and try again",
                status_code=429,
            )

    def spend(self, user: str) -> None:
        now = time.monotonic()
        count, start = self._spent.get(user, (0, now))
        if now - start >= self._window:
            count, start = 0, now
        if user not in self._spent and len(self._spent) >= _MAX_ATTEMPT_KEYS:
            oldest = min(self._spent, key=lambda key: self._spent[key][1])
            del self._spent[oldest]
        self._spent[user] = (count + 1, start)

    def reset(self, user: str) -> None:
        self._spent.pop(user, None)

    def reset_all(self) -> None:
        self._spent.clear()


ATTEMPTS = PinAttemptLimiter()


def _require_matches(user: str, stored: str, pin: str | None) -> None:
    """The one verification point: budget, presence, match, then a reset on success."""
    ATTEMPTS.check(user)
    if not pin:
        raise PinError(
            "PERMISSION_PIN_REQUIRED",
            "this action needs the PIN set on this account",
        )
    if not _matches(pin, stored):
        ATTEMPTS.spend(user)
        raise PinError("PERMISSION_PIN_INVALID", "the PIN did not match")
    ATTEMPTS.reset(user)


def _require_format(pin: str) -> None:
    if not _DIGITS.match(pin or ""):
        raise PinError(
            "PERMISSION_PIN_FORMAT",
            f"a PIN is {PIN_MIN_LENGTH} to {PIN_MAX_LENGTH} digits",
            status_code=422,
        )


def _hash(pin: str, salt: bytes) -> str:
    digest = hashlib.scrypt(
        pin.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_DIGEST_BYTES,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def _matches(pin: str, stored: str) -> bool:
    """Verify one PIN against the stored hash; an unreadable hash is a mismatch."""
    try:
        scheme, n, r, p, salt_hex, digest_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
        if not salt or not expected:
            return False
        derived = hashlib.scrypt(
            pin.encode("utf-8"),
            salt=salt,
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(derived, expected)


def is_set(session: Session, user: str) -> bool:
    """Whether this person has a PIN. Non-digits are never stored, so a row is a PIN.

    An unreadable store answers "set": that can only add a requirement, never remove one.
    """
    try:
        return session.get(AgentPinRow, user) is not None
    except Exception:  # noqa: BLE001 - unknown must fail closed, not open
        return True


def require(session: Session, user: str, pin: str | None) -> None:
    """Enforce the PIN when one is set; no PIN means the hold is the only confirmation."""
    try:
        row = session.get(AgentPinRow, user)
    except Exception:  # noqa: BLE001 - an unreadable store is not "no PIN"
        raise PinError("PERMISSION_PIN_INVALID", "the PIN could not be verified") from None
    if row is None:
        return
    _require_matches(user, row.pin_hash, pin)


def set_pin(
    session: Session,
    *,
    user: str,
    pin: str,
    actor: OrderActor,
    current_pin: str | None = None,
    now: datetime | None = None,
) -> bool:
    """Store a new PIN, proving the current one when one is already set. Returns True."""
    if actor.kind != ACTOR_HUMAN:
        raise PinError("PERMISSION_REQUIRES_PERSON", "a person must set the PIN")
    _require_format(pin)
    salt = os.urandom(_SALT_BYTES)
    row = session.get(AgentPinRow, user)
    stamp = now or datetime.now().astimezone()
    if row is None:
        row = AgentPinRow(
            user_id=user,
            pin_hash=_hash(pin, salt),
            updated_at=stamp,
            updated_by_kind=actor.kind,
            updated_by_id=actor.id,
        )
        session.add(row)
    else:
        _require_matches(user, row.pin_hash, current_pin)
        row.pin_hash = _hash(pin, salt)
        row.updated_at = stamp
        row.updated_by_kind = actor.kind
        row.updated_by_id = actor.id
    session.commit()
    return True


def clear_pin(
    session: Session,
    *,
    user: str,
    pin: str | None,
    actor: OrderActor,
) -> bool:
    """Remove the PIN after proving the current one. Returns False (nothing is set)."""
    if actor.kind != ACTOR_HUMAN:
        raise PinError("PERMISSION_REQUIRES_PERSON", "a person must clear the PIN")
    row = session.get(AgentPinRow, user)
    if row is None:
        raise PinError("PERMISSION_PIN_NOT_SET", "no PIN is set", status_code=409)
    ATTEMPTS.check(user)
    if not pin or not _matches(pin, row.pin_hash):
        ATTEMPTS.spend(user)
        raise PinError("PERMISSION_PIN_INVALID", "the PIN did not match")
    ATTEMPTS.reset(user)
    session.delete(row)
    session.commit()
    return False


def status(session: Session, user: str) -> dict[str, object]:
    """The only read: whether a PIN exists, never the hash or a hint about its digits."""
    return {"user_id": user, "set": is_set(session, user)}


__all__ = [
    "PIN_HEADER",
    "PIN_MAX_LENGTH",
    "PIN_MIN_LENGTH",
    "PinError",
    "clear_pin",
    "is_set",
    "require",
    "set_pin",
    "status",
]
