# SPDX-License-Identifier: AGPL-3.0-or-later
"""Device scopes: read, trade-paper and approve, each narrow on purpose.

A read device cannot write. A paper-trade device cannot approve. An approve device cannot
place an order or reach key management. A device confined to one order or strategy is
refused elsewhere with its own reason code. No paired device ever holds an admin verb.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker
from test_order_actor import CHAIN, DEPLOYMENT, PEPPER, TOKEN, FakeDex

from ezchain_adapters import QuoteRouter
from ezchain_api.actor import ACTOR_DEVICE
from ezchain_api.auth import BearerAuthMiddleware
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_dexscreener, get_quote_router, get_session
from ezchain_api.routers import agent, devices, system
from ezchain_api.routers import approvals as approvals_router
from ezchain_api.routers import paper as paper_router
from ezchain_api.services import api_keys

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
