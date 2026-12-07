# SPDX-License-Identifier: AGPL-3.0-or-later
"""Device scopes: read, trade-paper and approve, each narrow on purpose.

A read device cannot write. A paper-trade device cannot approve. An approve device cannot
place an order or reach key management. A device confined to one order or strategy is
refused elsewhere with its own reason code. No paired device ever holds an admin verb.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker
from test_order_actor import CHAIN, DEPLOYMENT, PEPPER, TOKEN, FakeDex

from ezchain_adapters import QuoteRouter
from ezchain_api.actor import ACTOR_AGENT, ACTOR_DEVICE, OrderActor
from ezchain_api.auth import BearerAuthMiddleware
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_dexscreener, get_quote_router, get_session
from ezchain_api.models import StrategyRow
from ezchain_api.routers import agent, devices, system
from ezchain_api.routers import approvals as approvals_router
from ezchain_api.routers import paper as paper_router
from ezchain_api.services import api_keys, approvals, paper
from ezchain_core import OrderRequest

pytestmark = pytest.mark.anyio


@pytest.fixture
def authed_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "api_token": SecretStr(DEPLOYMENT),
            "api_key_pepper": SecretStr(PEPPER),
        }
    )


@pytest.fixture
def key_factory(engine: Any) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def _client(settings: Settings, session: Session, key_factory: sessionmaker[Session]) -> TestClient:
    source = FakeDex()
    app = FastAPI()
    app.add_middleware(BearerAuthMiddleware, settings=settings, session_factory=key_factory)
    app.include_router(devices.router)
    app.include_router(paper_router.router)
    app.include_router(approvals_router.router)
    app.include_router(agent.router)
    app.include_router(system.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_dexscreener] = lambda: source
    app.dependency_overrides[get_quote_router] = lambda: QuoteRouter(
        providers=[],
        dexscreener=source,  # type: ignore[arg-type]
    )
    return TestClient(app)


def _bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def _agent_token(key_factory: sessionmaker[Session], subject: str = "hermes") -> str:
    with key_factory() as session:
        _, token = api_keys.create_key(
            session,
            subject=subject,
            scopes=["trade"],
            expires_in_days=30,
            pepper=PEPPER,
        )
        return token


def _payload(key: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "chain": CHAIN,
        "token_address": TOKEN,
        "side": "buy",
        "amount_usd": "25",
        "idempotency_key": key,
    }
    body.update(overrides)
    return body


def _pair(client: TestClient, scope: str, **body: Any) -> dict[str, Any]:
    minted = client.post(
        "/api/v1/devices/pairing-codes",
        json={"scope": scope, **body},
        headers=_bearer(DEPLOYMENT),
    )
    assert minted.status_code == 201, minted.text
    paired = client.post("/api/v1/devices/pair", json={"code": minted.json()["code"]})
    assert paired.status_code == 201, paired.text
    return paired.json()


@pytest.mark.parametrize("scope", ["read", "trade-paper", "approve"])
def test_admin_verbs_are_refused_from_every_device(
    scope: str,
    authed_settings: Settings,
    session: Session,
    key_factory: sessionmaker[Session],
) -> None:
    client = _client(authed_settings, session, key_factory)
    paired = _pair(client, scope)

    response = client.post(
        "/api/v1/system/kill-switch",
        json={"active": True},
        headers=_bearer(paired["token"]),
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "DEVICE_SCOPE_DENIED"


def test_a_read_device_cannot_write(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    paired = _pair(client, "read")

    response = client.post(
        "/api/v1/paper/orders", json=_payload("device-read-write"), headers=_bearer(paired["token"])
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "DEVICE_SCOPE_DENIED"


def test_a_paper_trade_device_cannot_approve(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    paired = _pair(client, "trade-paper")

    response = client.post(
        "/api/v1/paper/approvals/any-approval/approve", headers=_bearer(paired["token"])
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "DEVICE_SCOPE_DENIED"


def test_an_approve_device_cannot_place_an_order(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    paired = _pair(client, "approve")

    response = client.post(
        "/api/v1/paper/orders",
        json=_payload("device-approve-order"),
        headers=_bearer(paired["token"]),
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "DEVICE_SCOPE_DENIED"


def test_an_approve_device_cannot_reach_key_management(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    paired = _pair(client, "approve")

    listed = client.get("/api/v1/agent/keys", headers=_bearer(paired["token"]))
    minted = client.post(
        "/api/v1/agent/keys",
        json={"subject": "another", "scopes": ["admin"]},
        headers=_bearer(paired["token"]),
    )

    assert listed.status_code == 403
    assert listed.json()["detail"]["code"] == "DEVICE_SCOPE_DENIED"
    assert minted.status_code == 403
    assert minted.json()["detail"]["code"] == "DEVICE_SCOPE_DENIED"


def _pending_order(client: TestClient, agent: str, key: str, **overrides: Any) -> dict[str, Any]:
    response = client.post(
        "/api/v1/paper/orders", json=_payload(key, **overrides), headers=_bearer(agent)
    )
    assert response.status_code == 201, response.text
    assert response.json()["approval_id"]
    return response.json()


def test_a_device_bound_to_one_order_is_refused_on_another(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    agent = _agent_token(key_factory, subject="deployment")
    first = _pending_order(client, agent, "device-bound-a")
    second = _pending_order(client, agent, "device-bound-b", token_address=TOKEN + "d")
    paired = _pair(client, "approve", order_ids=[first["id"]])

    elsewhere = client.post(
        f"/api/v1/paper/approvals/{second['approval_id']}/approve",
        headers=_bearer(paired["token"]),
    )
    bound = client.post(
        f"/api/v1/paper/approvals/{first['approval_id']}/approve",
        headers=_bearer(paired["token"]),
    )

    assert elsewhere.status_code == 403
    assert elsewhere.json()["detail"]["code"] == "DEVICE_RESOURCE_NOT_BOUND"
    assert bound.status_code == 200, bound.text
    assert bound.json()["status"] == "executed"
    assert bound.json()["decided_by"]["kind"] == ACTOR_DEVICE


def test_a_device_bound_to_one_strategy_is_refused_on_another(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    agent = _agent_token(key_factory, subject="deployment")
    posted = _pending_order(client, agent, "device-bound-strategy")
    paired = _pair(client, "approve", strategy_ids=["strategy-other"])

    response = client.post(
        f"/api/v1/paper/approvals/{posted['approval_id']}/approve",
        headers=_bearer(paired["token"]),
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "DEVICE_RESOURCE_NOT_BOUND"


def test_a_paper_trade_device_places_and_executes_an_order(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    """The positive capability: a trade-paper device can trade, and the order executes."""
    client = _client(authed_settings, session, key_factory)
    paired = _pair(client, "trade-paper")

    response = client.post(
        "/api/v1/paper/orders",
        json=_payload("device-paper-trade"),
        headers=_bearer(paired["token"]),
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "filled", body
    assert body["actor"]["kind"] == ACTOR_DEVICE


def test_a_device_at_a_choice_limit_is_warned_while_an_agent_is_refused(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    """A paired device acts for its person, so it is warned; an agent is held (#768)."""
    # The paper-mark cap is an integrity stop; lift it so the order limit is the only bound.
    settings = authed_settings.model_copy(update={"paper_mark_max_order_usd": Decimal("5000")})
    client = _client(settings, session, key_factory)
    paired = _pair(client, "trade-paper")
    agent = _agent_token(key_factory)

    device = client.post(
        "/api/v1/paper/orders",
        json=_payload("device-limit-device", amount_usd="1100"),
        headers=_bearer(paired["token"]),
    )
    automated = client.post(
        "/api/v1/paper/orders",
        json=_payload("device-limit-agent", amount_usd="1100"),
        headers=_bearer(agent),
    )

    assert device.status_code == 201, device.text
    body = device.json()
    assert body["status"] == "filled", body
    assert body["actor"]["kind"] == ACTOR_DEVICE
    assert "ORDER_LIMIT" in {warning["code"] for warning in body["policy"]["warnings"]}

    assert automated.status_code == 201, automated.text
    held = automated.json()
    assert held["status"] == "rejected", held
    assert "ORDER_LIMIT" in (held["reason"] or "")


def test_a_strategy_bound_device_can_approve_its_strategy(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    """The binding is a boundary, not a veto: inside it the device may approve."""
    client = _client(authed_settings, session, key_factory)
    session.add(
        StrategyRow(
            id="strategy-bound",
            name="strategy-bound",
            chain=CHAIN,
            token_address=TOKEN,
            token_symbol="TEST",
            kind="dca",
            params={"order_usd": 25, "interval_minutes": 60},
            status="active",
            created_by_kind=ACTOR_AGENT,
            created_by_id="hermes",
            created_by_owner="deployment",
        )
    )
    session.commit()
    source = FakeDex()
    order = asyncio.run(
        paper.place_order(
            session,
            OrderRequest(
                chain=CHAIN,
                token_address=TOKEN,
                side="buy",
                amount_usd=Decimal("25"),
                idempotency_key="device-strategy-bound",
                strategy_id="strategy-bound",
            ),
            authed_settings,
            source,  # type: ignore[arg-type]
            QuoteRouter(providers=[], dexscreener=source),  # type: ignore[arg-type]
            actor=OrderActor(ACTOR_AGENT, "hermes", owner="deployment"),
        )
    )
    assert order.status == "pending_approval", order
    approval = approvals.by_order(session, order.id)
    assert approval is not None
    paired = _pair(client, "approve", strategy_ids=["strategy-bound"])

    response = client.post(
        f"/api/v1/paper/approvals/{approval.id}/approve",
        headers=_bearer(paired["token"]),
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "executed"
    assert response.json()["decided_by"]["kind"] == ACTOR_DEVICE
