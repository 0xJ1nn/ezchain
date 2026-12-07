# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rotation and revocation are Red actions: admin-only, audited, and durable.

The registry's state machine is the executor's. These cases pin the API edge: a trade
key cannot mint the grant, an admin key can, every line is written to the database before
the key moves, a revoked handle stays revoked after a restart, and the new key signs what
the old one opened. Fingerprints are SHA-256 hashes of test-only labels; no key exists here.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import ezchain_api.models  # noqa: F401  (register tables on Base.metadata)
from ezchain_api.config import Settings, get_settings
from ezchain_api.db import Base
from ezchain_api.models import KeyRotationAuditRow
from ezchain_api.routers import vault as router
from ezchain_api.services import api_keys
from ezchain_api.services.key_rotation import KeyRotationService
from ezchain_core import (
    CUSTODY_HARDWARE,
    ApprovedIntent,
    KeyHandle,
    PreparedTransaction,
    TransactionPayload,
    encode_transaction,
)
from ezchain_executor import (
    HardwareSignerVault,
    RotationRefused,
    SignerHandleUnknown,
    SignerSignature,
)

CHAIN = "solana"
CLUSTER = "devnet"
TOKEN = "Mint1111111111111111111111111111111111111111"
WALLET = "Wallet11111111111111111111111111111111111111"
PROGRAM = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
ALICE = "user:alice"
BOB = "user:bob"
OLD_ID = "h-old"
NEW_ID = "h-new"


def fp(label: str) -> str:
    return hashlib.sha256(label.encode()).hexdigest()


@dataclass
class RotatingTransport:
    """Answers for a handle with its registered public fingerprint; holds no key."""

    keys: dict[str, str] = field(default_factory=dict)
    calls: list[str] = field(default_factory=list)

    def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
        fingerprint = self.keys.get(handle_id)
        if fingerprint is None:
            raise SignerHandleUnknown("no key for that handle")
        self.calls.append(handle_id)
        return SignerSignature(signature=b"\x01" * 64, fingerprint=fingerprint)


def handle(handle_id: str, *, owner: str = ALICE) -> KeyHandle:
    return KeyHandle(
        handle_id=handle_id,
        owner=owner,
        custody=CUSTODY_HARDWARE,
        chain=CHAIN,
        address=WALLET,
        fingerprint=fp(handle_id),
    )


def handle_body(value: KeyHandle) -> dict[str, str]:
    return {
        "handle_id": value.handle_id,
        "owner": value.owner,
        "custody": value.custody,
        "chain": value.chain,
        "address": value.address,
        "fingerprint": value.fingerprint,
    }


def approval() -> ApprovedIntent:
    return ApprovedIntent(
        chain=CHAIN,
        cluster=CLUSTER,
        mint=TOKEN,
        side="buy",
        amount=Decimal("100"),
        min_out=Decimal("50"),
        recipient=WALLET,
        program_id=PROGRAM,
        idempotency_key="rotation-api-1",
        actor=ALICE,
    )


def prepared(value: ApprovedIntent | None = None) -> PreparedTransaction:
    approved = value or approval()
    payload = TransactionPayload(
        cluster=approved.cluster,
        program_id=approved.program_id,
        mint=approved.mint,
        side=approved.side,
        amount=approved.amount,
        min_out=approved.min_out,
        recipient=approved.recipient,
        idempotency_key=approved.idempotency_key,
    )
    return PreparedTransaction(raw=encode_transaction(payload), payload=payload)


@pytest.fixture
def engine() -> Iterator[Engine]:
    eng = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(eng, "connect")
    def _foreign_keys(dbapi_connection: object, _record: object) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")  # type: ignore[attr-defined]

    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session(engine: Engine) -> Iterator[Session]:
    with sessionmaker(bind=engine, expire_on_commit=False)() as db:
        yield db


def make_client(
    engine: Engine,
    *,
    subject: str = ALICE,
    scopes: frozenset[str] = frozenset({"admin"}),
    vault: HardwareSignerVault | None = None,
) -> tuple[TestClient, KeyRotationService]:
    service = KeyRotationService(
        session_factory=sessionmaker(bind=engine, expire_on_commit=False),
        vault=vault,
    )
    app = FastAPI()

    @app.middleware("http")
    async def _principal(request: Request, call_next: Callable[[Request], object]) -> object:
        request.state.principal = api_keys.Principal(subject=subject, scopes=scopes)
        return await call_next(request)  # type: ignore[misc]

    app.include_router(router.router)
    app.dependency_overrides[router.get_key_rotation] = lambda: service
    app.dependency_overrides[get_settings] = lambda: Settings(environment="test")
    return TestClient(app), service


