# SPDX-License-Identifier: AGPL-3.0-or-later
"""The custody read: which public key signs what, and under which policy.

Every handle here is public metadata: the fingerprint is a SHA-256 of a test label and
the addresses are obvious placeholders. The route is pinned to return no field a key,
seed or passphrase could travel in, and to answer only for the authenticated owner.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import SecretStr

from ezchain_api.auth import BearerAuthMiddleware
from ezchain_api.config import Settings
from ezchain_api.routers import vault as router
from ezchain_api.services import api_keys
from ezchain_core import KeyHandle
from ezchain_executor import IdentityPolicy, IdentityStore

OWNER = "user:alice"
OTHER = "user:bob"
TOKEN = "Mint1111111111111111111111111111111111111111"


def fp(label: str) -> str:
    return hashlib.sha256(label.encode()).hexdigest()


def handle(handle_id: str, *, owner: str = OWNER, chain: str = "solana") -> KeyHandle:
    return KeyHandle(
        handle_id=handle_id,
        owner=owner,
        custody="local_vault",
        chain=chain,
        address="Wallet11111111111111111111111111111111111111",
        fingerprint=fp(handle_id),
    )


def policy(
    *, chain: str = "solana", per_trade: str = "100", per_day: str = "500"
) -> IdentityPolicy:
    return IdentityPolicy(
        label="Main hot",
        chain=chain,
        max_per_trade_usd=Decimal(per_trade),
        max_per_day_usd=Decimal(per_day),
        token_allowlist=(TOKEN,),
    )


@pytest.fixture()
def store(tmp_path: Path) -> IdentityStore:
    value = IdentityStore(tmp_path / "identities.json")
    value.register(handle("h-hot-1"), policy())
    value.register(
        handle("h-cold-1", chain="ethereum"),
        policy(chain="ethereum", per_trade="40", per_day="200"),
    )
    return value


def client(store: IdentityStore | None, *, principal: str | None = OWNER) -> TestClient:
    app = FastAPI()
    if store is not None:
        app.state.identity_store = store

    @app.middleware("http")
    async def _principal(request: Request, call_next: Any) -> Any:
        if principal is not None:
            request.state.principal = api_keys.Principal(
                subject=principal, scopes=frozenset({"trade"})
            )
        return await call_next(request)

    app.include_router(router.router)
    return TestClient(app)


def real_client(store: IdentityStore, *, token: str | None = "correct-token") -> TestClient:
    """The app behind the real middleware, so the read config decides resolution."""
    settings = Settings(
        environment="test",
        api_token=None if token is None else SecretStr(token),
    )
    app = FastAPI()
    app.state.identity_store = store
    app.add_middleware(BearerAuthMiddleware, settings=settings)
    app.include_router(router.router)
    return TestClient(app)


def test_the_owner_sees_each_identity_with_its_policy(store: IdentityStore) -> None:
    response = client(store).get("/api/v1/vault/identities")
    assert response.status_code == 200, response.text
    rows = response.json()
    assert [row["handle_id"] for row in rows] == ["h-hot-1", "h-cold-1"]
    hot = rows[0]
    assert hot["chain"] == "solana"
    assert hot["fingerprint"] == fp("h-hot-1")
    assert hot["policy"] == {
        "label": "Main hot",
        "chain": "solana",
        "max_per_trade_usd": "100",
        "max_per_day_usd": "500",
        "token_allowlist": [TOKEN],
        "enabled": True,
    }


def test_the_response_has_no_field_a_key_could_travel_in(store: IdentityStore) -> None:
    response = client(store).get("/api/v1/vault/identities")
    row = response.json()[0]
    assert set(row) == {
        "handle_id",
        "owner",
        "custody",
        "chain",
        "address",
        "fingerprint",
        "policy",
    }
    assert set(row["policy"]) == {
        "label",
        "chain",
        "max_per_trade_usd",
        "max_per_day_usd",
        "token_allowlist",
        "enabled",
    }


def test_another_owner_sees_nothing(store: IdentityStore) -> None:
    response = client(store, principal=OTHER).get("/api/v1/vault/identities")
    assert response.status_code == 200
    assert response.json() == []


def test_an_unauthenticated_caller_is_refused(store: IdentityStore) -> None:
    response = client(store, principal=None).get("/api/v1/vault/identities")
    assert response.status_code == 401


def test_the_real_middleware_resolves_the_owner_on_the_default_open_read(
    store: IdentityStore,
) -> None:
    """With reads open by default, a supplied token must still scope the answer."""
    response = real_client(store).get(
        "/api/v1/vault/identities", headers={"authorization": "Bearer correct-token"}
    )
    assert response.status_code == 200, response.text
    # The deployment token is the operator view, like the rotation history.
    assert [row["handle_id"] for row in response.json()] == ["h-hot-1", "h-cold-1"]


def test_the_real_middleware_refuses_the_read_without_a_token(store: IdentityStore) -> None:
    response = real_client(store).get("/api/v1/vault/identities")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "UNAUTHORIZED"


def test_a_build_without_an_identity_store_says_so() -> None:
    response = client(None).get("/api/v1/vault/identities")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "VAULT_UNAVAILABLE"


def test_a_corrupt_identity_file_is_unavailable_not_a_crash(tmp_path: Path) -> None:
    path = tmp_path / "identities.json"
    path.write_text("{not json", encoding="utf-8")
    response = client(IdentityStore(path)).get("/api/v1/vault/identities")
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "VAULT_UNAVAILABLE"
