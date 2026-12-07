# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live order routes cannot bypass the gate or the one write path."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import ezchain_api.models  # noqa: F401  (register tables on Base.metadata)
from ezchain_api.actor import ACTOR_HUMAN, OrderActor
from ezchain_api.db import Base
from ezchain_api.deps import get_session
from ezchain_api.mode import ExecutionModeState, LiveGateRefused
from ezchain_api.routers import live_orders as router
from ezchain_api.services import agent_pin, api_keys
from ezchain_api.services import live_orders as service
from ezchain_core import (
    ApprovedIntent,
    Quote,
    RiskDecision,
    SourceRef,
    TransactionPayload,
    encode_transaction,
    utcnow,
)
from ezchain_core.execution import Fill, Order
from ezchain_core.reason_codes import GATE_NOT_MET
from ezchain_executor import (
    MemoryAttemptLog,
    MemoryJournal,
    OnChainTransaction,
    UserSignedOrderFlow,
    WalletTransaction,
)
from ezchain_executor.kill_switch import KillSwitch

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"
WALLET = "Wallet11111111111111111111111111111111111111"
PROGRAM = "JUP6LkbZbjS1jKKwapdHNy74zcZ3tLUZoi5QNyVTaV4"
KEY = "live-order-api-0001"
# An obviously invalid test vector, never a key.
TEST_ONLY_WALLET_VECTOR = b"TEST_ONLY_KEY_live-order-api-vector-0001"


@dataclass(frozen=True)
class FakeAdapter:
    async def prepare(self, intent: ApprovedIntent) -> bytes:
        payload = TransactionPayload(
            cluster=intent.cluster,
            program_id=intent.program_id,
            mint=intent.mint,
            side=intent.side,
            amount=intent.amount,
            min_out=intent.min_out,
            recipient=intent.recipient,
            idempotency_key=intent.idempotency_key,
        )
        return encode_transaction(payload)


@dataclass(frozen=True)
class FakeSimulation:
    calls: int = 0
    fail: bool = False

    async def simulate(self, chain: str, raw: bytes) -> None:
        object.__setattr__(self, "calls", self.calls + 1)
        if self.fail:
            raise RuntimeError("the transaction would revert")


class FakeBroadcast:
    def __init__(self) -> None:
        self.calls: list[bytes] = []

    async def broadcast(self, chain: str, raw: bytes, signature: bytes) -> str:
        self.calls.append(raw)
        return "test-signature-0001"


class FakeVenueSubmit:
    def __init__(self) -> None:
        self.calls = 0

    async def __call__(self, order: Order, signed: Any) -> Fill:
        self.calls += 1
        return Fill(
            order_id=order.id,
            side=order.side,
            quantity=order.quantity,
            price_usd=Decimal("2"),
            notional_usd=Decimal("100"),
            fee_usd=Decimal("0"),
            transaction_digest=signed.payload_digest,
        )


class FakeMode:
    def __init__(self, state: ExecutionModeState | None = None, *, refuse: bool = False) -> None:
        self.state = state
        self.refuse = refuse

    def mode(self) -> ExecutionModeState:
        if self.refuse:
            raise LiveGateRefused("the live gate record is missing")
        assert self.state is not None
        return self.state


class FakeFactory:
    def __init__(self, *, mismatch: bool = False) -> None:
        self.mismatch = mismatch

    def build(self, value: service.LiveOrderInput) -> service.PricedOrder:
        quote = Quote(
            chain=value.chain,
            token_in="USD",
            token_out=value.token_address,
            side=value.side,
            amount_in=value.amount_usd,
            amount_out=value.amount_usd / 2,
            price=Decimal("2"),
            price_impact_pct=Decimal("0"),
            fee_usd=Decimal("0"),
            kind="test_mark",
            route="test",
            source=SourceRef("test", None, utcnow()),
        )
        order = Order(
            id=value.idempotency_key,
            idempotency_key=value.idempotency_key,
            chain=value.chain,
            token_address=value.token_address,
            side=value.side,
            amount_usd=value.amount_usd,
            quantity=value.amount_usd / 2,
            quote=quote,
            risk_decision=RiskDecision(allowed=True, reasons=()),
            actor=value.actor,
        )
        approved = ApprovedIntent(
            chain=value.chain,
            cluster="testnet",
            mint=value.token_address,
            side=value.side,
            amount=value.amount_usd,
            min_out=value.amount_usd / 2,
            recipient=WALLET,
            program_id=PROGRAM,
            idempotency_key=("another-key" if self.mismatch else value.idempotency_key),
            actor=value.actor,
        )
        return service.PricedOrder(order=order, approved=approved)


