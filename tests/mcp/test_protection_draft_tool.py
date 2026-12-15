# SPDX-License-Identifier: AGPL-3.0-or-later
"""The draft tool proposes a profile and shows every value; it never decides.

Ask leaves the draft pending for the person, Auto may have saved it, and Read only
refuses. The tool arms nothing: an exit still follows the reduce-only arm path.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from ezchain_mcp.client import EzchainClient
from ezchain_mcp.credentials import Credential
from ezchain_mcp.server import McpServer
from ezchain_mcp.tools_protection import TOOLS

DRAFT_URL = "/api/v1/protection/profile-drafts"

ARGS = {
    "request": "make a profile for young Solana coins",
    "name": "Young Solana coins",
    "chain": "solana",
    "stop_loss_pct": "20",
    "take_profit_pct": "20",
    "targets": [
        {"gain_pct": "40", "size_pct": "50"},
        {"gain_pct": "120", "size_pct": "30"},
        {"gain_pct": "300", "size_pct": "20"},
    ],
    "trailing_pct": "12",
    "move_stop_to_entry": True,
    "match": {"type": "meme", "ages": ["young"], "liquidity": "locked", "risk": "high"},
}


def _draft_row(body: dict[str, Any], status: str) -> dict[str, Any]:
    return {
        "id": "d1",
        "request": body["request"],
        "payload": {
            "name": body["name"],
            "chain": body["chain"],
            "kind": body["kind"],
            "params": body["params"],
            "rules": body["rules"],
        },
        "status": status,
        "source": "agent",
        "profile_id": "p1" if status == "saved" else None,
        "decided_by_kind": "agent" if status == "saved" else None,
        "decided_by_id": "key-1" if status == "saved" else None,
        "decided_at": "2026-12-08T00:00:00+00:00" if status == "saved" else None,
        "reason": None,
        "created_at": "2026-12-08T00:00:00+00:00",
        "updated_at": "2026-12-08T00:00:00+00:00",
        "mode": "paper",
    }


@pytest.fixture
def calls() -> list[httpx.Request]:
    return []


def _transport(calls: list[httpx.Request], *, status: str) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == DRAFT_URL and request.method == "POST":
            return httpx.Response(201, json=_draft_row(json.loads(request.content), status))
        return httpx.Response(
            404, json={"detail": {"code": "NOT_FOUND", "message": request.url.path}}
        )

    return httpx.MockTransport(handler)


def _call(server: McpServer, name: str, arguments: dict[str, Any]) -> Any:
    response = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert response is not None
    assert response["result"]["isError"] is False, response
    return json.loads(response["result"]["content"][0]["text"])


def test_a_draft_carries_every_value_and_the_card(calls: list[httpx.Request]) -> None:
    client = EzchainClient("http://test", "token", transport=_transport(calls, status="pending"))
    server = McpServer(client, allow_writes=True, credential=Credential("scoped"))

    body = _call(server, "ezchain_draft_exit_profile", ARGS)

    sent = json.loads(calls[0].content)
    assert sent["request"] == ARGS["request"]
    assert sent["params"]["targets"] == ARGS["targets"]
    assert sent["params"]["match"] == ARGS["match"]
    assert sent["params"]["move_stop_to_entry"] is True
    # The rules the server validates are generated from the same values.
    assert any("young" in rule for rule in sent["rules"])
    assert any("50% at +40%" in rule for rule in sent["rules"])

    assert body["draft"]["status"] == "pending"
    card = body["approval_card"]
    assert card["status"] == "pending"
    assert card["draft_id"] == "d1"
    assert any("+40% sells 50%" in fact for fact in card["facts"])
    assert any("Move stop to entry: yes" in fact for fact in card["facts"])
    assert any("Trailing: 12%" in fact for fact in card["facts"])
    # Every stored value is on the card a person approves: kind, the single
    # take-profit threshold, and the liquidity/risk match rules.
    assert any(fact == "Kind: smart" for fact in card["facts"])
    assert any(fact == "Take profit: 20%" for fact in card["facts"])
    assert any("locked" in fact and "high" in fact for fact in card["facts"])
    assert all("Saved profile" not in fact for fact in card["facts"])


def test_a_saved_draft_names_the_profile(calls: list[httpx.Request]) -> None:
    client = EzchainClient("http://test", "token", transport=_transport(calls, status="saved"))
    server = McpServer(client, allow_writes=True, credential=Credential("scoped"))

    body = _call(server, "ezchain_draft_exit_profile", ARGS)

    assert body["draft"]["status"] == "saved"
    assert any("Saved profile: p1" in fact for fact in body["approval_card"]["facts"])


def test_the_card_shows_the_saved_rules_and_the_caller_cannot_write_them(
    calls: list[httpx.Request],
) -> None:
    tool = next(tool for tool in TOOLS if tool.name == "ezchain_draft_exit_profile")
    assert "rules" not in tool.input_schema["properties"]
    body = tool.handler(
        EzchainClient("http://test", "token", transport=_transport(calls, status="pending")),
        {**ARGS, "rules": ["Stop 2% below entry."]},
    )
    sent = json.loads(calls[0].content)["rules"]
    assert "Stop 20% below entry." in sent
    assert "Stop 2% below entry." not in sent
    facts = body["approval_card"]["facts"]
    assert [fact for fact in facts if fact.startswith("Rule: ")] == [f"Rule: {r}" for r in sent]


def test_an_unset_value_reads_off_not_a_percentage(calls: list[httpx.Request]) -> None:
    tool = next(tool for tool in TOOLS if tool.name == "ezchain_draft_exit_profile")
    args = {key: value for key, value in ARGS.items() if key != "take_profit_pct"}
    body = tool.handler(
        EzchainClient("http://test", "token", transport=_transport(calls, status="pending")),
        args,
    )
    assert "Take profit: off" in body["approval_card"]["facts"]


def test_a_manual_draft_sends_no_rules(calls: list[httpx.Request]) -> None:
    client = EzchainClient("http://test", "token", transport=_transport(calls, status="pending"))
    server = McpServer(client, allow_writes=True, credential=Credential("scoped"))

    body = _call(
        server,
        "ezchain_draft_exit_profile",
        {
            "request": "a manual profile with an 8% stop",
            "name": "Mine",
            "kind": "manual",
            "stop_loss_pct": "8",
        },
    )

    sent = json.loads(calls[0].content)
    assert sent["kind"] == "manual"
    # A manual profile carries no rules; the API refuses any, so none are sent.
    assert sent["rules"] == []
    assert any(fact == "Kind: manual" for fact in body["approval_card"]["facts"])


def test_the_tool_is_a_write_tool_and_decides_nothing(calls: list[httpx.Request]) -> None:
    client = EzchainClient("http://test", "token", transport=_transport(calls, status="pending"))
    server = McpServer(client, allow_writes=True, credential=Credential("scoped"))
    response: Any = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tools = {tool["name"]: tool for tool in response["result"]["tools"]}

    assert "ezchain_draft_exit_profile" in tools
    assert not any("approve" in name or "reject" in name for name in tools)
