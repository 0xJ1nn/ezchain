"""Live order routes cannot bypass the gate or the one write path."""

from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

import pytest
from fastapi.testclient import TestClient

from ezchain_api.mode import ExecutionModeState, LiveGateRefused
from ezchain_api.routers import live_orders as router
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
    MemoryJournal,
    UserSignedOrderFlow,
    WalletFlowRefused,
    WalletSignature,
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

    async def simulate(self, chain: str, raw: bytes) -> None:
        object.__setattr__(self, "calls", self.calls + 1)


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


def harness(
    client_for: Any,
    *,
    mode: FakeMode | None = None,
    factory: FakeFactory | None = None,
) -> Harness:
    broadcast = FakeBroadcast()
    venue = FakeVenueSubmit()
    sink = MemoryJournal()
    flow = UserSignedOrderFlow(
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
    )
    client: TestClient = client_for(router.router, {router.get_live_orders: lambda: composed})
    return Harness(client=client, sink=sink, broadcast=broadcast, venue=venue)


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
    h = harness(client_for)
    prepared = body(h.client)
    assert prepared["mode"] == "live"
    assert prepared["order_id"] == KEY
    assert base64.b64decode(str(prepared["raw"]))
    assert len(str(prepared["payload_digest"])) == 64
    assert len(str(prepared["approval_digest"])) == 64


def test_submit_journals_through_the_one_write_path(client_for: Any) -> None:
    h = harness(client_for)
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
    h = harness(client_for)
    body(h.client)
    result = h.client.get(f"/api/v1/live/orders/{KEY}")
    assert result.status_code == 200
    assert result.json()["mode"] == "live"
    assert result.json()["status"] == "prepared"
    unknown = h.client.get("/api/v1/live/orders/does-not-exist")
    assert unknown.status_code == 409
    assert unknown.json()["detail"]["code"] == "ORDER_NOT_FOUND"


def test_forged_signature_refuses_before_broadcast_and_journal(client_for: Any) -> None:
    h = harness(client_for)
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
    h = harness(client_for, mode=provider)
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
    h = harness(client_for)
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
    h = harness(client_for, factory=FakeFactory(mismatch=True))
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
