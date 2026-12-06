# SPDX-License-Identifier: Apache-2.0
"""Load-time policy checks for plugin manifests.

The host reads a manifest before it starts any process. This module answers the
integrity questions at that point: does the declaration ask for key material, a
ledger write, a host it did not name, or limits above what the host will enforce?
Every refusal is a hard failure, never a warning, and carries a stable lowercase
reason beside the taxonomy code the manifest validator reports.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from .capabilities import CAPABILITIES

REASON_KEY_REQUEST = "key_request"
REASON_LEDGER_REQUEST = "ledger_request"
REASON_HOST_UNDECLARED = "host_undeclared"
REASON_LIMIT_EXCEEDS_HOST = "limit_exceeds_host"
REASON_SLOT_MISMATCH = "slot_mismatch"
REASON_HOST_INVALID = "host_invalid"
REASON_CAPABILITY_UNKNOWN = "capability_unknown"

REASONS: tuple[str, ...] = (
    REASON_KEY_REQUEST,
    REASON_LEDGER_REQUEST,
    REASON_HOST_UNDECLARED,
    REASON_HOST_INVALID,
    REASON_LIMIT_EXCEEDS_HOST,
    REASON_SLOT_MISMATCH,
    REASON_CAPABILITY_UNKNOWN,
)

# Exact tokens, not substrings: ``sign_request`` is a host-routed request to the
# user's wallet and is legal for a wallet slot; ``sign_with_key`` is not.
KEY_TOKENS: frozenset[str] = frozenset(
    {
        "api_key",
        "key",
        "private_key",
        "secret",
        "seed",
        "seed_phrase",
        "sign_with_key",
        "vault_key",
    }
)
LEDGER_TOKENS: frozenset[str] = frozenset(
    {"ledger", "ledger_write", "write_ledger", "broadcast", "submit_order"}
)

# A name that contains one of these stems asks for custody, not a capability. It is
# refused as a key request even when the exact token is not on the denylist, so a novel
# spelling (``privateKey``, ``seedWords``, ``master_key``) cannot walk past the registry
# check and reach the capability list.
KEY_STEMS: tuple[str, ...] = (
    "key",
    "seed",
    "mnemonic",
    "secret",
    "passphrase",
    "keyring",
    "private",
    "credential",
)

HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$")

# The host will never grant more than these. A plugin may ask for less.
HOST_LIMIT_MAXIMA: Mapping[str, float] = MappingProxyType(
    {
        "timeout_s": 30.0,
        "max_output_bytes": float(4 * 1024 * 1024),
        "cpu_s": 60.0,
        "address_space_bytes": float(512 * 1024 * 1024),
        "open_files": 64.0,
        "file_bytes": float(4 * 1024 * 1024),
    }
)


class PolicyRefusal(ValueError):
    """An integrity refusal from a manifest. ``reason`` is stable and safe to expose."""

    def __init__(self, reason: str, message: str, *, field: str = "") -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message
        self.field = field

    def to_dict(self) -> dict[str, str]:
        return {"reason": self.reason, "message": self.message, "field": self.field}


@dataclass(frozen=True)
class PolicyReport:
    """The checked declaration, safe to show in a catalogue."""

    slot: str | None
    network_hosts: tuple[str, ...]
    limits: Mapping[str, float | int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot": self.slot,
            "network_hosts": list(self.network_hosts),
            "limits": dict(self.limits),
        }


def check_token(token: object, *, field: str) -> str:
    """Refuse a declaration token that names a key or a ledger write."""
    if not isinstance(token, str) or not token.strip():
        raise PolicyRefusal(REASON_HOST_INVALID, f"{field} must be a non-empty string", field=field)
    value = token.strip().lower()
    if value in KEY_TOKENS:
        raise PolicyRefusal(
            REASON_KEY_REQUEST, f"{field} asks for key material: {value}", field=field
        )
    if value in LEDGER_TOKENS:
        raise PolicyRefusal(
            REASON_LEDGER_REQUEST, f"{field} asks for ledger or order access: {value}", field=field
        )
    return value


def _key_like(name: str) -> bool:
    return any(stem in name for stem in KEY_STEMS)


def check_capability(token: object, *, field: str) -> str:
    """Refuse a capability name the registry does not know.

    The denylist is exact-token only, so a novel key-like spelling walks past it. A
    declaration may name only a registered capability: a key-like unknown name is a key
    request, and any other unknown name is its own refusal so the manifest reports an
    unknown capability rather than a malformed manifest.
    """
    name = check_token(token, field=field)
    if name in CAPABILITIES:
        return name
    reason = REASON_KEY_REQUEST if _key_like(name) else REASON_CAPABILITY_UNKNOWN
    raise PolicyRefusal(
        reason,
        f"{field} asks for an undeclared capability: {name}",
        field=field,
    )


def check_host(host: object, *, field: str = "network_hosts") -> str:
    """Validate one explicitly declared host. Wildcards and URLs are refused."""
    if not isinstance(host, str) or not host.strip():
        raise PolicyRefusal(REASON_HOST_INVALID, f"{field} must be a non-empty host", field=field)
    value = host.strip().lower()
    if not HOST_RE.fullmatch(value) or len(value) > 253:
        raise PolicyRefusal(
            REASON_HOST_INVALID,
            f"{field} must be a bare hostname, got {host!r}",
            field=field,
        )
    return value


def check_host_allowed(host: str, declared: tuple[str, ...] | list[str]) -> str:
    """Refuse a host the manifest did not declare. The host calls this before a request."""
    value = check_host(host)
    if value not in declared:
        raise PolicyRefusal(
            REASON_HOST_UNDECLARED,
            f"host {value!r} is not declared by the plugin",
            field="network_hosts",
        )
    return value


def check_limits(limits: object, *, field: str = "limits") -> dict[str, float | int]:
    """Validate declared limits against the host's own maxima."""
    if limits is None:
        return {}
    if not isinstance(limits, Mapping):
        raise PolicyRefusal(REASON_HOST_INVALID, f"{field} must be an object", field=field)
    checked: dict[str, float | int] = {}
    for name, raw in limits.items():
        if name not in HOST_LIMIT_MAXIMA:
            raise PolicyRefusal(REASON_LIMIT_EXCEEDS_HOST, f"unknown limit {name!r}", field=field)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise PolicyRefusal(
                REASON_LIMIT_EXCEEDS_HOST, f"limit {name} must be a number", field=field
            )
        value = float(raw)
        if not math.isfinite(value) or value <= 0 or value > HOST_LIMIT_MAXIMA[name]:
            raise PolicyRefusal(
                REASON_LIMIT_EXCEEDS_HOST,
                f"limit {name} must be between 0 and {HOST_LIMIT_MAXIMA[name]:g}",
                field=field,
            )
        checked[name] = raw
    return checked


