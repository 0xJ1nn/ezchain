# SPDX-License-Identifier: Apache-2.0
"""Run a plugin's contract test and judge its report without trusting the plugin.

Manifest validation happens before any process starts. A conforming plugin exposes a
``contract_test:run`` entrypoint that returns a JSON report; the host compares that report
with the typed contract for the manifest's slot. Every refusal carries a stable reason.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .host import PluginHostError, run_plugin
from .loader import discover_plugins
from .slots import ContractViolation, SlotError, contract_for, validate_report

REASON_MANIFEST_INVALID = "manifest_invalid"
REASON_PLUGIN_NOT_FOUND = "plugin_not_found"
REASON_SLOT_UNKNOWN = "slot_unknown"
REASON_HOST_REFUSED = "host_refused"
CONTRACT_ENTRYPOINT = "contract_test:run"


@dataclass(frozen=True)
class ContractTestResult:
    """The verdict of one contract test. JSON-safe and safe to show to a user."""

    ok: bool
    reason: str
    message: str
    slot: str | None = None
    plugin: str | None = None
    methods: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "reason": self.reason,
            "message": self.message,
            "slot": self.slot,
            "plugin": self.plugin,
            "methods": list(self.methods),
        }


def _refusal(reason: str, message: str) -> ContractTestResult:
    return ContractTestResult(ok=False, reason=reason, message=message)


def run_contract_test(path: str | Path, *, host_version: str | None = None) -> ContractTestResult:
    """Validate, then exercise one plugin's contract. Never starts a process on a bad manifest."""
    discovery = discover_plugins(path, host_version=host_version)
    if discovery.issues:
        issue = discovery.issues[0]
        return _refusal(REASON_MANIFEST_INVALID, f"{issue.code}: {issue.message}")
    if len(discovery.records) != 1:
        return _refusal(
            REASON_PLUGIN_NOT_FOUND,
            f"expected exactly one plugin manifest in {path}; found {len(discovery.records)}",
        )
    record = discovery.records[0]
    slot = record.manifest.kind
    try:
        contract = contract_for(slot)
    except SlotError as exc:
        return _refusal(REASON_SLOT_UNKNOWN, str(exc))
    try:
        response = run_plugin(
            record.root,
            {"entrypoint": CONTRACT_ENTRYPOINT},
            host_version=host_version,
        )
    except PluginHostError as exc:
        return _refusal(exc.reason, exc.message)
    try:
        report = validate_report(contract, response.result, plugin_id=record.plugin_id)
    except ContractViolation as exc:
        return _refusal(exc.code, exc.message)
    return ContractTestResult(
        ok=True,
        reason="ok",
        message=f"{record.plugin_id} satisfies the {slot} contract",
        slot=slot,
        plugin=record.plugin_id,
        methods=report.methods,
    )


__all__ = [
    "CONTRACT_ENTRYPOINT",
    "REASON_HOST_REFUSED",
    "REASON_MANIFEST_INVALID",
    "REASON_PLUGIN_NOT_FOUND",
    "REASON_SLOT_UNKNOWN",
    "ContractTestResult",
    "run_contract_test",
]
