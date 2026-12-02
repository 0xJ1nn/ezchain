"""Choice checks warn for a person and refuse for an agent at the API edge.

The read route publishes the same taxonomy the gate uses, and the order service applies
the per-limit setting to the caller the server resolved. A principal injected by the test
stands in for authentication; it is a request fact, never a request field.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import ValidationError
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from ezchain_adapters import QuoteRouter
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_dexscreener, get_quote_router, get_session
from ezchain_api.routers import paper as paper_router
from ezchain_api.routers import risk as risk_router
from ezchain_core import CHOICE_REASON_CODES
from ezchain_core.types import PairInfo, SourceRef, TokenSnapshot

CHAIN = "blast"
TOKEN = "0x0000000000000000000000000000000000000abc"


class PrincipalInjector(BaseHTTPMiddleware):
    """Resolve a principal from a header, as the auth middleware would."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Any:
        subject = request.headers.get("x-principal")
        agent = request.headers.get("x-agent-key")
        if subject:
            request.state.principal = SimpleNamespace(
                subject=subject, key_id=agent, legacy=agent is None
            )
        return await call_next(request)


class FakeDex:
    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        observed = datetime.now(UTC)
        return TokenSnapshot(
            safety={"status": "verified", "reason": "TEST_ONLY"},
            chain=chain,
            address=address,
            symbol="TEST",
            name="Test",
            price_usd=Decimal("2"),
            liquidity_usd=Decimal("500000"),
            volume_24h_usd=Decimal("1000000"),
            price_change_m5=Decimal("0"),
            price_change_h1=Decimal("1"),
            price_change_h6=Decimal("0"),
            price_change_h24=Decimal("0"),
            pairs=(
                PairInfo(
                    "0xpair",
                    "uniswap",
                    "USDC",
                    Decimal("2"),
                    Decimal("500000"),
                    Decimal("1000000"),
                    None,
                ),
            ),
            source=SourceRef("dexscreener", None, observed),
            pair_created_at=datetime(2020, 1, 1, tzinfo=UTC),
        )


def _order_client(session: Any, **setting_overrides: Any) -> TestClient:
    settings = Settings(
        environment="test",
        database_url="sqlite+pysqlite://",
        trade_risk_profile="low",
        max_order_usd=Decimal("1000"),
        paper_mark_max_order_usd=Decimal("1000"),
        **setting_overrides,
    )
    dex = FakeDex()
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    app = FastAPI()
    app.add_middleware(PrincipalInjector)
    app.include_router(paper_router.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_dexscreener] = lambda: dex
    app.dependency_overrides[get_quote_router] = lambda: router
    return TestClient(app)


def _order(client: TestClient, key: str, *, human: bool = True) -> dict[str, Any]:
    headers = {"x-principal": "person-1"}
    if not human:
        headers["x-agent-key"] = "agent-key-1"
    response = client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "100",
            "idempotency_key": f"warn-{key}",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_the_check_route_lists_every_choice_limit(client_for: Any) -> None:
    """The settings page reads the taxonomy, not a second list of limits."""
    client: TestClient = client_for(risk_router.router)
    response = client.get("/api/v1/risk/checks")

    assert response.status_code == 200, response.text
    checks = response.json()["checks"]
    assert {row["code"] for row in checks} == set(CHOICE_REASON_CODES)
    assert all(row["user_mode"] == "warn" for row in checks)
    assert all(row["agent_mode"] == "stop" for row in checks)
    assert all(row["message"] and row["message"] != row["code"] for row in checks)


def test_a_stop_override_is_shown_for_the_person(client_for: Any) -> None:
    settings = Settings(environment="test", choice_limit_modes={"SIZE_ABOVE_MAX": "stop"})
    client: TestClient = client_for(risk_router.router, {get_settings: lambda: settings})
    rows = {row["code"]: row for row in client.get("/api/v1/risk/checks").json()["checks"]}

    assert rows["SIZE_ABOVE_MAX"]["user_mode"] == "stop"
    assert rows["SIZE_ABOVE_MAX"]["agent_mode"] == "stop"
    assert rows["PAIR_TOO_YOUNG"]["user_mode"] == "warn"


def test_an_unknown_check_cannot_be_configured() -> None:
    with pytest.raises(ValidationError, match="unknown checks"):
        Settings(environment="test", choice_limit_modes={"NOT_A_CHECK": "warn"})


def test_a_person_passes_an_over_size_warning(session: Any) -> None:
    body = _order(_order_client(session), "person")

    assert body["status"] == "filled", body
    assert body["reason"] is None
    codes = [row["code"] for row in body["policy"]["warnings"]]
    assert "SIZE_ABOVE_MAX" in codes
    assert len(codes) == len(set(codes)), codes


def test_an_agent_refuses_the_same_size(session: Any) -> None:
    body = _order(_order_client(session), "agent", human=False)

    assert body["status"] == "rejected", body
    assert "SIZE_ABOVE_MAX" in (body["reason"] or "")
    assert body["policy"]["warnings"] == []


def test_a_hard_person_limit_still_refuses(session: Any) -> None:
    body = _order(
        _order_client(session, choice_limit_modes={"SIZE_ABOVE_MAX": "stop"}), "hard-stop"
    )

    assert body["status"] == "rejected", body
    assert "SIZE_ABOVE_MAX" in (body["reason"] or "")
