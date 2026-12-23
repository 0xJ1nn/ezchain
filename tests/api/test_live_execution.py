# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live execution composed as the app composes it, with the derived mode injected.

A real key signs behind a real signer server over a socket; the chain and the aggregator
are in memory. ``LIVE_EXECUTOR_SHIPPED`` is never edited: validated paper settings are
copied into live mode, the mode comes through the composition's own seam, and one test
proves that the default seam builds nothing.
"""

from __future__ import annotations

import hashlib
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from tests.executor.solana_chain import TOKEN, Aggregator, SolanaChain, new_wallet
from tests.executor.test_outbox_restart import make_snapshot

from ezchain_adapters.chains.solana_swap import SolanaSwapDecoder
from ezchain_adapters.jupiter import JupiterClient
from ezchain_adapters.quotes import TokenBucket
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_session
from ezchain_api.mode import ExecutionModeState
from ezchain_api.models import Base, LedgerEntryRow, SystemFlagRow
from ezchain_api.routers import live_orders as router
from ezchain_api.routers import vault as vault_router
from ezchain_api.services import live_execution as live
from ezchain_api.services import paper
from ezchain_api.services.api_keys import Principal
from ezchain_api.services.system_flags import KILL_SWITCH_KEY
from ezchain_core import OrderRequest, utcnow
from ezchain_core.ledger import BOOK_LIVE, BOOK_PAPER
from ezchain_core.vault import SessionScope
from ezchain_engine import OrderRejected
from ezchain_executor.daemon import (
    DAEMON_SECRET_ENV,
    OPERATOR_SECRET_ENV,
    PublicAccount,
    VaultDaemon,
    VaultDaemonServer,
)
from ezchain_executor.daemon_client import DAEMON_SOCKET_ENV, VaultDaemonClient
from ezchain_executor.vault import SignerSignature

OWNER = "user:alice"
HANDLE = "h-test"
API_SECRET = "TEST_ONLY_api_secret_0123456789abcdef"  # noqa: S105 - a test value
HOST_SECRET = "TEST_ONLY_host_secret_0123456789abcdef"  # noqa: S105 - a test value
CENTS = 100_000_000  # ledger minor units in one dollar


def live_mode(_: Settings) -> ExecutionModeState:
    return ExecutionModeState(mode="live", live_available=True, live_blocked_reason=None)


class Market:
    async def get_token(self, chain: str, address: str, **_: Any) -> Any:
        return replace(make_snapshot(), chain=chain, address=address)


@dataclass
class Rig:
    chain: SolanaChain
    settings: Settings
    sessions: Any
    jupiter: JupiterClient
    operator: VaultDaemonClient
    signed: list[bytes]

    async def build(self, **overrides: Any) -> live.LiveExecution | None:
        values: dict[str, Any] = {"derive": live_mode, **overrides}
        settings = values.pop("settings", self.settings)
        service = await live.build_live_execution(
            settings,
            self.sessions,
            dexscreener=Market(),  # type: ignore[arg-type]
            jupiter=self.jupiter,
            call=self.chain,
            **values,
        )
        if service is not None:

            async def no_wait(_: float) -> None:
                self.chain.height += 10

            service.venue.sleep = no_wait
        return service

    def rows(self, book: str = BOOK_LIVE) -> list[LedgerEntryRow]:
        with self.sessions() as session:
            return [row for row in session.query(LedgerEntryRow) if row.book == book]


@pytest.fixture()
def rig(tmp_path: Path) -> Iterator[Rig]:
    address, key = new_wallet()
    fingerprint = hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()
    signed: list[bytes] = []

    class Transport:
        def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
            signed.append(payload)
            return SignerSignature(signature=key.sign(payload), fingerprint=fingerprint)

    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'live.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    chain = SolanaChain(address)
    aggregator = Aggregator(chain)
    jupiter = JupiterClient(
        httpx.AsyncClient(
            base_url="https://aggregator.invalid", transport=httpx.MockTransport(aggregator.handler)
        ),
        limiter=TokenBucket(rate_per_second=1_000, burst=1_000),
    )
    with tempfile.TemporaryDirectory(prefix="ezl-") as folder:
        socket = str(Path(folder) / "s")
        environ = {DAEMON_SECRET_ENV: API_SECRET, OPERATOR_SECRET_ENV: HOST_SECRET}
        daemon = VaultDaemon.from_env(
            Transport(),
            {HANDLE: PublicAccount(address, fingerprint)},
            unlock=lambda handle_id, passphrase: passphrase == "TEST_ONLY",  # noqa: S105
            decoders={"solana": SolanaSwapDecoder()},
            environ=environ,
        )
        server = VaultDaemonServer(daemon, socket_path=Path(socket))
        server.start()
        operator = VaultDaemonClient.for_operator(
            environ={DAEMON_SOCKET_ENV: socket, OPERATOR_SECRET_ENV: HOST_SECRET}
        )
        operator.unlock(handle_id=HANDLE, passphrase="TEST_ONLY")  # noqa: S106
        settings = Settings(  # type: ignore[call-arg]
            environment="test",
            execution_mode="paper",
            live_enabled_chains=["solana"],
            chain_rpc_urls={"solana": "http://127.0.0.1:8899"},
            executor_outbox_path=str(tmp_path / "attempts.jsonl"),
            vault_daemon_secret=API_SECRET,
            vault_daemon_socket=socket,
            live_signer_handle=HANDLE,
            live_signer_owner=OWNER,
            live_max_order_minor=200 * CENTS,
            live_max_daily_notional_minor=250 * CENTS,
            live_max_daily_loss_minor=100 * CENTS,
        ).model_copy(update={"execution_mode": "live"})
        try:
            yield Rig(chain, settings, sessionmaker(bind=engine), jupiter, operator, signed)
        finally:
            server.stop()
            engine.dispose()


def client_for(rig: Rig, service: live.LiveExecution | None, principal: Principal) -> TestClient:
    app = FastAPI()
    app.include_router(router.router)
    app.include_router(vault_router.router)
    app.dependency_overrides[get_settings] = lambda: rig.settings
    if service is not None:
        app.state.live_execution = service

    @app.middleware("http")
    async def _principal(request: Request, call_next: Any) -> Any:
        request.state.principal = principal
        return await call_next(request)

    def session() -> Iterator[Any]:
        with rig.sessions() as value:
            yield value

    app.dependency_overrides[get_session] = session
    return TestClient(app)


BUY = {"chain": "solana", "token_address": TOKEN, "side": "buy", "amount_usd": "100"}
PERSON = Principal(subject=OWNER, scopes=frozenset({"admin"}), legacy=True)


def confirmed(client: TestClient, trade: dict[str, Any], key: str = "order-key-1") -> Any:
    quote = client.post("/api/v1/live/quote", json=trade)
    assert quote.status_code == 200, quote.text
    return client.post(
        "/api/v1/live/orders",
        json={**trade, "idempotency_key": key, "confirm_token": quote.json()["confirm_token"]},
    )


# --- What must hold before anything is built ------------------------------------------------


@pytest.mark.asyncio
async def test_the_shipped_build_composes_nothing(rig: Rig) -> None:
    from ezchain_api.mode import derive_execution_mode

    assert await rig.build(derive=derive_execution_mode) is None
    assert rig.rows() == [] and rig.chain.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("change", "check"),
    [
        ({"executor_outbox_path": None}, "live_outbox"),
        ({"live_enabled_chains": []}, "live_venue"),
        ({"live_enabled_chains": ["solana", "base"]}, "live_venue"),
        ({"live_signer_handle": None}, "vault_daemon"),
        ({"live_signer_handle": "h-other"}, "vault_daemon"),
        ({"vault_daemon_secret": None}, "vault_daemon"),
        ({"vault_daemon_socket": "/nonexistent/s"}, "vault_daemon"),
        ({"chain_rpc_urls": {}}, "transaction_simulation"),
        ({"execution_mode": "paper"}, None),
    ],
)
async def test_each_missing_piece_builds_nothing_and_is_named(
    rig: Rig, change: dict[str, Any], check: str | None
) -> None:
    from ezchain_api.services.live_switch import live_readiness

    settings = rig.settings.model_copy(update=change)
    assert await rig.build(settings=settings) is None
    assert rig.rows() == []
    if check is not None:
        with rig.sessions() as session:
            report = {item.id: item for item in live_readiness(session, settings).checks}
        assert report[check].ok is False and report[check].reason_code
    response = client_for(rig, None, PERSON).post("/api/v1/live/quote", json=BUY)
    assert response.status_code == 503


@pytest.mark.asyncio
async def test_readiness_follows_the_signer_and_never_shows_a_secret(rig: Rig) -> None:
    assert live.signer_precondition(rig.settings).ok is True
    rig.operator.lock()
    locked = live.signer_precondition(rig.settings)
    assert (locked.ok, locked.reason_code) == (False, "VAULT_LOCKED")
    assert API_SECRET not in locked.detail


@pytest.mark.asyncio
async def test_an_empty_wallet_builds_nothing(rig: Rig) -> None:
    rig.chain.usdc = 0
    rig.chain.__post_init__()
    assert await rig.build() is None
    assert rig.rows() == []


# --- A person's order -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_confirmed_buy_and_its_exit_settle_in_the_live_book_only(rig: Rig) -> None:
    client = client_for(rig, await rig.build(), PERSON)
    bought = confirmed(client, BUY)
    assert bought.status_code == 200, bought.text
    body = bought.json()
    assert body["status"] == "filled" and body["transaction_hash"] in rig.chain.settled
    assert rig.rows(BOOK_PAPER) == []

    status = client.get(f"/api/v1/live/executions/{body['order_id']}").json()
    assert status == body

    exit_trade = {"chain": "solana", "token_address": TOKEN, "side": "sell"}
    sold = confirmed(client, exit_trade, key="order-key-2")
    assert sold.json()["status"] == "filled", sold.text
    with rig.sessions() as session:
        assert live.live_position(session, "solana", TOKEN).quantity == 0
        usage = live.live_day_usage(session)
    assert usage.notional_minor == 100 * CENTS
    assert len(rig.signed) == 2


@pytest.mark.asyncio
async def test_an_order_needs_the_token_of_that_exact_trade(rig: Rig) -> None:
    client = client_for(rig, await rig.build(), PERSON)
    token = client.post("/api/v1/live/quote", json=BUY).json()["confirm_token"]
    for trade, value in (
        ({**BUY, "amount_usd": "150"}, token),
        (BUY, "0.0." + "0" * 64),
        (BUY, token[:-1] + ("0" if token[-1] != "0" else "1")),
    ):
        answer = client.post(
            "/api/v1/live/orders",
            json={**trade, "idempotency_key": "order-key-1", "confirm_token": value},
        )
        assert answer.status_code == 409
        assert answer.json()["detail"]["code"] == "RISK_ACK_REQUIRED"
    assert rig.signed == [] and rig.chain.sent == []


@pytest.mark.asyncio
async def test_a_confirmation_expires(rig: Rig) -> None:
    service = await rig.build()
    assert service is not None
    client = client_for(rig, service, PERSON)
    token = client.post("/api/v1/live/quote", json=BUY).json()["confirm_token"]
    service.tokens._now = lambda: utcnow() + live.timedelta(seconds=live.CONFIRM_SECONDS + 1)
    answer = client.post(
        "/api/v1/live/orders",
        json={**BUY, "idempotency_key": "order-key-1", "confirm_token": token},
    )
    assert answer.json()["detail"]["code"] == "RISK_ACK_REQUIRED"


@pytest.mark.asyncio
async def test_a_price_that_moved_after_the_confirmation_is_not_signed(rig: Rig) -> None:
    client = client_for(rig, await rig.build(), PERSON)
    token = client.post("/api/v1/live/quote", json=BUY).json()["confirm_token"]
    rig.chain.price *= Decimal("1.05")
    # The aggregator client keeps a quote for five seconds; this is the next one.
    rig.jupiter._cache.clear()
    answer = client.post(
        "/api/v1/live/orders",
        json={**BUY, "idempotency_key": "order-key-1", "confirm_token": token},
    )
    assert (answer.json()["status"], answer.json()["reason"]) == ("refused", "QUOTE_EXPIRED")
    assert rig.signed == []


@pytest.mark.asyncio
async def test_an_agent_key_and_another_person_cannot_trade_this_wallet(rig: Rig) -> None:
    service = await rig.build()
    agent = Principal(subject=OWNER, scopes=frozenset({"trade"}), key_id="key-1", legacy=False)
    other = Principal(subject="user:bob", scopes=frozenset({"admin"}), legacy=True)
    codes = [
        client_for(rig, service, who).post("/api/v1/live/quote", json=BUY).json()["detail"]["code"]
        for who in (agent, other)
    ]
    assert codes == ["AUTOMATION_CONSENT_REQUIRED", "CUSTODY_OWNER_MISMATCH"]


@pytest.mark.asyncio
async def test_a_locked_vault_the_kill_switch_and_the_caps_stop_an_order(rig: Rig) -> None:
    client = client_for(rig, await rig.build(), PERSON)
    over = confirmed(client, {**BUY, "amount_usd": "201"}, key="order-key-1")
    rig.operator.lock()
    locked = confirmed(client, BUY, key="order-key-2")
    rig.operator.unlock(handle_id=HANDLE, passphrase="TEST_ONLY")  # noqa: S106
    with rig.sessions() as session:
        session.add(SystemFlagRow(key=KILL_SWITCH_KEY, value={"active": True, "reason": "x"}))
        session.commit()
    stopped = confirmed(client, BUY, key="order-key-3")
    assert [item.json()["reason"] for item in (over, locked, stopped)] == [
        "LIVE_ORDER_ABOVE_CAP",
        "VAULT_LOCKED",
        "KILL_SWITCH_ACTIVE",
    ]
    assert rig.chain.sent == []


@pytest.mark.asyncio
async def test_the_daily_cap_counts_what_the_ledger_already_bought(rig: Rig) -> None:
    client = client_for(rig, await rig.build(), PERSON)
    assert confirmed(client, {**BUY, "amount_usd": "150"}).json()["status"] == "filled"
    second = confirmed(client, {**BUY, "amount_usd": "150"}, key="order-key-2").json()
    assert second["status"] == "refused" and "DAILY" in second["reason"]


@pytest.mark.asyncio
async def test_a_restart_keeps_the_order_and_never_sends_it_twice(rig: Rig) -> None:
    first = confirmed(client_for(rig, await rig.build(), PERSON), BUY).json()
    client = client_for(rig, await rig.build(), PERSON)
    assert client.get(f"/api/v1/live/executions/{first['order_id']}").json() == first
    sent, booked = len(rig.chain.sent), len(rig.rows())
    again = confirmed(client, BUY)
    assert again.json()["status"] == "filled"
    assert (len(rig.chain.sent), len(rig.rows())) == (sent, booked)


# --- Orders nobody approved ----------------------------------------------------------------


def stop(quantity: str, key: str = "protection-1") -> OrderRequest:
    return OrderRequest(
        chain="solana",
        token_address=TOKEN,
        side="sell",
        amount_usd=Decimal(0),
        idempotency_key=key,
        quantity=Decimal(quantity),
        reduce_only=True,
    )


@pytest.mark.asyncio
async def test_a_stop_needs_the_host_scope_and_then_fires_unattended(rig: Rig) -> None:
    service = await rig.build()
    assert service is not None
    assert confirmed(client_for(rig, service, PERSON), BUY).json()["status"] == "filled"
    with rig.sessions() as session:
        held = live.live_position(session, "solana", TOKEN).quantity
    with pytest.raises(OrderRejected) as refused:
        await service.place_order(stop(str(held)))
    assert refused.value.reason == "VAULT_APPROVAL_DENIED"

    rig.operator.set_session_scope(
        scope=SessionScope(
            owner=OWNER,
            chain="solana",
            token_allowlist=(TOKEN,),
            max_per_trade_usd=Decimal(1),
            max_per_day_usd=Decimal(1),
            expires_at=utcnow() + live.timedelta(days=1),
        )
    )
    order_id = await service.place_order(stop(str(held)))
    assert (await service.status(order_id, OWNER)).status == "filled"
    sent = len(rig.chain.sent)
    assert await service.place_order(stop(str(held))) == order_id
    assert len(rig.chain.sent) == sent


@pytest.mark.asyncio
async def test_a_strategy_without_a_live_record_is_refused(rig: Rig) -> None:
    service = await rig.build()
    assert service is not None
    request = OrderRequest(
        chain="solana",
        token_address=TOKEN,
        side="buy",
        amount_usd=Decimal(50),
        idempotency_key="strategy-1",
        strategy_id="s-1",
    )
    with pytest.raises(OrderRejected):
        await service.place_order(request)
    assert rig.signed == []


# --- What the live screens read ------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_live_account_is_unknown_until_it_opens_and_never_holds_paper(rig: Rig) -> None:
    client = client_for(rig, None, PERSON)
    closed = client.get("/api/v1/live/account").json()
    assert (closed["opened"], closed["cash_usd"], closed["positions"]) == (False, None, [])

    client = client_for(rig, await rig.build(), PERSON)
    opened = client.get("/api/v1/live/account").json()
    assert (opened["mode"], opened["opened"], Decimal(opened["cash_usd"])) == (
        "live",
        True,
        Decimal(rig.chain.usdc) / 1_000_000,
    )
    with rig.sessions() as session:
        paper.ensure_genesis(session, Decimal(12345))
        session.commit()
    assert client.get("/api/v1/live/account").json()["cash_usd"] == opened["cash_usd"]

    assert confirmed(client, BUY).json()["status"] == "filled"
    held = client.get("/api/v1/live/account").json()
    assert [(row["mode"], Decimal(row["quantity"])) for row in held["positions"]] == [
        ("live", Decimal(50))
    ]


@pytest.mark.asyncio
async def test_the_signer_read_shows_public_facts_to_its_owner_only(rig: Rig) -> None:
    client = client_for(rig, None, PERSON)
    state = client.get("/api/v1/vault/signer").json()
    assert (state["reachable"], state["unlocked"], state["address"]) == (
        True,
        True,
        rig.chain.wallet,
    )
    assert state["scopes"] == []
    rig.operator.set_session_scope(
        scope=SessionScope(
            owner=OWNER,
            chain="solana",
            token_allowlist=(TOKEN,),
            max_per_trade_usd=Decimal(5),
            max_per_day_usd=Decimal(10),
            expires_at=utcnow() + live.timedelta(days=1),
        )
    )
    rig.operator.lock()
    state = client.get("/api/v1/vault/signer").json()
    assert (state["unlocked"], state["reason"]) == (False, "VAULT_LOCKED")
    assert [scope["max_per_trade_usd"] for scope in state["scopes"]] == ["5"]

    other = Principal(subject="user:bob", scopes=frozenset({"read"}), legacy=False)
    stranger = client_for(rig, None, other)
    assert stranger.get("/api/v1/vault/signer").status_code == 403
    assert stranger.get("/api/v1/live/account").status_code == 403

    rig.settings = rig.settings.model_copy(update={"vault_daemon_socket": "/nonexistent/s"})
    gone = client_for(rig, None, PERSON).get("/api/v1/vault/signer").json()
    assert (gone["configured"], gone["reachable"], gone["reason"]) == (
        True,
        False,
        "VAULT_UNREACHABLE",
    )