@dataclass(frozen=True)
class Harness:
    client: TestClient
    sink: MemoryJournal
    broadcast: FakeBroadcast
    venue: FakeVenueSubmit
    pin_session: Session


def harness(
    *,
    mode: FakeMode | None = None,
    factory: FakeFactory | None = None,
    principal: str = "user-1",
    flow: UserSignedOrderFlow | None = None,
    sink: MemoryJournal | None = None,
    broadcast: FakeBroadcast | None = None,
    venue: FakeVenueSubmit | None = None,
    refusals: MemoryAttemptLog | None = None,
) -> Harness:
    broadcast = broadcast if broadcast is not None else FakeBroadcast()
    venue = venue if venue is not None else FakeVenueSubmit()
    if sink is None:
        sink = MemoryJournal()
    flow = flow or UserSignedOrderFlow(
        adapter=FakeAdapter(),
        simulation=FakeSimulation(),
        broadcast=broadcast,
        venue_submit=venue,
        sink=sink,
        kill_switch=KillSwitch(read=lambda: False),
    )
    composed = service.LiveOrderService(
        flow=flow,
        orders=factory or FakeFactory(),
        modes=mode
        or FakeMode(ExecutionModeState(mode="live", live_available=True, live_blocked_reason=None)),
        refusals=refusals,
    )
    app = FastAPI()

    @app.middleware("http")
    async def _principal(request: Request, call_next: Any) -> Any:
        # The real edge resolves a bearer principal; this test stamps one so the route's
        # ownership check is exercised without a token service.
        subject = request.headers.get("x-test-principal") or principal
        request.state.principal = api_keys.Principal(subject=subject, scopes=frozenset({"trade"}))
        return await call_next(request)

    # The PIN check reads the same store a deployment does; this harness gives it an
    # empty in-memory one rather than reaching the process's real database.
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    pin_session = sessionmaker(bind=engine, expire_on_commit=False)()
    app.include_router(router.router)
    app.dependency_overrides[router.get_live_orders] = lambda: composed
    app.dependency_overrides[get_session] = lambda: pin_session
    return Harness(
        client=TestClient(app),
        sink=sink,
        broadcast=broadcast,
        venue=venue,
        pin_session=pin_session,
    )


