# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exit-profile drafts: an agent proposes, a person decides, Auto follows the policy.

A draft is not a profile: nothing arms from it and no profile row exists until the
person approves it or the agent's mode and the exit-profile policy both allow the save.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker
from test_order_actor import DEPLOYMENT, PEPPER

from ezchain_api.auth import BearerAuthMiddleware
from ezchain_api.config import Settings
from ezchain_api.deps import get_session
from ezchain_api.routers import agent_permissions as mode_router
from ezchain_api.routers import protection
from ezchain_api.services import api_keys

DRAFTS = "/api/v1/protection/profile-drafts"
PROFILES = "/api/v1/protection/profiles"
POLICY = f"{DRAFTS}/policy"
MODES = "/api/v1/agent/permission-mode"
CHAIN = "solana"
OWNER = "hermes"

DRAFT = {
    "request": "make a profile for young Solana coins",
    "name": "Young Solana coins",
    "chain": CHAIN,
    "kind": "smart",
    "params": {
        "stop_loss_pct": "20",
        "targets": [
            {"gain_pct": "40", "size_pct": "50"},
            {"gain_pct": "120", "size_pct": "30"},
            {"gain_pct": "300", "size_pct": "20"},
        ],
        "trailing_pct": "12",
        "move_stop_to_entry": True,
        "match": {"type": "meme", "ages": ["young"]},
    },
    "rules": ["Matches Solana meme coins younger than a day."],
}


def _client(settings: Settings, key_factory: sessionmaker[Session]) -> TestClient:
    app = FastAPI()
    app.add_middleware(BearerAuthMiddleware, settings=settings, session_factory=key_factory)
    app.include_router(protection.router)
    app.include_router(mode_router.router)
    app.dependency_overrides[get_session] = lambda: key_factory()
    return TestClient(app)


@pytest.fixture
def authed_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={"api_token": SecretStr(DEPLOYMENT), "api_key_pepper": SecretStr(PEPPER)}
    )


@pytest.fixture
def key_factory(engine: Any) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def client(authed_settings: Settings, key_factory: sessionmaker[Session]) -> TestClient:
    return _client(authed_settings, key_factory)


def _agent_token(key_factory: sessionmaker[Session], subject: str = OWNER) -> str:
    with key_factory() as session:
        _, token = api_keys.create_key(
            session, subject=subject, scopes=["read", "trade"], expires_in_days=30, pepper=PEPPER
        )
        return token


def _bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def _person(client: TestClient) -> dict[str, str]:
    return _bearer(DEPLOYMENT)


def _set_mode(client: TestClient, mode: str) -> None:
    response = client.put(MODES, json={"mode": mode, "user_id": OWNER}, headers=_person(client))
    assert response.status_code == 200, response.text


def test_a_draft_is_not_a_profile(client: TestClient) -> None:
    before = len(client.get(PROFILES).json())
    created = client.post(DRAFTS, json=DRAFT, headers=_person(client))
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["status"] == "pending"
    assert body["source"] == "person"
    assert body["profile_id"] is None
    # The card shows the canonical request: every value, as the server will save it.
    assert body["payload"]["name"] == DRAFT["name"]
    assert body["payload"]["params"]["targets"] == DRAFT["params"]["targets"]
    assert body["payload"]["params"]["move_stop_to_entry"] is True
    # Nothing was saved, nothing can arm from it.
    assert len(client.get(PROFILES).json()) == before
    assert [row["id"] for row in client.get(DRAFTS).json()] == [body["id"]]


def test_a_person_approves_once_and_the_profile_appears(client: TestClient) -> None:
    draft = client.post(DRAFTS, json=DRAFT, headers=_person(client)).json()
    approved = client.post(f"{DRAFTS}/{draft['id']}/approve", headers=_person(client))
    assert approved.status_code == 200, approved.text
    body = approved.json()
    assert body["status"] == "approved"
    assert body["profile_id"]
    assert body["decided_by_kind"] == "human"
    assert any(row["id"] == body["profile_id"] for row in client.get(PROFILES).json())
    # One decision, never replayed.
    again = client.post(f"{DRAFTS}/{draft['id']}/approve", headers=_person(client))
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "PROFILE_DRAFT_NOT_PENDING"
    rejected = client.post(f"{DRAFTS}/{draft['id']}/reject", json={}, headers=_person(client))
    assert rejected.status_code == 409


