# SPDX-License-Identifier: AGPL-3.0-or-later
"""Manifest declarations are checked at load, before any plugin process starts.

Key requests, ledger writes, malformed or undeclared hosts and limits above the host's
own maxima are integrity refusals. The typed manifest gains slot, access, network-host
and limit fields without changing how older manifests load.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from ezchain_sdk.plugin import (
    HOST_LIMIT_MAXIMA,
    AccessDeclaration,
    PluginManifestError,
    PolicyRefusal,
    check_host,
    check_host_allowed,
    check_limits,
    check_manifest,
    check_token,
    discover_plugins,
    load_plugin_manifest,
    parse_plugin_manifest,
)
from ezchain_sdk.plugin.host import PluginHostError, run_plugin
from ezchain_sdk.plugin.policy import (
    REASON_HOST_INVALID,
    REASON_HOST_UNDECLARED,
    REASON_KEY_REQUEST,
    REASON_LEDGER_REQUEST,
    REASON_LIMIT_EXCEEDS_HOST,
    REASON_SLOT_MISMATCH,
)

VALID: dict[str, object] = {
    "schema": "ezchain.plugin/2",
    "id": "com.example.policy",
    "name": "Policy example",
    "version": "1.0.0",
    "kind": "data_source",
    "slot": "data_source",
    "capabilities": ["read_market"],
    "required_scopes": ["read"],
    "access": {"read": ["read_market"], "write": []},
    "network_hosts": ["api.example.invalid", "cdn.example.invalid"],
    "limits": {"timeout_s": 5, "max_output_bytes": 65536},
    "compatibility": {"manifest": "2", "host": ">=0.1.0,<0.2.0"},
    "config_schema": {"type": "object", "additionalProperties": False},
    "license": "Apache-2.0",
    "author": "Example Author",
    "source_hash": "sha256:" + "a" * 64,
    "entrypoint": "example.plugin:Source",
}


def manifest(**changes: object) -> dict[str, object]:
    data = copy.deepcopy(VALID)
    data.update(changes)
    return data


def write_plugin(root: Path, data: object) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    path = root / "ezchain.plugin.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    (root / "contract_test.py").write_text(
        "def run():\n    raise RuntimeError('must not start')\n", encoding="utf-8"
    )
    return path


def test_new_fields_parse_to_typed_json_safe_values() -> None:
    record = parse_plugin_manifest(VALID)
    assert record.slot == "data_source"
    assert isinstance(record.access, AccessDeclaration)
    assert record.access.read == ("read_market",)
    assert record.access.write == ()
    assert record.network_hosts == ("api.example.invalid", "cdn.example.invalid")
    assert record.limits == {"timeout_s": 5, "max_output_bytes": 65536}
    body = record.to_dict()
    assert body["slot"] == "data_source"
    assert body["access"] == {"read": ["read_market"], "write": []}
    assert body["network_hosts"] == ["api.example.invalid", "cdn.example.invalid"]


def test_older_manifests_without_the_new_fields_still_load(tmp_path: Path) -> None:
    data = manifest()
    for field in ("slot", "access", "network_hosts", "limits"):
        data.pop(field)
    path = write_plugin(tmp_path / "old", data)
    record = load_plugin_manifest(path)
    assert record.slot is None
    assert record.access == AccessDeclaration()
    assert record.network_hosts == ()
    assert record.limits == {}


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"slot": "venue"}, REASON_SLOT_MISMATCH),
        ({"access": {"read": ["private_key"]}}, REASON_KEY_REQUEST),
        ({"access": {"write": ["seed_phrase"]}}, REASON_KEY_REQUEST),
        ({"capabilities": ["api_key"]}, REASON_KEY_REQUEST),
        ({"access": {"write": ["ledger_write"]}}, REASON_LEDGER_REQUEST),
        ({"capabilities": ["broadcast"]}, REASON_LEDGER_REQUEST),
        ({"network_hosts": ["*"]}, REASON_HOST_INVALID),
        ({"network_hosts": ["https://example.invalid/path"]}, REASON_HOST_INVALID),
        ({"limits": {"timeout_s": 60}}, REASON_LIMIT_EXCEEDS_HOST),
        ({"limits": {"cpu_s": 0}}, REASON_LIMIT_EXCEEDS_HOST),
        ({"limits": {"made_up": 1}}, REASON_LIMIT_EXCEEDS_HOST),
    ],
)
def test_refusal_reasons(changes: dict[str, object], reason: str) -> None:
    """The policy layer names each integrity refusal before parsing finishes."""
    data = manifest(**changes)
    with pytest.raises(PolicyRefusal) as excinfo:
        check_manifest(data)
    assert excinfo.value.reason == reason
    assert excinfo.value.to_dict()["reason"] == reason


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"slot": "venue"}, REASON_SLOT_MISMATCH),
        ({"access": {"read": ["private_key"]}}, REASON_KEY_REQUEST),
        ({"access": {"write": ["ledger_write"]}}, REASON_LEDGER_REQUEST),
        ({"network_hosts": ["*"]}, REASON_HOST_INVALID),
        ({"limits": {"timeout_s": 60}}, REASON_LIMIT_EXCEEDS_HOST),
    ],
)
def test_loading_refuses_before_any_process_starts(
    tmp_path: Path, changes: dict[str, object], reason: str
) -> None:
    path = write_plugin(tmp_path / "refused", manifest(**changes))
    with pytest.raises(PluginManifestError) as excinfo:
        load_plugin_manifest(path)
    assert excinfo.value.code == "PLUGIN_MANIFEST_INVALID"
    assert reason in excinfo.value.message
    issues = discover_plugins(tmp_path / "refused").issues
    assert issues and reason in issues[0].message
    with pytest.raises(PluginHostError) as host_exc:
        run_plugin(tmp_path / "refused", {"entrypoint": "contract_test:run"})
    assert host_exc.value.reason == "manifest_invalid"


def test_undeclared_host_is_refused_by_the_runtime_check() -> None:
    assert (
        check_host_allowed("api.example.invalid", ["api.example.invalid"]) == "api.example.invalid"
    )
    with pytest.raises(PolicyRefusal) as excinfo:
        check_host_allowed("evil.example.invalid", ["api.example.invalid"])
    assert excinfo.value.reason == REASON_HOST_UNDECLARED


def test_host_maxima_bound_every_limit() -> None:
    for name, maximum in HOST_LIMIT_MAXIMA.items():
        with pytest.raises(PolicyRefusal) as excinfo:
            check_limits({name: maximum + 1})
        assert excinfo.value.reason == REASON_LIMIT_EXCEEDS_HOST
        assert check_limits({name: max(1, maximum / 2)}) == {name: max(1, maximum / 2)}


def test_declaration_tokens_refuse_key_material_and_ledger_writes() -> None:
    with pytest.raises(PolicyRefusal) as key_exc:
        check_token("SEED_PHRASE", field="access.read")
    assert key_exc.value.reason == REASON_KEY_REQUEST
    with pytest.raises(PolicyRefusal) as ledger_exc:
        check_token("write_ledger", field="access.write")
    assert ledger_exc.value.reason == REASON_LEDGER_REQUEST
    # sign_request is a host-routed request to the user's wallet, not a key.
    assert check_token("sign_request", field="access.write") == "sign_request"


def test_check_host_rejects_wildcards_schemes_and_empty_values() -> None:
    for value in ("", "*", "https://example.invalid", "under_score", "a/b"):
        with pytest.raises(PolicyRefusal) as excinfo:
            check_host(value)
        assert excinfo.value.reason == REASON_HOST_INVALID


def test_report_is_json_safe() -> None:
    report = check_manifest(VALID)
    body: dict[str, Any] = report.to_dict()
    assert json.loads(json.dumps(body)) == body


@pytest.mark.parametrize(
    "token",
    [
        "secret_key",
        "mnemonic",
        "keyring",
        "sign_with_seed",
        "privateKey",
        "apiKey",
        "seedWords",
        "master_key",
    ],
)
def test_novel_key_like_names_are_refused_in_access(token: str) -> None:
    """A key request is refused even when the name is not a known exact token."""
    with pytest.raises(PolicyRefusal) as excinfo:
        check_manifest(manifest(access={"read": [token]}))
    assert excinfo.value.reason == REASON_KEY_REQUEST
    with pytest.raises(PolicyRefusal) as excinfo:
        check_manifest(manifest(access={"write": [token]}))
    assert excinfo.value.reason == REASON_KEY_REQUEST
    # The same allowlist covers every capability-shaped list, not only access.*, and a
    # key-like name is a key request there too.
    for field in ("capabilities", "reads", "writes"):
        with pytest.raises(PolicyRefusal) as excinfo:
            check_manifest(manifest(**{field: [token]}))
        assert excinfo.value.reason == REASON_KEY_REQUEST


def test_an_unknown_capability_that_is_not_key_like_is_its_own_refusal() -> None:
    with pytest.raises(PolicyRefusal) as excinfo:
        check_manifest(manifest(capabilities=["teleport"]))
    assert excinfo.value.reason == "capability_unknown"


def test_nan_limit_is_refused() -> None:
    """NaN is not a finite, JSON-safe limit value."""
    with pytest.raises(PolicyRefusal) as excinfo:
        check_manifest(manifest(limits={"timeout_s": float("nan")}))
    assert excinfo.value.reason == REASON_LIMIT_EXCEEDS_HOST
    body = excinfo.value.to_dict()
    assert json.loads(json.dumps(body)) == body