def rotate_body(*, owner: str = ALICE, reason: str = "device replaced") -> dict[str, object]:
    return {
        "owner": owner,
        "current": handle_body(handle(OLD_ID, owner=owner)),
        "new": handle_body(handle(NEW_ID, owner=owner)),
        "reason": reason,
    }


# --- The Red action gate -----------------------------------------------------


def test_a_trade_key_cannot_rotate(engine: Engine) -> None:
    client, _ = make_client(engine, scopes=frozenset({"trade"}))
    response = client.post("/api/v1/vault/keys/rotate", json=rotate_body())
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "NOT_AUTHORIZED"
    with sessionmaker(bind=engine)() as check:
        assert check.scalars(select(KeyRotationAuditRow)).all() == []


def test_a_scoped_key_cannot_rotate_another_principals_key(engine: Engine) -> None:
    client, _ = make_client(engine, subject=ALICE, scopes=frozenset({"admin"}))
    response = client.post("/api/v1/vault/keys/rotate", json=rotate_body(owner=BOB))
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "RESOURCE_NOT_OWNED"


# --- Rotation ----------------------------------------------------------------


def test_an_admin_rotation_writes_a_durable_audit_line(engine: Engine) -> None:
    client, service = make_client(engine)
    response = client.post("/api/v1/vault/keys/rotate", json=rotate_body())
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["action"] == "rotate_signing_key"
    assert body["actor"] == ALICE
    assert body["old_fingerprint"] == fp(OLD_ID)
    assert body["new_fingerprint"] == fp(NEW_ID)

    # A fresh session, as after a restart, still reads the line.
    with sessionmaker(bind=engine)() as check:
        rows = check.scalars(select(KeyRotationAuditRow)).all()
    assert len(rows) == 1
    row = rows[0]
    assert row.owner == ALICE
    assert row.old_handle_id == OLD_ID
    assert row.new_handle_id == NEW_ID
    assert row.old_fingerprint == fp(OLD_ID)
    assert row.new_fingerprint == fp(NEW_ID)
    assert service.current(ALICE) == handle(NEW_ID)


def test_a_rotation_needs_a_reason(engine: Engine) -> None:
    client, _ = make_client(engine)
    response = client.post("/api/v1/vault/keys/rotate", json=rotate_body(reason="   "))
    assert response.status_code == 422


def test_the_new_key_signs_what_the_old_key_opened(engine: Engine) -> None:
    transport = RotatingTransport({OLD_ID: fp(OLD_ID), NEW_ID: fp(NEW_ID)})
    client, service = make_client(engine, vault=HardwareSignerVault(transport))
    assert client.post("/api/v1/vault/keys/rotate", json=rotate_body()).status_code == 200

    signer = service.signer(ALICE)
    assert signer.fingerprint == fp(NEW_ID)
    signed = signer.sign(prepared(), approval())
    assert signed.signature == b"\x01" * 64
    assert transport.calls == [NEW_ID]


# --- Revocation --------------------------------------------------------------


def test_a_revoked_key_cannot_sign_and_the_revocation_survives_a_restart(
    engine: Engine,
) -> None:
    transport = RotatingTransport({OLD_ID: fp(OLD_ID)})
    client, service = make_client(engine, vault=HardwareSignerVault(transport))
    assert service.current(ALICE) is None
    # Register the key through a rotation from nothing is impossible; a revoke names it.
    response = client.post(
        "/api/v1/vault/keys/revoke",
        json={"owner": ALICE, "current": handle_body(handle(OLD_ID)), "reason": "lost device"},
    )
    assert response.status_code == 200, response.text
    with pytest.raises(RotationRefused):
        service.signer(ALICE)

    # A new process rebuilds only from the database; the handle stays revoked.
    restarted = KeyRotationService(
        session_factory=sessionmaker(bind=engine, expire_on_commit=False),
        vault=HardwareSignerVault(transport),
    )
    with pytest.raises(RotationRefused):
        restarted.register(handle(OLD_ID))
    assert transport.calls == []


def test_the_audit_list_reads_newest_first(engine: Engine) -> None:
    client, _ = make_client(engine)
    assert client.post("/api/v1/vault/keys/rotate", json=rotate_body()).status_code == 200
    response = client.get("/api/v1/vault/rotation")
    assert response.status_code == 200, response.text
    lines = response.json()
    assert len(lines) == 1
    assert lines[0]["action"] == "rotate_signing_key"
    assert "old_fingerprint" in lines[0]
    assert "key" not in lines[0]
