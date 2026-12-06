# SPDX-License-Identifier: AGPL-3.0-or-later
"""Plugin catalogue, local install, enablement, capabilities, logs and limits."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from ezchain_api.deps import get_plugin_registry
from ezchain_api.models import StrategyRow, StrategyRunRow
from ezchain_api.routers import plugins
from ezchain_api.services.plugin_runtime import (
    PaperPluginRuntime,
    PluginDisabled,
    PluginEnablement,
)
from ezchain_engine import PluginRegistry

MANIFEST = {
    "id": "com.example.runtime",
    "name": "Runtime test plugin",
    "version": "1.0.0",
    "sdk": ">=1,<2",
    "entrypoint": "runtime_plugin:Plugin",
    "permissions": ["read_market", "submit_intent"],
    "chains": ["solana"],
    "params_schema": {"type": "object", "additionalProperties": False},
}


@pytest.fixture
def registry(tmp_path: Path) -> PluginRegistry:
    root = tmp_path / "runtime_plugin"
    root.mkdir()
    (root / "ezchain.plugin.json").write_text(json.dumps(MANIFEST), encoding="utf-8")
    return PluginRegistry(paths=[root], include_entry_points=False)


def client_for_registry(client_for: Any, registry: PluginRegistry) -> TestClient:
    return client_for(plugins.router, overrides={get_plugin_registry: lambda: registry})


def test_plugins_are_off_until_enabled_and_enablement_is_idempotent(
    client_for: Any, registry: PluginRegistry
) -> None:
    client = client_for_registry(client_for, registry)
    listed = client.get("/api/v1/plugins").json()
    assert listed["plugins"][0]["enabled"] is False
    assert listed["enabled"] == {}

    assert client.post("/api/v1/plugins/com.example.runtime/enable").json() == {
        "plugin_id": "com.example.runtime",
        "enabled": True,
    }
    client.post("/api/v1/plugins/com.example.runtime/enable")
    assert client.get("/api/v1/plugins/com.example.runtime").json()["enabled"] is True
    client.post("/api/v1/plugins/com.example.runtime/disable")
    client.post("/api/v1/plugins/com.example.runtime/disable")
    assert client.get("/api/v1/plugins").json()["enabled"] == {}


def test_unknown_plugin_is_refused_by_every_state_endpoint(
    client_for: Any, registry: PluginRegistry
) -> None:
    client = client_for_registry(client_for, registry)
    for method, path in (
        ("post", "/api/v1/plugins/com.example.missing/enable"),
        ("post", "/api/v1/plugins/com.example.missing/disable"),
        ("get", "/api/v1/plugins/com.example.missing/capabilities"),
        ("get", "/api/v1/plugins/com.example.missing/logs"),
        ("get", "/api/v1/plugins/com.example.missing/limits"),
    ):
        response = getattr(client, method)(path)
        assert response.status_code == 404
        assert response.json()["detail"]["code"] == "PLUGIN_NOT_FOUND"


def test_capabilities_report_only_the_manifest_declaration(
    client_for: Any, registry: PluginRegistry
) -> None:
    client = client_for_registry(client_for, registry)
    body = client.get("/api/v1/plugins/com.example.runtime/capabilities").json()
    assert body["enabled"] is False
    assert set(body["permissions"]) == {"read_market", "submit_intent"}
    assert body["entrypoint"] == "runtime_plugin:Plugin"
    assert body["chains"] == ["solana"]
    assert "private_key" not in json.dumps(body)


def test_install_validates_a_local_folder_without_importing_code(
    client_for: Any, registry: PluginRegistry, tmp_path: Path
) -> None:
    client = client_for_registry(client_for, registry)
    folder = tmp_path / "installed"
    folder.mkdir()
    (folder / "ezchain.plugin.json").write_text(
        json.dumps({**MANIFEST, "id": "com.example.installed"}), encoding="utf-8"
    )
    (folder / "runtime_plugin.py").write_text("raise RuntimeError('must not import')\n")
    installed = client.post("/api/v1/plugins/install", json={"path": str(folder)})
    assert installed.status_code == 200
    assert installed.json()["plugin"]["id"] == "com.example.installed"
    assert {item["id"] for item in client.get("/api/v1/plugins").json()["plugins"]} == {
        "com.example.installed",
        "com.example.runtime",
    }

    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "ezchain.plugin.json").write_text("{not json", encoding="utf-8")
    refused = client.post("/api/v1/plugins/install", json={"path": str(bad)})
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "PLUGIN_MANIFEST_INVALID"

    empty = tmp_path / "empty"
    empty.mkdir()
    assert (
        client.post("/api/v1/plugins/install", json={"path": str(empty)}).json()["detail"]["code"]
        == "PLUGIN_MANIFEST_MISSING"
    )
    assert (
        client.post("/api/v1/plugins/install", json={"path": str(tmp_path / "nowhere")}).json()[
            "detail"
        ]["code"]
        == "PLUGIN_PATH_MISSING"
    )


def test_logs_are_scoped_to_one_plugin_and_bounded(
    client_for: Any, registry: PluginRegistry, session: Session
) -> None:
    strategy = StrategyRow(
        name="plugin run",
        chain="solana",
        token_address="TEST_ONLY_TOKEN",
        token_symbol="TEST",
        kind="plugin",
        params={},
        plugin_id="com.example.runtime",
        plugin_version="1.0.0",
    )
    other = StrategyRow(
        name="other plugin",
        chain="solana",
        token_address="TEST_ONLY_TOKEN",
        token_symbol="TEST",
        kind="plugin",
        params={},
        plugin_id="com.example.other",
        plugin_version="1.0.0",
    )
    session.add_all([strategy, other])
    session.flush()
    now = datetime.now(UTC)
    session.add_all(
        [
            StrategyRunRow(
                strategy_id=strategy.id,
                action="hold",
                reason="PLUGIN_NO_ACTION",
                inputs={"logs": [{"level": "info", "message": "one"}]},
                created_at=now,
            ),
            StrategyRunRow(
                strategy_id=other.id,
                action="hold",
                reason="PLUGIN_NO_ACTION",
                inputs={"logs": [{"level": "info", "message": "not mine"}]},
                created_at=now,
            ),
        ]
    )
    session.commit()

    client = client_for_registry(client_for, registry)
    body = client.get("/api/v1/plugins/com.example.runtime/logs", params={"limit": 1}).json()
    assert body["plugin_id"] == "com.example.runtime"
    assert [item["message"] for item in body["logs"]] == ["one"]
    assert all(item["plugin_id"] == "com.example.runtime" for item in body["logs"])


def test_limits_are_the_host_limits_not_a_plugin_request(
    client_for: Any, registry: PluginRegistry
) -> None:
    client = client_for_registry(client_for, registry)
    body = client.get("/api/v1/plugins/com.example.runtime/limits").json()
    assert body["host"]["timeout_s"] == 5.0
    assert body["host"]["memory_mb"] == 512
    assert body["host"]["cpu_s"] == 10
    assert body["proposes_only"] is True
    assert body["allocation"]["max_positions"] == 10


def test_disabled_plugin_cannot_build_a_tick_context() -> None:
    enablement = PluginEnablement()
    record = SimpleNamespace(manifest=SimpleNamespace(timeframes=(), permissions=()))
    runtime = PaperPluginRuntime(
        candle_source=object(),
        snapshot_source=object(),
        settings=object(),
        registry=SimpleNamespace(require=lambda _plugin_id: record),
        enablement=enablement,
    )
    strategy = SimpleNamespace(plugin_id="com.example.runtime")
    with pytest.raises(PluginDisabled) as excinfo:
        asyncio.run(
            runtime.build_context(
                session=object(),  # type: ignore[arg-type]
                strategy=strategy,  # type: ignore[arg-type]
                snapshot=object(),  # type: ignore[arg-type]
                now=datetime.now(UTC),
            )
        )
    assert excinfo.value.code == "PLUGIN_UNAVAILABLE"
    assert excinfo.value.plugin_id == "com.example.runtime"