def body(client: TestClient, *, idempotency_key: str = KEY) -> dict[str, object]:
    response = client.post(
        "/api/v1/live/orders/prepare",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "100",
            "idempotency_key": idempotency_key,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def signed_body(prepared: dict[str, object]) -> dict[str, object]:
    raw = base64.b64decode(str(prepared["raw"]))
    signature = hmac.new(TEST_ONLY_WALLET_VECTOR, raw, hashlib.sha256).digest()
    return {
        "raw": str(prepared["raw"]),
        "signature": base64.b64encode(signature).decode("ascii"),
        "payload_digest": hashlib.sha256(raw).hexdigest(),
        "approval_digest": str(prepared["approval_digest"]),
    }


def test_prepare_returns_unsigned_bytes_and_both_digests(client_for: Any) -> None:
    h = harness()
    prepared = body(h.client)
    assert prepared["mode"] == "live"
    assert prepared["order_id"] == KEY
    assert base64.b64decode(str(prepared["raw"]))
    assert len(str(prepared["payload_digest"])) == 64
    assert len(str(prepared["approval_digest"])) == 64


def test_a_pin_gates_live_prepare_and_submit() -> None:
    h = harness()
    agent_pin.set_pin(
        h.pin_session,
        user="user-1",
        pin="1234",
        actor=OrderActor(ACTOR_HUMAN, "user-1", owner="user-1"),
    )
    payload = {
        "chain": CHAIN,
        "token_address": TOKEN,
        "side": "buy",
        "amount_usd": "100",
        "idempotency_key": KEY,
    }

    missing = h.client.post("/api/v1/live/orders/prepare", json=payload)
    assert missing.status_code == 403
    assert missing.json()["detail"]["code"] == "PERMISSION_PIN_REQUIRED"

    wrong = h.client.post(
        "/api/v1/live/orders/prepare", json=payload, headers={"x-ezchain-pin": "0000"}
    )
    assert wrong.status_code == 403
    assert wrong.json()["detail"]["code"] == "PERMISSION_PIN_INVALID"

    prepared = h.client.post(
        "/api/v1/live/orders/prepare", json=payload, headers={"x-ezchain-pin": "1234"}
    )
    assert prepared.status_code == 200, prepared.text

    unsigned_submit = h.client.post(
        f"/api/v1/live/orders/{KEY}/submit", json=signed_body(prepared.json())
    )
    assert unsigned_submit.status_code == 403
    assert unsigned_submit.json()["detail"]["code"] == "PERMISSION_PIN_REQUIRED"

    submitted = h.client.post(
        f"/api/v1/live/orders/{KEY}/submit",
        json=signed_body(prepared.json()),
        headers={"x-ezchain-pin": "1234"},
    )
    assert submitted.status_code == 200, submitted.text


def test_submit_journals_through_the_one_write_path(client_for: Any) -> None:
    h = harness()
    prepared = body(h.client)
    response = h.client.post(f"/api/v1/live/orders/{KEY}/submit", json=signed_body(prepared))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["mode"] == "live"
    assert result["status"] == "submitted"
    assert result["transaction_hash"] == "test-signature-0001"
    assert len(h.sink) == 1
    assert len(h.broadcast.calls) == 1
    assert h.venue.calls == 1


def test_status_is_mode_tagged_and_unknown_ids_are_unknown(client_for: Any) -> None:
    h = harness()
    body(h.client)
    result = h.client.get(f"/api/v1/live/orders/{KEY}")
    assert result.status_code == 200
    assert result.json()["mode"] == "live"
    assert result.json()["status"] == "prepared"
    unknown = h.client.get("/api/v1/live/orders/does-not-exist")
    assert unknown.status_code == 409
    assert unknown.json()["detail"]["code"] == "NOT_FOUND"


def test_forged_signature_refuses_before_broadcast_and_journal(client_for: Any) -> None:
    h = harness()
    prepared = body(h.client)
    payload = signed_body(prepared)
    payload["raw"] = base64.b64encode(b"TEST_ONLY_forged-bytes-0001").decode("ascii")
    response = h.client.post(f"/api/v1/live/orders/{KEY}/submit", json=payload)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "TRANSACTION_DIGEST_MISMATCH"
    assert h.broadcast.calls == []
    assert h.venue.calls == 0
    assert len(h.sink) == 0


@pytest.mark.parametrize("mode", ["paper", "gated"])
def test_a_non_live_mode_refuses_every_route(client_for: Any, mode: str) -> None:
    if mode == "paper":
        provider = FakeMode(
            ExecutionModeState(mode="paper", live_available=False, live_blocked_reason=None)
        )
    else:
        provider = FakeMode(refuse=True)
    h = harness(mode=provider)
    prepared = h.client.post(
        "/api/v1/live/orders/prepare",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "100",
            "idempotency_key": KEY,
        },
    )
    assert prepared.status_code == 409
    assert prepared.json()["detail"]["code"] == GATE_NOT_MET
    status = h.client.get(f"/api/v1/live/orders/{KEY}")
    assert status.status_code == 409


def test_the_client_cannot_supply_an_actor_or_a_key(client_for: Any) -> None:
    h = harness()
    response = h.client.post(
        "/api/v1/live/orders/prepare",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "100",
            "idempotency_key": KEY,
            "actor": "someone-else",
            "private_key": "TEST_ONLY_KEY_not-a-real-key",
        },
    )
    assert response.status_code == 422


def test_a_priced_order_with_another_idempotency_key_refuses(client_for: Any) -> None:
    h = harness(factory=FakeFactory(mismatch=True))
    response = h.client.post(
        "/api/v1/live/orders/prepare",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "100",
            "idempotency_key": KEY,
        },
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"


