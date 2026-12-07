# SPDX-License-Identifier: AGPL-3.0-or-later
"""The dev-ops surface: launch the interface, no money tools, no shared surface."""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from ezchain_mcp.client import EzchainClient
from ezchain_mcp.credentials import Credential
from ezchain_mcp.registry import all_tools
from ezchain_mcp.server import McpServer, SurfaceConfigurationError
from ezchain_mcp.tools_devops import LocalInterfaceLauncher


class FakeLauncher:
    def __init__(self) -> None:
        self.calls = 0

    def launch(self) -> dict[str, Any]:
        self.calls += 1
        return {"pid": 4321, "url": "http://127.0.0.1:3000"}


def _client() -> EzchainClient:
    transport = httpx.MockTransport(lambda request: httpx.Response(404))
    return EzchainClient("http://test", "token", transport=transport)


def _names(server: McpServer) -> set[str]:
    response = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert response is not None
    return {tool["name"] for tool in response["result"]["tools"]}


def test_the_devops_surface_lists_only_the_launch_tool() -> None:
    names = _names(McpServer(_client(), surface="devops", launcher=FakeLauncher()))

    assert names == {"ezchain_devops_launch_interface"}


def test_the_devops_surface_has_no_order_ledger_or_strategy_tool() -> None:
    names = _names(McpServer(_client(), surface="devops", launcher=FakeLauncher()))

    assert names.isdisjoint(
        {
            "ezchain_place_paper_order",
            "ezchain_get_ledger",
            "ezchain_get_account",
            "ezchain_list_strategies",
        }
    )


def test_the_trading_surface_never_lists_devops_tools() -> None:
    names = _names(McpServer(_client(), allow_writes=True, credential=Credential("scoped")))

    assert "ezchain_devops_launch_interface" not in names
    assert "ezchain_get_account" in names


def test_a_devops_agent_launches_the_interface() -> None:
    launcher = FakeLauncher()
    server = McpServer(_client(), surface="devops", launcher=launcher)

    response = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "ezchain_devops_launch_interface", "arguments": {}},
        }
    )

    assert launcher.calls == 1
    assert response is not None
    assert response["result"]["structuredContent"]["pid"] == 4321


def test_a_devops_agent_cannot_call_a_trading_tool() -> None:
    server = McpServer(_client(), surface="devops", launcher=FakeLauncher())

    for name in ("ezchain_place_paper_order", "ezchain_get_ledger"):
        response = server.handle(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": name, "arguments": {}},
            }
        )
        assert response is not None
        assert response["error"]["code"] == -32602


class FakeProcess:
    pid = 999

    def poll(self) -> None:
        return None


def test_the_launcher_starts_the_interface_once() -> None:
    started: list[tuple[list[str], dict[str, Any]]] = []

    def popen(command: list[str], **kwargs: Any) -> FakeProcess:
        started.append((command, kwargs))
        return FakeProcess()

    launcher = LocalInterfaceLauncher(command=("run", "interface"), popen=popen)

    first = launcher.launch()
    second = launcher.launch()

    assert len(started) == 1
    assert first == second
    assert started[0][0] == ["run", "interface"]
    assert started[0][1] == {"start_new_session": True}


def test_the_registry_separates_the_surfaces() -> None:
    devops = all_tools(allow_writes=False, surface="devops", launcher=FakeLauncher())
    trading = all_tools(allow_writes=False)

    assert {tool.name for tool in devops} == {"ezchain_devops_launch_interface"}
    assert "ezchain_devops_launch_interface" not in {tool.name for tool in trading}


def test_an_unknown_surface_is_refused() -> None:
    with pytest.raises(ValueError):
        all_tools(allow_writes=False, surface="ops")


def test_a_devops_server_without_a_launcher_refuses_to_start() -> None:
    # An empty tool list would look like a working dev-ops agent with nothing to do; the
    # misconfiguration is a startup error instead.
    with pytest.raises(SurfaceConfigurationError, match="launcher"):
        McpServer(_client(), surface="devops")


def test_the_devops_surface_advertises_no_resources() -> None:
    server = McpServer(_client(), surface="devops", launcher=FakeLauncher())

    response = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})

    assert response is not None
    capabilities = response["result"]["capabilities"]
    assert "resources" not in capabilities
    assert "tools" in capabilities


def test_the_devops_surface_cannot_read_the_ledger_or_any_resource() -> None:
    reached: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        reached.append(request.url.path)
        return httpx.Response(200, json={"entries": []})

    client = EzchainClient("http://test", "token", transport=httpx.MockTransport(handler))
    server = McpServer(client, surface="devops", launcher=FakeLauncher())

    for method, params in (
        ("resources/list", {}),
        ("resources/templates/list", {}),
        ("resources/read", {"uri": "ezchain://ledger"}),
        ("resources/read", {"uri": "ezchain://account"}),
        ("resources/read", {"uri": "ezchain://positions"}),
    ):
        response = server.handle({"jsonrpc": "2.0", "id": 2, "method": method, "params": params})
        assert response is not None
        assert response["error"]["code"] == -32601, (method, response)

    # Nothing was ever asked of the API: the ledger was not read, it was not reachable.
    assert reached == []
