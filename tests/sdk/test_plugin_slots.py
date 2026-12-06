# SPDX-License-Identifier: AGPL-3.0-or-later
"""Slot contracts and the contract test any plugin can run.

The seven reference plugins are exercised end to end: the host validates a manifest,
starts one restricted child, and judges the report against the typed contract. A bad
manifest must be refused before a child starts; a bad report must carry a stable code.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from ezchain_sdk.plugin import CAPABILITIES, KINDS, SLOT_NAMES, SlotError, contract_for
from ezchain_sdk.plugin.capabilities import host_scope, host_surface
from ezchain_sdk.plugin.cli import EXIT_INVALID, EXIT_OK, main
from ezchain_sdk.plugin.contract_test import (
    REASON_MANIFEST_INVALID,
    REASON_SLOT_UNKNOWN,
    run_contract_test,
)
from ezchain_sdk.plugin.slots import (
    REASON_BAD_RESULT,
    REASON_FORBIDDEN_FIELD,
    REASON_MISSING_METHOD,
    REASON_PLUGIN_MISMATCH,
    REASON_SLOT_MISMATCH,
    ContractViolation,
    validate_report,
)
from ezchain_sdk.plugin.slots import (
    REASON_SLOT_UNKNOWN as SLOT_UNKNOWN_CODE,
)

TEMPLATES = Path(__file__).resolve().parents[2] / "packages/sdk-py/src/ezchain_sdk/templates/slots"
SLOTS = tuple(sorted(path.name for path in TEMPLATES.iterdir() if path.is_dir()))


def _write_plugin(root: Path, *, kind: str, report: dict[str, Any]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((TEMPLATES / kind / "ezchain.plugin.json").read_text(encoding="utf-8"))
    manifest["id"] = "com.example.contract_check"
    (root / "ezchain.plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "contract_test.py").write_text(
        "def run():\n    return " + repr(report) + "\n", encoding="utf-8"
    )
    return root


def _report(slot: str, methods: dict[str, Any]) -> dict[str, Any]:
    return {"slot": slot, "plugin": "com.example.contract_check", "methods": methods}


def test_registry_has_one_contract_per_slot_and_every_slot_has_a_template() -> None:
    assert SLOTS == (
        "ai_provider",
        "data_source",
        "ml",
        "output",
        "strategy",
        "venue",
        "wallet",
    )
    assert SLOT_NAMES == SLOTS
    for slot in SLOTS:
        contract = contract_for(slot)
        assert contract.slot == slot
        assert contract.kind == slot
        assert contract.kind in KINDS
        assert contract.methods
        assert set(contract.capabilities) <= set(CAPABILITIES)
        assert set(contract.shapes) >= {method.result_shape for method in contract.methods}


def test_unknown_slot_is_a_typed_refusal() -> None:
    with pytest.raises(SlotError) as excinfo:
        contract_for("not_a_slot")
    assert excinfo.value.code == SLOT_UNKNOWN_CODE
    assert excinfo.value.to_dict()["slot"] == "not_a_slot"


@pytest.mark.parametrize("slot", SLOTS)
def test_reference_plugin_passes_the_contract_test(slot: str) -> None:
    verdict = run_contract_test(TEMPLATES / slot)
    assert verdict.ok
    assert verdict.reason == "ok"
    assert verdict.slot == slot
    assert verdict.plugin.startswith("template.")
    assert set(verdict.methods) == set(contract_for(slot).method_names)


@pytest.mark.parametrize("slot", SLOTS)
def test_cli_test_exits_zero_for_a_conforming_plugin(
    slot: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["test", "--path", str(TEMPLATES / slot)]) == EXIT_OK
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_reference_manifest_source_hash_matches_the_implementation() -> None:
    for slot in SLOTS:
        manifest = json.loads((TEMPLATES / slot / "ezchain.plugin.json").read_text())
        digest = hashlib.sha256((TEMPLATES / slot / f"{slot}.py").read_bytes()).hexdigest()
        assert manifest["source_hash"] == f"sha256:{digest}"


def test_no_reference_plugin_contains_key_material_or_ledger_writes() -> None:
    forbidden = ("private_key", "seed_phrase", "ledger_write", "api_key")
    for slot in SLOTS:
        for source in (TEMPLATES / slot).glob("*.py"):
            text = source.read_text(encoding="utf-8")
            assert not any(token in text for token in forbidden), source


def test_new_capabilities_have_a_declared_host_surface_and_scope() -> None:
    assert host_scope("sign_request") == "trade"
    assert "user's wallet signs" in host_surface("sign_request")
    assert host_scope("provide_model") == "config"
    assert host_scope("emit_output") == "read"


def test_manifest_is_checked_before_any_plugin_process_starts(tmp_path: Path) -> None:
    root = tmp_path / "bad_manifest"
    root.mkdir(parents=True)
    (root / "ezchain.plugin.json").write_text("{not json", encoding="utf-8")
    (root / "contract_test.py").write_text("raise RuntimeError('must not run')\n", encoding="utf-8")
    verdict = run_contract_test(root)
    assert not verdict.ok
    assert verdict.reason == REASON_MANIFEST_INVALID
    assert main(["test", "--path", str(root)]) == EXIT_INVALID


def test_unknown_slot_kind_is_refused_before_a_process_starts(tmp_path: Path) -> None:
    root = _write_plugin(
        tmp_path / "bad_slot",
        kind="ml",
        report=_report("ml", {"models": {"ok": True, "value": [{"model_id": "x"}]}}),
    )
    manifest = json.loads((root / "ezchain.plugin.json").read_text())
    manifest["kind"] = "agent_tool"
    (root / "ezchain.plugin.json").write_text(json.dumps(manifest), encoding="utf-8")
    verdict = run_contract_test(root)
    assert not verdict.ok
    assert verdict.reason == REASON_SLOT_UNKNOWN


def test_missing_method_is_a_typed_refusal(tmp_path: Path) -> None:
    root = _write_plugin(
        tmp_path / "missing_method",
        kind="ml",
        report=_report("ml", {"models": {"ok": True, "value": [{"model_id": "x"}]}}),
    )
    verdict = run_contract_test(root)
    assert not verdict.ok
    assert verdict.reason == REASON_MISSING_METHOD
    assert "score" in verdict.message


def test_forbidden_field_is_a_typed_refusal(tmp_path: Path) -> None:
    report = _report(
        "ml",
        {
            "models": {
                "ok": True,
                "value": [{"model_id": "x", "version": "1", "input_schema": {}, "api_key": "TEST"}],
            },
            "score": {
                "ok": True,
                "value": {
                    "model_id": "x",
                    "version": "1",
                    "score": 0.0,
                    "input_schema": {},
                },
            },
            "forecast": {"ok": True, "value": []},
        },
    )
    root = _write_plugin(tmp_path / "forbidden", kind="ml", report=report)
    verdict = run_contract_test(root)
    assert not verdict.ok
    assert verdict.reason == REASON_FORBIDDEN_FIELD


@pytest.mark.parametrize(
    ("report", "reason"),
    [
        (_report("wallet", {}), REASON_SLOT_MISMATCH),
        (
            {
                "slot": "ml",
                "plugin": "somebody.else",
                "methods": {"models": {"ok": True, "value": []}},
            },
            REASON_PLUGIN_MISMATCH,
        ),
    ],
)
def test_report_identity_must_match_the_manifest(report: dict[str, Any], reason: str) -> None:
    contract = contract_for("ml")
    with pytest.raises(ContractViolation) as excinfo:
        validate_report(contract, report, plugin_id="com.example.contract_check")
    assert excinfo.value.code == reason


def test_non_finite_number_is_not_a_valid_value() -> None:
    contract = contract_for("ml")
    report = _report(
        "ml",
        {
            "models": {"ok": True, "value": []},
            "score": {
                "ok": True,
                "value": {
                    "model_id": "x",
                    "version": "1",
                    "score": float("nan"),
                    "input_schema": {},
                },
            },
            "forecast": {"ok": True, "value": []},
        },
    )
    with pytest.raises(ContractViolation) as excinfo:
        validate_report(contract, report, plugin_id="com.example.contract_check")
    assert excinfo.value.code == REASON_BAD_RESULT