def test_a_person_rejects_without_saving(client: TestClient) -> None:
    before = len(client.get(PROFILES).json())
    draft = client.post(DRAFTS, json=DRAFT, headers=_person(client)).json()
    rejected = client.post(
        f"{DRAFTS}/{draft['id']}/reject", json={"reason": "too tight"}, headers=_person(client)
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    assert rejected.json()["reason"] == "too tight"
    assert rejected.json()["profile_id"] is None
    assert len(client.get(PROFILES).json()) == before


def test_an_agent_cannot_decide_its_own_draft(
    client: TestClient, key_factory: sessionmaker[Session]
) -> None:
    token = _agent_token(key_factory)
    draft = client.post(DRAFTS, json=DRAFT, headers=_bearer(token)).json()
    assert draft["status"] == "pending"
    for action in ("approve", "reject"):
        response = client.post(f"{DRAFTS}/{draft['id']}/{action}", json={}, headers=_bearer(token))
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "PERMISSION_REQUIRES_PERSON"


def test_the_policy_is_a_person_setting(
    client: TestClient, key_factory: sessionmaker[Session]
) -> None:
    token = _agent_token(key_factory)
    denied = client.put(POLICY, json={"policy": "allow"}, headers=_bearer(token))
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "PERMISSION_REQUIRES_PERSON"
    changed = client.put(POLICY, json={"policy": "allow"}, headers=_person(client))
    assert changed.status_code == 200
    assert changed.json()["policy"] == "allow"
    assert client.get(POLICY).json()["policy"] == "allow"


def test_ask_holds_and_auto_follows_the_policy(
    client: TestClient, key_factory: sessionmaker[Session]
) -> None:
    token = _agent_token(key_factory)
    _set_mode(client, "ask")
    asked = client.post(DRAFTS, json=DRAFT, headers=_bearer(token))
    assert asked.status_code == 201, asked.text
    assert asked.json()["status"] == "pending"
    assert asked.json()["source"] == "agent"

    _set_mode(client, "auto")
    # Auto with the policy at ask still waits for the person.
    held = client.post(DRAFTS, json=DRAFT, headers=_bearer(token))
    assert held.json()["status"] == "pending"
    client.put(POLICY, json={"policy": "allow"}, headers=_person(client))
    saved = client.post(DRAFTS, json=DRAFT, headers=_bearer(token))
    assert saved.status_code == 201, saved.text
    assert saved.json()["status"] == "saved"
    assert saved.json()["profile_id"]


def test_read_only_refuses_and_writes_no_draft(
    client: TestClient, key_factory: sessionmaker[Session]
) -> None:
    token = _agent_token(key_factory)
    _set_mode(client, "read_only")
    before = len(client.get(DRAFTS).json())
    refused = client.post(DRAFTS, json=DRAFT, headers=_bearer(token))
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "PERMISSION_READ_ONLY"
    assert len(client.get(DRAFTS).json()) == before


def test_an_invalid_profile_is_refused_before_a_draft_exists(client: TestClient) -> None:
    bad = {**DRAFT, "params": {**DRAFT["params"], "stop_loss_pct": "150"}}
    response = client.post(DRAFTS, json=bad, headers=_person(client))
    assert response.status_code == 422
    assert client.get(DRAFTS).json() == []


def test_a_draft_naming_an_unknown_chain_is_refused_at_record_time(
    client: TestClient,
) -> None:
    # The approve path bypasses the create route's chain check, so the draft
    # itself must refuse an unknown chain — top-level or in the match rules —
    # instead of storing a profile that can never match.
    top = client.post(DRAFTS, json={**DRAFT, "chain": "notachain"}, headers=_person(client))
    assert top.status_code == 422
    assert top.json()["detail"]["code"] == "PROFILE_DRAFT_REQUEST_INVALID"

    matched = client.post(
        DRAFTS,
        json={
            **DRAFT,
            "chain": None,
            "params": {**DRAFT["params"], "match": {"chain": "notachain", "type": "meme"}},
        },
        headers=_person(client),
    )
    assert matched.status_code == 422
    assert matched.json()["detail"]["code"] == "PROFILE_DRAFT_REQUEST_INVALID"
    assert client.get(DRAFTS).json() == []


def test_approving_a_stale_invalid_payload_is_a_422_not_a_500(
    client: TestClient, key_factory: sessionmaker[Session]
) -> None:
    # A payload stored under older rules can fail the approve-time revalidation;
    # that is a refused save with a reason code, never an unhandled 500.
    from ezchain_api.models import ExitProfileDraftRow

    with key_factory() as session:
        session.add(
            ExitProfileDraftRow(
                request="stored under older rules",
                payload={
                    "name": "Stale",
                    "chain": None,
                    "kind": "manual",
                    "params": {"stop_loss_pct": "150"},
                    "rules": [],
                },
                status="pending",
                source="agent",
            )
        )
        session.commit()

    draft = client.get(DRAFTS).json()[0]
    response = client.post(f"{DRAFTS}/{draft['id']}/approve", headers=_person(client))
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "PROFILE_PARAM_RANGE"
