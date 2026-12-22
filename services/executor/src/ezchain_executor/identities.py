# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several signing identities per chain, each with its own policy.

A wallet is not one key. The same owner may hold a hot key and a hardware key for the
same chain, and each may be allowed a different token set and spend. This module keeps
that list as public metadata — a :class:`~ezchain_core.vault.KeyHandle` and an
:class:`IdentityPolicy` — in a mode-0600 file next to the encrypted vault. It never holds
a secret: the keys stay behind the vault's signer, and an identity is only the public
handle that names which one signs.

Policies are data, not permissions the platform grants: they describe what an identity is
for and let the caller pick the right one deterministically. The signer that enforces
money bounds is the session key's job; this module refuses a query outside every policy
rather than guessing which key the caller meant.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from ezchain_core import KeyHandle, is_fingerprint
from ezchain_core.filelock import owner_only

IDENTITY_FILE_VERSION = 1
MAX_IDENTITY_FILE_BYTES = 1024 * 1024


class IdentityError(ValueError):
    """An identity or its policy is invalid. The message never echoes a value."""


class IdentityStoreError(RuntimeError):
    """The identity file could not be read or written."""


@dataclass(frozen=True)
class IdentityPolicy:
    """What one signing identity is for, and the public bounds it is chosen by.

    ``token_allowlist`` is empty for "any token". ``max_per_trade_usd`` and
    ``max_per_day_usd`` are USD notionals, so a sell's token quantity is never compared
    with a USD cap. Caps are positive and a per-trade cap cannot exceed the daily one.
    """

    label: str
    chain: str
    max_per_trade_usd: Decimal
    max_per_day_usd: Decimal
    token_allowlist: tuple[str, ...] = ()
    enabled: bool = True

    def __post_init__(self) -> None:
        if not self.label.strip():
            raise IdentityError("an identity policy needs a label")
        if not self.chain.strip():
            raise IdentityError("an identity policy names one chain")
        for cap in (self.max_per_trade_usd, self.max_per_day_usd):
            if not cap.is_finite() or cap <= 0:
                raise IdentityError("a policy cap must be a positive, finite USD amount")
        if self.max_per_trade_usd > self.max_per_day_usd:
            raise IdentityError("the per-trade cap cannot exceed the per-day cap")
        if any(not token for token in self.token_allowlist):
            raise IdentityError("a token allow-list cannot contain an empty token")

    def permits(self, *, token: str, notional_usd: Decimal) -> bool:
        """True when this identity is allowed to sign that trade.

        Unknown money is not inside a cap: a non-finite or non-positive notional is
        refused rather than treated as zero.
        """
        if not self.enabled:
            return False
        if not notional_usd.is_finite() or notional_usd <= 0:
            return False
        if self.token_allowlist and token not in self.token_allowlist:
            return False
        return notional_usd <= self.max_per_trade_usd

    def to_dict(self) -> dict[str, Any]:
        return {
            "label": self.label,
            "chain": self.chain,
            "max_per_trade_usd": str(self.max_per_trade_usd),
            "max_per_day_usd": str(self.max_per_day_usd),
            "token_allowlist": list(self.token_allowlist),
            "enabled": self.enabled,
        }

    @classmethod
    def from_dict(cls, value: object) -> IdentityPolicy:
        if not isinstance(value, dict):
            raise IdentityError("an identity policy is not an object")
        label = value.get("label")
        chain = value.get("chain")
        if not isinstance(label, str) or not isinstance(chain, str):
            raise IdentityError("an identity policy has no label or chain")
        per_trade = _decimal(value.get("max_per_trade_usd"))
        per_day = _decimal(value.get("max_per_day_usd"))
        if per_trade is None or per_day is None:
            raise IdentityError("an identity policy has an invalid cap")
        raw_tokens = value.get("token_allowlist", [])
        if not isinstance(raw_tokens, list) or any(not isinstance(t, str) for t in raw_tokens):
            raise IdentityError("an identity policy has an invalid token allow-list")
        enabled = value.get("enabled", True)
        if not isinstance(enabled, bool):
            raise IdentityError("an identity policy has an invalid enabled flag")
        return cls(
            label=label,
            chain=chain,
            max_per_trade_usd=per_trade,
            max_per_day_usd=per_day,
            token_allowlist=tuple(raw_tokens),
            enabled=enabled,
        )


@dataclass(frozen=True)
class SigningIdentity:
    """One public handle and the policy that says what it may sign for."""

    handle: KeyHandle
    policy: IdentityPolicy

    def __post_init__(self) -> None:
        if self.handle.chain != self.policy.chain:
            raise IdentityError("a signing identity and its policy name the same chain")


def _decimal(value: object) -> Decimal | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = Decimal(value)
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _handle_to_dict(handle: KeyHandle) -> dict[str, str]:
    return {
        "handle_id": handle.handle_id,
        "owner": handle.owner,
        "custody": handle.custody,
        "chain": handle.chain,
        "address": handle.address,
        "fingerprint": handle.fingerprint,
    }


