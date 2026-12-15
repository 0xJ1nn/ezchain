# SPDX-License-Identifier: AGPL-3.0-or-later
"""One-time pairing codes and revocable per-device credentials.

A code names the gateway, expires in five minutes and redeems once. Redeeming issues a
labelled device credential shown once; the gateway lists devices, a device reads its own
record, and revoking one stops its next request and its next stream connection. No code or
credential value ever reaches a log, a listing or an audit field.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from ezchain_api.auth import BearerAuthMiddleware
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_session
from ezchain_api.models import DevicePairingCodeRow, PairedDeviceRow
from ezchain_api.observability import ObservabilityMiddleware
from ezchain_api.routers import devices, stream

DEPLOYMENT = "deployment-token"
PEPPER = "pepper-for-tests"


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
    app = FastAPI()
    app.state.settings = settings
    app.add_middleware(ObservabilityMiddleware)
    app.add_middleware(BearerAuthMiddleware, settings=settings, session_factory=key_factory)
    app.include_router(devices.router)
    app.include_router(stream.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def _bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def _mint(client: TestClient, scope: str = "read", **body: Any) -> dict[str, Any]:
    response = client.post(
        "/api/v1/devices/pairing-codes",
        json={"scope": scope, **body},
        headers=_bearer(DEPLOYMENT),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _pair(client: TestClient, scope: str = "read", **body: Any) -> dict[str, Any]:
    minted = _mint(client, scope, **body)
    response = client.post("/api/v1/devices/pair", json={"code": minted["code"]})
    assert response.status_code == 201, response.text
    return response.json()


def test_a_minted_code_names_the_gateway_and_expires_in_five_minutes(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)

    minted = _mint(client, "read", origin="https://trade.example", label="phone")

    assert minted["code"].startswith("ezp_")
    assert minted["gateway_origin"] == "https://trade.example"
    assert minted["pairing_uri"].startswith("ezchain://pair?")
    assert minted["code"] in minted["pairing_uri"]
    expires = datetime.fromisoformat(minted["expires_at"])
    remaining = expires - datetime.now(UTC)
    assert timedelta(minutes=4) < remaining <= timedelta(minutes=5)


def test_a_code_redeems_once_and_the_token_is_shown_once(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    minted = _mint(client, "read", label="phone")

    first = client.post("/api/v1/devices/pair", json={"code": minted["code"]})
    second = client.post("/api/v1/devices/pair", json={"code": minted["code"]})

    assert first.status_code == 201
    body = first.json()
    assert body["token"].startswith("ezd_")
    assert body["device"]["scope"] == "read"
    assert body["device"]["label"] == "phone"
    assert "token" not in body["device"]
    assert second.status_code == 409
    assert second.json()["detail"]["code"] == "DEVICE_PAIRING_CODE_REDEEMED"


def test_an_expired_code_is_refused(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    minted = _mint(client)
    session.execute(
        update(DevicePairingCodeRow).values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    session.commit()

    response = client.post("/api/v1/devices/pair", json={"code": minted["code"]})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "DEVICE_PAIRING_CODE_EXPIRED"


def test_an_unknown_code_is_refused(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)

    response = client.post("/api/v1/devices/pair", json={"code": "ezp_not-a-real-code"})

    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "DEVICE_PAIRING_CODE_INVALID"


def test_a_paired_device_reads_its_own_record(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    paired = _pair(client, "read", label="phone")

    response = client.get("/api/v1/devices/me", headers=_bearer(paired["token"]))

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == paired["device"]["id"]
    assert body["label"] == "phone"
    assert body["scope"] == "read"
    assert body["last_seen_at"] is not None
    assert "token" not in body
    assert "token_hash" not in body


def test_the_gateway_lists_and_revokes_a_device(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    paired = _pair(client, "read")

    listed = client.get("/api/v1/devices", headers=_bearer(DEPLOYMENT))
    revoked = client.delete(
        f"/api/v1/devices/{paired['device']['id']}", headers=_bearer(DEPLOYMENT)
    )
    after = client.get("/api/v1/devices/me", headers=_bearer(paired["token"]))

    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [paired["device"]["id"]]
    assert revoked.status_code == 204
    assert after.status_code == 401


def test_revocation_stops_the_next_stream_connection(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    paired = _pair(client, "read")
    before = client.get("/api/v1/stream/session-x", headers=_bearer(paired["token"]))
    client.delete(f"/api/v1/devices/{paired['device']['id']}", headers=_bearer(DEPLOYMENT))
    after = client.get("/api/v1/stream/session-x", headers=_bearer(paired["token"]))

    # Before revocation the credential resolves and the missing channel is the only error.
    assert before.status_code == 404
    assert after.status_code == 401


def test_no_secret_appears_in_a_listing_or_a_log(
    authed_settings: Settings,
    session: Session,
    key_factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = _client(authed_settings, session, key_factory)
    with caplog.at_level(logging.INFO):
        minted = _mint(client, "trade-paper", label="tablet")
        paired = client.post("/api/v1/devices/pair", json={"code": minted["code"]}).json()
        listed = client.get("/api/v1/devices", headers=_bearer(DEPLOYMENT))
        client.delete(f"/api/v1/devices/{paired['device']['id']}", headers=_bearer(DEPLOYMENT))

    text = caplog.text
    assert minted["code"] not in text
    assert paired["token"] not in text
    assert minted["code"] not in listed.text
    assert paired["token"] not in listed.text
    assert "token_hash" not in listed.text


def test_the_device_row_stores_only_a_hash(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    paired = _pair(client, "approve", order_ids=["order-1"])

    row = session.scalar(select(PairedDeviceRow))
    assert row is not None
    assert row.token_hash != paired["token"]
    assert paired["token"] not in row.token_hash
    assert row.allowed_order_ids == ["order-1"]
    code = session.scalar(select(DevicePairingCodeRow))
    assert code is not None
    assert code.redeemed_at is not None