@dataclass(frozen=True)
class FakeWalletAdapter(FakeAdapter):
    """A chain whose wallet sends the transaction itself (EIP-1193)."""

    def wallet_transaction(self, intent: ApprovedIntent, raw: bytes) -> WalletTransaction:
        return WalletTransaction(
            to="0x00000000000000000000000000000000000000aa",
            value="0",
            data="0xdeadbeef",
            chain_id=8453,
            gas="21000",
        )


class FakeChainRead:
    def __init__(self, *, to: str | None = None, confirmed: bool = True) -> None:
        self.to = to or "0x00000000000000000000000000000000000000aa"
        self.confirmed = confirmed
        self.calls: list[tuple[str, str]] = []

    async def read(self, chain: str, transaction_hash: str) -> OnChainTransaction:
        self.calls.append((chain, transaction_hash))
        return OnChainTransaction(
            sender=WALLET,
            to=self.to,
            value="0",
            data="0xdeadbeef",
            confirmed=self.confirmed,
        )


def wallet_harness(reader: FakeChainRead | None = None) -> tuple[Harness, FakeChainRead]:
    broadcast = FakeBroadcast()
    venue = FakeVenueSubmit()
    sink = MemoryJournal()
    reader = reader or FakeChainRead()
    flow = UserSignedOrderFlow(
        adapter=FakeWalletAdapter(),
        simulation=FakeSimulation(),
        broadcast=broadcast,
        venue_submit=venue,
        sink=sink,
        kill_switch=KillSwitch(read=lambda: False),
        chain_transactions=reader,
    )
    h = harness(flow=flow, sink=sink, broadcast=broadcast, venue=venue)
    return h, reader


def test_an_evm_prepare_returns_the_object_the_wallet_sends(client_for: Any) -> None:
    h, _ = wallet_harness()
    prepared = body(h.client)
    transaction = prepared["transaction"]
    assert transaction["to"] == "0x00000000000000000000000000000000000000aa"
    assert transaction["data"] == "0xdeadbeef"
    assert transaction["chain_id"] == 8453


def test_a_wallet_broadcast_is_verified_on_chain_before_the_journal(client_for: Any) -> None:
    h, reader = wallet_harness()
    body(h.client)
    response = h.client.post(
        f"/api/v1/live/orders/{KEY}/submit", json={"transaction_hash": "0x" + "c" * 64}
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "submitted"
    assert response.json()["transaction_hash"] == "0x" + "c" * 64
    assert reader.calls == [(CHAIN, "0x" + "c" * 64)]
    assert h.venue.calls == 1
    assert len(h.sink) == 1


def test_a_wallet_broadcast_that_does_not_match_the_approval_is_refused(client_for: Any) -> None:
    h, _ = wallet_harness(FakeChainRead(to="0x00000000000000000000000000000000000000bb"))
    body(h.client)
    response = h.client.post(
        f"/api/v1/live/orders/{KEY}/submit", json={"transaction_hash": "0x" + "c" * 64}
    )
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "TRANSACTION_APPROVAL_MISMATCH"
    assert h.venue.calls == 0
    assert len(h.sink) == 0


def test_a_replayed_submit_reads_as_replayed_not_as_a_second_fill(client_for: Any) -> None:
    h = harness()
    prepared = body(h.client)
    first = h.client.post(f"/api/v1/live/orders/{KEY}/submit", json=signed_body(prepared))
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "submitted"
    assert first.json()["replayed"] is False

    second = h.client.post(f"/api/v1/live/orders/{KEY}/submit", json=signed_body(prepared))
    assert second.status_code == 200, second.text
    assert second.json()["status"] == "submitted"
    assert second.json()["replayed"] is True
    assert len(h.sink) == 1
    # The retry is answered from the booking, not by broadcasting or submitting again.
    assert len(h.broadcast.calls) == 1
    assert h.venue.calls == 1


def test_a_second_distinct_transaction_hash_is_refused_not_reported_as_a_replay(
    client_for: Any,
) -> None:
    """Two confirmed hashes for one prepared order would spend twice and book once."""
    h, reader = wallet_harness()
    body(h.client)
    first_hash = "0x" + "c" * 64
    first = h.client.post(
        f"/api/v1/live/orders/{KEY}/submit", json={"transaction_hash": first_hash}
    )
    assert first.status_code == 200, first.text
    assert first.json()["replayed"] is False

    second = h.client.post(
        f"/api/v1/live/orders/{KEY}/submit", json={"transaction_hash": "0x" + "d" * 64}
    )
    assert second.status_code == 409, second.text
    assert second.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"
    # Neither the chain read nor the venue saw the second answer, and the booking stands.
    assert [call[1] for call in reader.calls] == [first_hash]
    assert h.venue.calls == 1
    assert len(h.sink) == 1
    status = h.client.get(f"/api/v1/live/orders/{KEY}")
    assert status.json()["transaction_hash"] == first_hash
    assert status.json()["status"] == "submitted"


def test_a_same_key_reprepare_with_a_changed_amount_is_refused(client_for: Any) -> None:
    """An idempotency key names one trade; a changed payload is a conflict, not a retry."""
    h = harness()
    prepared = body(h.client)
    submitted = h.client.post(f"/api/v1/live/orders/{KEY}/submit", json=signed_body(prepared))
    assert submitted.status_code == 200, submitted.text

    changed = h.client.post(
        "/api/v1/live/orders/prepare",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "99",
            "idempotency_key": KEY,
        },
    )
    assert changed.status_code == 409, changed.text
    assert changed.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"
    # The booked order and its status are untouched; nothing re-entered the flow.
    status = h.client.get(f"/api/v1/live/orders/{KEY}")
    assert status.json()["status"] == "submitted"
    assert h.venue.calls == 1
    assert len(h.sink) == 1


