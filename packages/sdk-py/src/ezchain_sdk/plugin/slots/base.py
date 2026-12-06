# SPDX-License-Identifier: Apache-2.0
"""The shared shape of a plugin slot contract and its contract-test report.

A slot contract is data the host can check before it starts a plugin process: the
methods a plugin must implement, the JSON shape each method returns, and the host
capabilities it may declare. Nothing here imports a plugin module or opens a socket.

The report a plugin emits is JSON-safe by construction: values cross the isolation
host's one-request/one-response protocol as data, never as callables, keys or handles.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# These are host diagnostics in the same lowercase namespace as the isolation host's
# reasons (manifest_invalid, timeout, ...). They are not money-path reason codes.
REASON_SLOT_UNKNOWN = "slot_unknown"
REASON_REPORT_INVALID = "contract_report_invalid"
REASON_SLOT_MISMATCH = "contract_slot_mismatch"
REASON_PLUGIN_MISMATCH = "contract_plugin_mismatch"
REASON_MISSING_METHOD = "contract_missing_method"
REASON_UNKNOWN_METHOD = "contract_unknown_method"
REASON_METHOD_FAILED = "contract_method_failed"
REASON_BAD_RESULT = "contract_bad_result"
REASON_FORBIDDEN_FIELD = "contract_forbidden_field"

REASONS: tuple[str, ...] = (
    REASON_SLOT_UNKNOWN,
    REASON_REPORT_INVALID,
    REASON_SLOT_MISMATCH,
    REASON_PLUGIN_MISMATCH,
    REASON_MISSING_METHOD,
    REASON_UNKNOWN_METHOD,
    REASON_METHOD_FAILED,
    REASON_BAD_RESULT,
    REASON_FORBIDDEN_FIELD,
)

_REPORT_KEYS = frozenset({"slot", "plugin", "methods"})
_ENTRY_KEYS = frozenset({"ok", "value"})
_JSON_SCALARS = (str, int, float, bool, type(None))


class SlotError(ValueError):
    """A slot name the SDK does not know. ``code`` is stable and safe to expose."""

    def __init__(self, slot: str) -> None:
        super().__init__(f"unknown plugin slot: {slot}")
        self.code = REASON_SLOT_UNKNOWN
        self.slot = slot

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": str(self), "slot": self.slot}


class ContractViolation(ValueError):
    """A contract-test refusal. ``code`` is stable and safe to expose."""

    def __init__(self, code: str, message: str, *, method: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.method = method

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "message": self.message,
            "method": self.method,
        }


@dataclass(frozen=True)
class MethodContract:
    """One method the contract test exercises, and the shape it must return."""

    name: str
    params: tuple[str, ...]
    result_shape: str
    result_kind: str  # "object" or "array"
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "params": list(self.params),
            "result_shape": self.result_shape,
            "result_kind": self.result_kind,
            "description": self.description,
        }


@dataclass(frozen=True)
class SlotContract:
    """The typed, declarative description of one plugin slot."""

    slot: str
    kind: str
    summary: str
    methods: tuple[MethodContract, ...]
    shapes: Mapping[str, tuple[str, ...]]
    capabilities: tuple[str, ...]
    forbidden_fields: tuple[str, ...] = ()

    @property
    def method_names(self) -> tuple[str, ...]:
        return tuple(method.name for method in self.methods)

    def to_dict(self) -> dict[str, Any]:
        return {
            "slot": self.slot,
            "kind": self.kind,
            "summary": self.summary,
            "methods": [method.to_dict() for method in self.methods],
            "shapes": {name: list(keys) for name, keys in self.shapes.items()},
            "capabilities": list(self.capabilities),
            "forbidden_fields": list(self.forbidden_fields),
        }


@dataclass(frozen=True)
class ContractReport:
    """A validated contract-test report, safe to show in a catalogue."""

    slot: str
    plugin: str
    methods: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {"slot": self.slot, "plugin": self.plugin, "methods": list(self.methods)}


def _json_safe(value: object) -> bool:
    if isinstance(value, _JSON_SCALARS):
        if isinstance(value, float) and not math.isfinite(value):
            return False
        return True
    if isinstance(value, str):
        return True
    if isinstance(value, Mapping):
        return all(isinstance(key, str) and _json_safe(item) for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return all(_json_safe(item) for item in value)
    return False


def _check_value(
    value: object,
    contract: SlotContract,
    method: MethodContract,
) -> None:
    keys = contract.shapes[method.result_shape]
    items: Sequence[object]
    if method.result_kind == "array":
        if not isinstance(value, (list, tuple)):
            raise ContractViolation(
                REASON_BAD_RESULT,
                f"{method.name} must return an array of {method.result_shape}",
                method=method.name,
            )
        items = value
    elif method.result_kind == "object":
        items = (value,)
    else:  # pragma: no cover - contracts are module constants, checked by tests
        raise ContractViolation(
            REASON_BAD_RESULT,
            f"unknown result kind {method.result_kind!r}",
            method=method.name,
        )
    for item in items:
        if not isinstance(item, Mapping):
            raise ContractViolation(
                REASON_BAD_RESULT,
                f"{method.name} must return {method.result_kind} of objects",
                method=method.name,
            )
        missing = [key for key in keys if key not in item]
        if missing:
            raise ContractViolation(
                REASON_BAD_RESULT,
                f"{method.name} result is missing {', '.join(missing)}",
                method=method.name,
            )
        forbidden = [key for key in contract.forbidden_fields if key in item]
        if forbidden:
            raise ContractViolation(
                REASON_FORBIDDEN_FIELD,
                f"{method.name} result contains forbidden field(s): {', '.join(forbidden)}",
                method=method.name,
            )
        if not _json_safe(item):
            raise ContractViolation(
                REASON_BAD_RESULT,
                f"{method.name} result is not JSON-safe (non-finite number or non-data value)",
                method=method.name,
            )


def validate_report(
    contract: SlotContract,
    report: object,
    *,
    plugin_id: str,
) -> ContractReport:
    """Validate one plugin contract report; raise :class:`ContractViolation` on failure."""
    if not isinstance(report, Mapping) or set(report) != _REPORT_KEYS:
        raise ContractViolation(
            REASON_REPORT_INVALID,
            "contract report must be an object with slot, plugin and methods",
        )
    if report["slot"] != contract.slot:
        raise ContractViolation(
            REASON_SLOT_MISMATCH,
            f"report declares slot {report['slot']!r}; expected {contract.slot!r}",
        )
    if report["plugin"] != plugin_id:
        raise ContractViolation(
            REASON_PLUGIN_MISMATCH,
            f"report declares plugin {report['plugin']!r}; manifest says {plugin_id!r}",
        )
    methods = report["methods"]
    if not isinstance(methods, Mapping):
        raise ContractViolation(
            REASON_REPORT_INVALID, "methods must be an object keyed by method name"
        )
    required = contract.method_names
    missing = [name for name in required if name not in methods]
    if missing:
        raise ContractViolation(
            REASON_MISSING_METHOD,
            f"missing required method(s): {', '.join(missing)}",
            method=missing[0],
        )
    unknown = sorted(set(methods) - set(required))
    if unknown:
        raise ContractViolation(
            REASON_UNKNOWN_METHOD,
            f"unknown method(s): {', '.join(unknown)}",
            method=unknown[0],
        )
    for method in contract.methods:
        entry = methods[method.name]
        if not isinstance(entry, Mapping) or set(entry) != _ENTRY_KEYS:
            raise ContractViolation(
                REASON_REPORT_INVALID,
                f"{method.name} entry must be an object with ok and value",
                method=method.name,
            )
        if entry["ok"] is not True:
            raise ContractViolation(
                REASON_METHOD_FAILED,
                f"{method.name} did not complete",
                method=method.name,
            )
        _check_value(
            entry["value"],
            contract,
            method,
        )
    return ContractReport(slot=contract.slot, plugin=plugin_id, methods=required)


def register(contract: SlotContract, registry: dict[str, SlotContract]) -> None:
    """Add one contract to a registry, refusing duplicate slot names."""
    if contract.slot in registry:
        raise ValueError(f"duplicate slot contract: {contract.slot}")
    registry[contract.slot] = contract


_REGISTRY: dict[str, SlotContract] = {}


def register_slot(contract: SlotContract) -> SlotContract:
    """Register a slot contract at import time. Used by the per-slot modules."""
    register(contract, _REGISTRY)
    return contract


# The modules under this package register their contracts at import time. The public
# surface in ``__init__`` freezes the name tuple after every module has been imported.
SLOTS: Mapping[str, SlotContract] = _REGISTRY


def contract_for(slot: str) -> SlotContract:
    """The contract for ``slot``; raise :class:`SlotError` for an unknown slot."""
    try:
        return _REGISTRY[slot]
    except KeyError as exc:
        raise SlotError(slot) from exc


__all__ = [
    "REASONS",
    "REASON_BAD_RESULT",
    "REASON_FORBIDDEN_FIELD",
    "REASON_METHOD_FAILED",
    "REASON_MISSING_METHOD",
    "REASON_PLUGIN_MISMATCH",
    "REASON_REPORT_INVALID",
    "REASON_SLOT_MISMATCH",
    "REASON_SLOT_UNKNOWN",
    "REASON_UNKNOWN_METHOD",
    "SLOTS",
    "ContractReport",
    "ContractViolation",
    "MethodContract",
    "SlotContract",
    "SlotError",
    "contract_for",
    "register_slot",
    "validate_report",
]
