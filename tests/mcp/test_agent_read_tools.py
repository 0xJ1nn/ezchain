# SPDX-License-Identifier: AGPL-3.0-or-later
"""The agent's read surface for token metadata, auto profiles and allocation.

#601 asks for a scoped read tool over the token metadata route, #355 asks that the auto
profile tags reach the agent as data, and #360 asks for allocation beside the existing
position reads. Every case goes through the real MCP server over a fake API, so the
declaration, the HTTP path and the returned payload are pinned together.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from ezchain_mcp.client import EzchainClient
from ezchain_mcp.server import McpServer

CHAIN = "solana"
TOKEN = "So11111111111111111111111111111111111111112"
PROFILE = {
    "tags": {
        "chain": CHAIN,
        "type": "meme",
        "age": "new",
        "liquidity": "burned",
        "risk": "low",
    },
    "default_exit_profile": "Fast meme",
    "warnings": [],
}
METADATA = {
    "chain": CHAIN,
    "address": TOKEN,
    "symbol": {"value": "MEME", "known": True, "unit": ""},
    "name": {"value": "Meme token", "known": True, "unit": ""},
    "market": {},
    "liquidity": {},
    "holders": {},
    "pair_age_seconds": {"value": "120", "known": True, "unit": "s"},
    "windows": {},
    "safety": {"checks": {}, "buy_tax_pct": {}, "sell_tax_pct": {}},
    "profile": PROFILE,
    "degraded": [],
}
ACCOUNT = {
    "cash_usd": "100.00",
    "equity_usd": "125.50",
    "realized_usd": "2.00",
    "unrealized_usd": "3.50",
    "complete": True,
    "marks_unknown": False,
    "known_market_value_usd": "25.50",
    "unpriced_positions": [],
    "by_chain": [{"chain": "solana", "market_value_usd": "25.50", "share_pct": "20.32"}],
    "by_asset": [{"chain": "solana", "symbol": "MEME", "market_value_usd": "25.50"}],
    "wallets": [],
    "by_wallet": [{"wallet": "w1", "market_value_usd": "25.50"}],
    "positions": [],
    "mode": "paper",
}


def _transport(
    calls: list[httpx.Request], *, metadata: dict[str, Any] | None = None
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        path = request.url.path
        if path == f"/api/tokens/{CHAIN}/{TOKEN}/metadata":
            return httpx.Response(200, json=metadata if metadata is not None else METADATA)
        if path == "/api/v1/paper/account":
            return httpx.Response(200, json=ACCOUNT)
        return httpx.Response(404, json={"detail": {"code": "NOT_FOUND", "message": path}})

    return httpx.MockTransport(handler)


@pytest.fixture
def calls() -> list[httpx.Request]:
    return []


def _server(calls: list[httpx.Request], **kwargs: Any) -> McpServer:
    client = EzchainClient("http://test", transport=_transport(calls, **kwargs))
    return McpServer(client)


def _call(
    server: McpServer, name: str, arguments: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, Any]]:
    response = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert response is not None
    result = response["result"]
    return result, json.loads(result["content"][0]["text"])


def _listed(server: McpServer) -> dict[str, dict[str, Any]]:
    response: Any = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    return {tool["name"]: tool for tool in response["result"]["tools"]}


# -- declarations ----------------------------------------------------------


def test_the_metadata_and_allocation_tools_are_read_only_reads(calls: list[httpx.Request]) -> None:
    tools = _listed(_server(calls))

    for name in ("ezchain_get_token_metadata", "ezchain_get_allocation"):
        tool = tools[name]
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["scope"] == "read"
        assert tool["traceEvent"] == "tool_call"
        assert tool["inputSchema"]["additionalProperties"] is False


def test_the_metadata_tool_says_its_text_is_data(calls: list[httpx.Request]) -> None:
    description = _listed(_server(calls))["ezchain_get_token_metadata"]["description"]

    assert "data" in description.casefold()
    assert "instruction" in description.casefold()


# -- token metadata and profile tags --------------------------------------


def test_the_metadata_tool_reads_the_metadata_route_and_returns_the_profile(
    calls: list[httpx.Request],
) -> None:
    result, body = _call(
        _server(calls), "ezchain_get_token_metadata", {"chain": CHAIN, "address": TOKEN}
    )

    assert result["isError"] is False
    assert body == METADATA
    assert body["profile"]["tags"]["type"] == "meme"
    assert body["profile"]["default_exit_profile"] == "Fast meme"
    assert calls[-1].method == "GET"
    assert calls[-1].url.path == f"/api/tokens/{CHAIN}/{TOKEN}/metadata"


def test_the_metadata_tool_escapes_both_path_segments(calls: list[httpx.Request]) -> None:
    _call(
        _server(calls),
        "ezchain_get_token_metadata",
        {"chain": "e thereum", "address": "0x/a?b"},
    )

    assert calls[-1].url.raw_path.endswith(b"/api/tokens/e%20thereum/0x%2Fa%3Fb/metadata")


def test_an_unknown_metadata_route_is_a_typed_tool_error(calls: list[httpx.Request]) -> None:
    result, body = _call(
        _server(calls), "ezchain_get_token_metadata", {"chain": "unknown", "address": "nope"}
    )

    assert result["isError"] is True
    assert body["code"] == "NOT_FOUND"
    assert body["status"] == 404


# -- allocation ------------------------------------------------------------


def test_the_allocation_tool_reads_the_server_computed_composition(
    calls: list[httpx.Request],
) -> None:
    result, body = _call(_server(calls), "ezchain_get_allocation", {})

    assert result["isError"] is False
    assert body["cash_usd"] == "100.00"
    assert body["equity_usd"] == "125.50"
    assert body["by_chain"][0]["chain"] == "solana"
    assert body["by_asset"][0]["symbol"] == "MEME"
    assert body["by_wallet"][0]["wallet"] == "w1"
    assert calls[-1].method == "GET"
    assert calls[-1].url.path == "/api/v1/paper/account"


def test_an_incomplete_account_keeps_equity_unknown_instead_of_zero(
    calls: list[httpx.Request],
) -> None:
    incomplete = {**ACCOUNT, "equity_usd": None, "complete": False, "marks_unknown": True}

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=incomplete)

    client = EzchainClient("http://test", transport=httpx.MockTransport(handler))
    _result, body = _call(McpServer(client), "ezchain_get_allocation", {})

    assert body["equity_usd"] is None
    assert body["complete"] is False
    assert body["marks_unknown"] is True


def test_reads_need_no_approval_and_never_touch_a_write_route(calls: list[httpx.Request]) -> None:
    server = _server(calls)
    _call(server, "ezchain_get_token_metadata", {"chain": CHAIN, "address": TOKEN})
    _call(server, "ezchain_get_allocation", {})

    assert all(call.method == "GET" for call in calls)
    assert not any("orders" in call.url.path or "approvals" in call.url.path for call in calls)