def test_a_same_key_reprepare_after_submit_does_not_reset_the_status(client_for: Any) -> None:
    """A retry of the identical prepare is idempotent and cannot un-submit the order."""
    h = harness()
    prepared = body(h.client)
    submitted = h.client.post(f"/api/v1/live/orders/{KEY}/submit", json=signed_body(prepared))
    assert submitted.status_code == 200, submitted.text

    again = h.client.post(
        "/api/v1/live/orders/prepare",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "100",
            "idempotency_key": KEY,
        },
    )
    assert again.status_code == 200, again.text
    assert again.json()["raw"] == prepared["raw"]
    status = h.client.get(f"/api/v1/live/orders/{KEY}")
    assert status.json()["status"] == "submitted"
    assert h.venue.calls == 1
    assert len(h.sink) == 1


def test_another_principal_cannot_read_or_overwrite_the_order(client_for: Any) -> None:
    h = harness()
    prepared = body(h.client)
    other = {"x-test-principal": "user-2"}

    read = h.client.get(f"/api/v1/live/orders/{KEY}", headers=other)
    assert read.status_code == 409
    assert read.json()["detail"]["code"] == "NOT_FOUND"

    overwrite = h.client.post(
        f"/api/v1/live/orders/{KEY}/submit", json=signed_body(prepared), headers=other
    )
    assert overwrite.status_code == 409
    assert overwrite.json()["detail"]["code"] == "NOT_FOUND"
    assert h.broadcast.calls == [] and h.venue.calls == 0 and len(h.sink) == 0

    # The owner's order is untouched and still prepared.
    own = h.client.get(f"/api/v1/live/orders/{KEY}")
    assert own.status_code == 200 and own.json()["status"] == "prepared"

    # Nor can another principal re-prepare the same key to replace the held order.
    replace = h.client.post(
        "/api/v1/live/orders/prepare",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "100",
            "idempotency_key": KEY,
        },
        headers=other,
    )
    assert replace.status_code == 409
    assert replace.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert h.client.get(f"/api/v1/live/orders/{KEY}").json()["status"] == "prepared"