def _handle_from_dict(value: object) -> KeyHandle:
    if not isinstance(value, dict):
        raise IdentityError("an identity has no handle")
    fields: dict[str, str] = {}
    for name in ("handle_id", "owner", "custody", "chain", "address", "fingerprint"):
        item = value.get(name)
        if not isinstance(item, str) or not item:
            raise IdentityError("an identity handle is missing a public field")
        fields[name] = item
    if not is_fingerprint(fields["fingerprint"]):
        raise IdentityError("an identity handle carries a fingerprint, never a key")
    return KeyHandle(**fields)  # type: ignore[arg-type]


def _identity_to_dict(identity: SigningIdentity) -> dict[str, Any]:
    return {"handle": _handle_to_dict(identity.handle), "policy": identity.policy.to_dict()}


def _identity_from_dict(value: object) -> SigningIdentity:
    if not isinstance(value, dict):
        raise IdentityError("an identity record is not an object")
    return SigningIdentity(
        handle=_handle_from_dict(value.get("handle")),
        policy=IdentityPolicy.from_dict(value.get("policy")),
    )


@dataclass(frozen=True)
class IdentityStore:
    """The public identity list for one owner, persisted beside the encrypted vault.

    The file holds only handles and policies (no key material, no passphrase). It is
    rewritten atomically with mode 0600, and a record whose fingerprint changes under an
    existing handle id is refused rather than silently replacing the key behind it.
    """

    path: Path

    def _read(self) -> tuple[SigningIdentity, ...]:
        try:
            size = self.path.stat().st_size
        except FileNotFoundError:
            return ()
        if size > MAX_IDENTITY_FILE_BYTES:
            raise IdentityStoreError("the identity file is too large")
        try:
            document = json.loads(self.path.read_bytes())
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            raise IdentityStoreError("the identity file is not valid JSON") from None
        if not isinstance(document, dict) or set(document) != {"version", "identities"}:
            raise IdentityStoreError("the identity file has an invalid shape")
        if document["version"] != IDENTITY_FILE_VERSION:
            raise IdentityStoreError("the identity file version is not supported")
        records = document["identities"]
        if not isinstance(records, list):
            raise IdentityStoreError("the identity file has an invalid record list")
        return tuple(_identity_from_dict(item) for item in records)

    def _write(self, identities: tuple[SigningIdentity, ...]) -> None:
        payload = _canonical(
            {
                "version": IDENTITY_FILE_VERSION,
                "identities": [_identity_to_dict(item) for item in identities],
            }
        )
        if len(payload) > MAX_IDENTITY_FILE_BYTES:
            raise IdentityStoreError("the identity file is too large")
        temporary = ""
        try:
            with tempfile.NamedTemporaryFile(
                dir=self.path.parent, prefix=".identities-", delete=False
            ) as handle:
                temporary = handle.name
                handle.write(payload)
            owner_only(Path(temporary))
            Path(temporary).replace(self.path)
        except BaseException:
            if temporary:
                Path(temporary).unlink(missing_ok=True)
            raise

    def register(self, handle: KeyHandle, policy: IdentityPolicy) -> SigningIdentity:
        """Add one identity, or replace its policy when the same key is already listed."""
        identity = SigningIdentity(handle=handle, policy=policy)
        records = list(self._read())
        for index, existing in enumerate(records):
            if existing.handle.handle_id != handle.handle_id:
                continue
            if existing.handle != handle:
                raise IdentityError(
                    "a handle cannot change the owner, chain, address or key behind it"
                )
            records[index] = identity
            self._write(tuple(records))
            return identity
        self._write((*records, identity))
        return identity

    def identities(self, owner: str, *, chain: str | None = None) -> tuple[SigningIdentity, ...]:
        """Every identity this owner has, optionally narrowed to one chain."""
        return tuple(
            item
            for item in self._read()
            if item.handle.owner == owner and (chain is None or item.handle.chain == chain)
        )

    def all(self) -> tuple[SigningIdentity, ...]:
        """Every identity in the file, for the operator view. Public metadata only."""
        return self._read()

    def select(
        self, owner: str, *, chain: str, token: str, notional_usd: Decimal
    ) -> SigningIdentity | None:
        """The smallest-cap identity whose policy permits the trade, or ``None``.

        Deterministic and public: the caller does not say which key signs, and the answer
        is the same for the same query. A disabled identity is never returned.
        """
        candidates = [
            item
            for item in self.identities(owner, chain=chain)
            if item.policy.permits(token=token, notional_usd=notional_usd)
        ]
        if not candidates:
            return None
        return min(
            candidates, key=lambda item: (item.policy.max_per_trade_usd, item.handle.handle_id)
        )

    def enable(self, owner: str, handle_id: str, *, enabled: bool) -> SigningIdentity:
        """Turn one identity off or on without touching its key."""
        records = list(self._read())
        for index, item in enumerate(records):
            if item.handle.owner != owner or item.handle.handle_id != handle_id:
                continue
            updated = replace(item, policy=replace(item.policy, enabled=enabled))
            records[index] = updated
            self._write(tuple(records))
            return updated
        raise IdentityError("no identity has that handle for this owner")


__all__ = [
    "IDENTITY_FILE_VERSION",
    "MAX_IDENTITY_FILE_BYTES",
    "IdentityError",
    "IdentityPolicy",
    "IdentityStore",
    "IdentityStoreError",
    "SigningIdentity",
]