def check_manifest(data: Mapping[str, object]) -> PolicyReport:
    """Check a decoded manifest's declaration without importing plugin code."""
    slot = data.get("slot")
    kind = data.get("kind")
    if slot is not None:
        if not isinstance(slot, str) or not slot.strip():
            raise PolicyRefusal(
                REASON_SLOT_MISMATCH, "slot must be a non-empty string", field="slot"
            )
        if kind is not None and slot.strip() != kind:
            raise PolicyRefusal(
                REASON_SLOT_MISMATCH,
                f"slot {slot.strip()!r} does not match kind {kind!r}",
                field="slot",
            )
    # Every capability-shaped list is checked against the registry, not only the exact
    # denylist: a novel spelling such as ``secret_key`` or ``apiKey`` is a key request
    # even when it is not one of the tokens the denylist knows by name.
    for field in ("capabilities", "reads", "writes"):
        values = data.get(field, ())
        if isinstance(values, (list, tuple)):
            for value in values:
                check_capability(value, field=field)
    access = data.get("access", {})
    if isinstance(access, Mapping):
        for field in ("read", "write"):
            values = access.get(field, ())
            if isinstance(values, (list, tuple)):
                for value in values:
                    check_capability(value, field=f"access.{field}")
    hosts = data.get("network_hosts", ())
    declared: tuple[str, ...] = ()
    if isinstance(hosts, (list, tuple)):
        declared = tuple(check_host(host) for host in hosts)
    return PolicyReport(
        slot=None if slot is None else str(slot).strip(),
        network_hosts=declared,
        limits=check_limits(data.get("limits")),
    )


__all__ = [
    "REASONS",
    "REASON_CAPABILITY_UNKNOWN",
    "REASON_HOST_INVALID",
    "REASON_HOST_UNDECLARED",
    "REASON_KEY_REQUEST",
    "REASON_LEDGER_REQUEST",
    "REASON_LIMIT_EXCEEDS_HOST",
    "REASON_SLOT_MISMATCH",
    "HOST_LIMIT_MAXIMA",
    "KEY_STEMS",
    "KEY_TOKENS",
    "LEDGER_TOKENS",
    "PolicyRefusal",
    "PolicyReport",
    "check_capability",
    "check_host",
    "check_host_allowed",
    "check_limits",
    "check_manifest",
    "check_token",
]