def test_a_restart_then_reprepare_cannot_book_the_same_order_twice(client_for: Any) -> None:
    """A new process over the same durable sink must not re-broadcast and re-book.

    The realistic retry after a restart is: prepare the same trade again, then submit. The
    service keeps its prepared order in memory, so the second process re-prepares and
    reaches the flow; the sink's group check is what stops ``fill:{order_id}`` landing
    twice. Before the durable guard, this probe booked the group twice and broadcast
    twice for one order.
    """
    sink, broadcast, venue = MemoryJournal(), FakeBroadcast(), FakeVenueSubmit()

    def process() -> Harness:
        flow = UserSignedOrderFlow(
            adapter=FakeAdapter(),
            simulation=FakeSimulation(),
            broadcast=broadcast,
            venue_submit=venue,
            sink=sink,
            kill_switch=KillSwitch(read=lambda: False),
        )
        return harness(flow=flow, sink=sink, broadcast=broadcast, venue=venue)

    first = process()
    prepared = body(first.client)
    submitted = first.client.post(f"/api/v1/live/orders/{KEY}/submit", json=signed_body(prepared))
    assert submitted.status_code == 200, submitted.text
    assert len(broadcast.calls) == 1 and venue.calls == 1 and len(sink) == 1

    second = process()
    prepared_again = body(second.client)
    replay = second.client.post(
        f"/api/v1/live/orders/{KEY}/submit", json=signed_body(prepared_again)
    )

    assert replay.status_code == 409, replay.text
    assert replay.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert len(broadcast.calls) == 1
    assert venue.calls == 1
    assert sink.groups == (f"fill:{KEY}",)


def test_a_simulation_refusal_is_recorded_not_only_held_in_memory() -> None:
    """The refusal survives the process: the API writes it to the durable log."""
    log = MemoryAttemptLog()
    flow = UserSignedOrderFlow(
        adapter=FakeAdapter(),
        simulation=FakeSimulation(fail=True),
        broadcast=FakeBroadcast(),
        venue_submit=FakeVenueSubmit(),
        sink=MemoryJournal(),
        kill_switch=KillSwitch(read=lambda: False),
    )
    h = harness(flow=flow, refusals=log)

    response = h.client.post(
        "/api/v1/live/orders/prepare",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "100",
            "idempotency_key": KEY,
        },
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "SIMULATION_FAILED"
    rows = log.refusals(order_id=f"order:{KEY}")
    assert [row.reason for row in rows] == ["SIMULATION_FAILED"]
    assert rows[0].payload_fingerprint
    assert log.refusals(order_id=KEY) == (), "the bare key is not the order's identity"


def test_the_flow_and_the_service_record_one_refusal_under_one_identity() -> None:
    """Two writers of one refusal must agree on its id and payload fingerprint."""
    log = MemoryAttemptLog()
    flow = UserSignedOrderFlow(
        adapter=FakeAdapter(),
        simulation=FakeSimulation(fail=True),
        broadcast=FakeBroadcast(),
        venue_submit=FakeVenueSubmit(),
        sink=MemoryJournal(),
        kill_switch=KillSwitch(read=lambda: False),
        refusals=log,
    )
    h = harness(flow=flow, refusals=log)

    response = h.client.post(
        "/api/v1/live/orders/prepare",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "100",
            "idempotency_key": KEY,
        },
    )

    assert response.status_code == 409
    rows = log.refusals()
    assert len(rows) == 2, "both writers recorded the same refusal"
    assert {row.order_id for row in rows} == {f"order:{KEY}"}
    assert len({row.payload_fingerprint for row in rows}) == 1
    assert len({row.reason for row in rows}) == 1


def test_a_refusal_log_that_fails_is_reported_not_silent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Dropping the only evidence of a refusal must leave an operator a sign."""

    class BrokenLog(MemoryAttemptLog):
        def refuse(self, refusal: object) -> None:
            raise RuntimeError("the outbox is read-only")

    flow = UserSignedOrderFlow(
        adapter=FakeAdapter(),
        simulation=FakeSimulation(fail=True),
        broadcast=FakeBroadcast(),
        venue_submit=FakeVenueSubmit(),
        sink=MemoryJournal(),
        kill_switch=KillSwitch(read=lambda: False),
    )
    h = harness(flow=flow, refusals=BrokenLog())

    with caplog.at_level(logging.WARNING, logger="ezchain_api.services.live_orders"):
        response = h.client.post(
            "/api/v1/live/orders/prepare",
            json={
                "chain": CHAIN,
                "token_address": TOKEN,
                "side": "buy",
                "amount_usd": "100",
                "idempotency_key": KEY,
            },
        )

    assert response.status_code == 409
    assert f"order:{KEY}" in caplog.text
