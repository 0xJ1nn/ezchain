# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live execution composed as the app composes it, with the derived mode injected.

A real key signs behind a real signer server over a socket; the chain and the aggregator
are in memory. ``LIVE_EXECUTOR_SHIPPED`` is never edited: validated paper settings are
copied into live mode, the mode comes through the composition's own seam, and one test
proves that the default seam builds nothing.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy import Engine, String, create_engine, select
from sqlalchemy.orm import sessionmaker
from tests.executor import solana_chain
from tests.executor.solana_chain import TOKEN, Aggregator, SolanaChain, new_wallet
from tests.executor.test_outbox_restart import make_snapshot

from ezchain_adapters import get_chain, snapshot_from_pairs
from ezchain_adapters.chains.solana_swap import USDC_MINT, SolanaSwapDecoder
from ezchain_adapters.jupiter import JupiterClient
from ezchain_adapters.quotes import TokenBucket
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_session
from ezchain_api.mode import ExecutionModeState
from ezchain_api.models import Base, LedgerEntryRow, SystemFlagRow, TrackedAccountRow
from ezchain_api.routers import live_orders as router
from ezchain_api.routers import vault as vault_router
from ezchain_api.services import live_execution as live
from ezchain_api.services import onchain, paper, protection
from ezchain_api.services.api_keys import Principal
from ezchain_api.services.system_flags import KILL_SWITCH_KEY
from ezchain_core import Intent, OrderRequest, utcnow
from ezchain_core.ledger import BOOK_LIVE, BOOK_PAPER
from ezchain_core.vault import SessionScope
from ezchain_engine import OrderRejected
from ezchain_engine.protection import evaluate_all_arms
from ezchain_engine.scheduler import KillSwitchExecutor
from ezchain_executor.agent_scope import OrderScopeRefused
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
# As long as the keys the web client and the protection engine send.
ORDER_KEY = "live-3f0c1a52-6a0e-4c1e-9b53-0d4d7f1f2a11"
STOP_KEY = "protection:8cb00772-32af-4a87-96d4-d16cec2f3b3a:level-12"
CENTS = 100_000_000  # ledger minor units in one dollar


def live_mode(_: Settings) -> ExecutionModeState:
    return ExecutionModeState(mode="live", live_available=True, live_blocked_reason=None)


class Market:
    safety: Any = "as recorded"

    async def get_token(self, chain: str, address: str, **_: Any) -> Any:
        snapshot = replace(make_snapshot(), chain=chain, address=address)
        return snapshot if self.safety == "as recorded" else replace(snapshot, safety=self.safety)


@dataclass
class Rig:
    chain: SolanaChain
    settings: Settings
    sessions: Any
    jupiter: JupiterClient
    operator: VaultDaemonClient
    signed: list[bytes]
    market: Market = field(default_factory=Market)

    async def build(self, **overrides: Any) -> live.LiveExecution | None:
        values: dict[str, Any] = {"derive": live_mode, **overrides}
        settings = values.pop("settings", self.settings)
        service = await live.build_live_execution(
            settings,
            self.sessions,
            dexscreener=self.market,  # type: ignore[arg-type]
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


def every_value_fits_its_column(engine: Engine) -> None:
    """PostgreSQL refuses a longer value, and a refused ledger row is a trade nobody booked."""
    with engine.connect() as connection:
        for table in Base.metadata.sorted_tables:
            limits = {
                column.name: column.type.length
                for column in table.columns
                if isinstance(column.type, String) and column.type.length is not None
            }
            for row in connection.execute(select(table)).mappings():
                for name, limit in limits.items():
                    assert len(row[name] or "") <= limit, f"{table.name}.{name}: {row[name]}"


@pytest.fixture()
def rig(tmp_path: Path) -> Iterator[Rig]:
    address, key = new_wallet()
    fingerprint = hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()
    signed: list[bytes] = []

    class Transport:
        def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
            signed.append(payload)
            return SignerSignature(signature=key.sign(payload), fingerprint=fingerprint)

    # SQLite ignores a column's declared length and PostgreSQL does not. The same tests run on
    # PostgreSQL when this names an empty throwaway database.
    if postgres := os.environ.get("EZCHAIN_TEST_POSTGRES_URL"):
        engine = create_engine(postgres)
        Base.metadata.drop_all(engine)
    else:
        engine = create_engine(
            f"sqlite+pysqlite:///{tmp_path / 'live.db'}",
            connect_args={"check_same_thread": False},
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
            every_value_fits_its_column(engine)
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


def confirmed(client: TestClient, trade: dict[str, Any], key: str = ORDER_KEY) -> Any:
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
async def test_one_confirmation_sends_one_order(rig: Rig) -> None:
    client = client_for(rig, await rig.build(), PERSON)
    quoted = client.post("/api/v1/live/quote", json=BUY).json()["confirm_token"]

    def send(key: str, trade: dict[str, Any] = BUY) -> Any:
        return client.post(
            "/api/v1/live/orders",
            json={**trade, "idempotency_key": key, "confirm_token": quoted},
        )

    first = send("order-key-1")
    assert first.json()["status"] == "filled"
    assert send("order-key-2").json()["detail"]["code"] == "RISK_ACK_REQUIRED"
    # The same order again is its own answer; the same key for another trade is not.
    assert send("order-key-1").json() == first.json()
    other = confirmed(client, {**BUY, "amount_usd": "50"}, key="order-key-1")
    assert (other.status_code, other.json()["detail"]["code"]) == (409, "IDEMPOTENCY_CONFLICT")
    assert len(rig.chain.sent) == 1


@pytest.mark.asyncio
async def test_a_fill_never_goes_below_what_the_person_read(rig: Rig) -> None:
    client = client_for(rig, await rig.build(), PERSON)
    start = rig.chain.price
    for number, move in enumerate(("1.009", "1.02")):
        rig.chain.price = start
        rig.jupiter._cache.clear()
        shown = client.post("/api/v1/live/quote", json=BUY).json()
        rig.chain.price = start * Decimal(move)
        rig.jupiter._cache.clear()
        answer = client.post(
            "/api/v1/live/orders",
            json={
                **BUY,
                "idempotency_key": f"order-key-{number}",
                "confirm_token": shown["confirm_token"],
            },
        ).json()
        if number == 0:
            with rig.sessions() as session:
                got = live.live_position(session, "solana", TOKEN).quantity
            assert answer["status"] == "filled" and got >= Decimal(shown["min_amount_out"])
        else:
            assert (answer["status"], answer["reason"]) == ("refused", "QUOTE_EXPIRED")


def test_a_confirmation_that_waited_too_long_is_refused_before_signing() -> None:
    now = utcnow()
    authority = live.OrderAuthority()
    intent = Intent(
        side="buy",
        amount_usd=Decimal(100),
        chain="solana",
        token_address=TOKEN,
        idempotency_key="waited-1",
        actor=OWNER,
    )
    authority.confirmed[intent.key] = live.Confirmed(Decimal(1), now)
    order = SimpleNamespace(quote=SimpleNamespace(min_amount_out=Decimal(2)))
    with pytest.raises(OrderScopeRefused):
        authority.check(intent, order, notional_usd=Decimal(100), now=now)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_a_person_passes_only_the_warnings_they_were_shown(rig: Rig) -> None:
    client = client_for(rig, await rig.build(), PERSON)
    quiet = client.post("/api/v1/live/quote", json=BUY).json()
    assert quiet["warnings"] == []

    # A public market feed never proves a token safe, so this is every real token.
    rig.market.safety = None
    unseen = client.post(
        "/api/v1/live/orders",
        json={**BUY, "idempotency_key": "order-key-1", "confirm_token": quiet["confirm_token"]},
    )
    assert unseen.json()["reason"] == "SAFETY_UNVERIFIED" and rig.signed == []

    shown = client.post("/api/v1/live/quote", json=BUY).json()
    assert [item["code"] for item in shown["warnings"]] == ["SAFETY_UNVERIFIED"]
    forged = shown["confirm_token"].replace("SAFETY_UNVERIFIED", "")
    refused = client.post(
        "/api/v1/live/orders",
        json={**BUY, "idempotency_key": "order-key-2", "confirm_token": forged},
    )
    assert refused.status_code == 409 and rig.signed == []
    assert confirmed(client, BUY, key="order-key-3").json()["status"] == "filled"


@pytest.mark.asyncio
async def test_a_warning_the_person_set_to_stop_refuses_the_quote(rig: Rig) -> None:
    rig.settings = rig.settings.model_copy(
        update={"choice_limit_modes": {"SAFETY_UNVERIFIED": "stop"}}
    )
    rig.market.safety = None
    client = client_for(rig, await rig.build(), PERSON)
    quote = client.post("/api/v1/live/quote", json=BUY)
    assert quote.status_code == 409
    assert quote.json()["detail"]["code"] == "SAFETY_UNVERIFIED"


@pytest.mark.asyncio
async def test_no_acceptance_passes_an_integrity_finding_or_an_unattended_buy(rig: Rig) -> None:
    service = await rig.build()
    assert service is not None
    everything = frozenset({"SAFETY_UNVERIFIED", "SNAPSHOT_STALE", "MISSING_RISK_INPUTS"})
    service.pipeline.accepted_warnings = lambda _: everything
    buy = Intent(
        side="buy",
        amount_usd=Decimal(100),
        chain="solana",
        token_address=TOKEN,
        idempotency_key="accepted-1",
        actor=OWNER,
    )
    blind = await service.pipeline.run(buy, snapshot=None, equity_usd=Decimal(1000))
    assert (blind.status, blind.reason) == ("denied", "MISSING_RISK_INPUTS")

    service.pipeline.accepted_warnings = service.authority.accepted_warnings
    rig.market.safety = None
    snapshot = await rig.market.get_token("solana", TOKEN)
    unattended = await service.pipeline.run(buy, snapshot=snapshot, equity_usd=Decimal(1000))
    assert unattended.reason == "SAFETY_UNVERIFIED" and rig.signed == []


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


@pytest.mark.asyncio
async def test_an_order_left_open_is_settled_without_another_restart(rig: Rig) -> None:
    class ProcessStopped(BaseException):
        pass

    send = rig.chain.rpc_sendTransaction

    def send_and_stop(*args: Any) -> str:
        send(*args)
        raise ProcessStopped

    first = await rig.build()
    assert first is not None
    buy = Intent(
        side="buy",
        amount_usd=Decimal(100),
        chain="solana",
        token_address=TOKEN,
        idempotency_key="left-open-1",
        actor=OWNER,
    )
    token = (await first.preview(buy, person=True)).confirm_token
    rig.chain.rpc_sendTransaction = send_and_stop  # type: ignore[method-assign]
    with pytest.raises(ProcessStopped):
        await first.place_confirmed(buy, confirm_token=token, person=True)

    # The start-up pass leaves a claim this young alone: its sender may still be alive.
    service = await rig.build()
    assert service is not None
    assert (await service.status("order:left-open-1", OWNER)).status == "pending"

    service.pipeline.timeout_seconds = -2.0  # stands in for the two minutes of waiting
    service.pipeline._in_flight["other"] = ("", asyncio.get_running_loop().create_future())
    watch = asyncio.create_task(service.settle_forever(0.01))
    try:
        await asyncio.sleep(0.1)
        assert (await service.status("order:left-open-1", OWNER)).status == "pending"
        service.pipeline._in_flight.clear()
        for _ in range(200):
            if (await service.status("order:left-open-1", OWNER)).status == "filled":
                break
            await asyncio.sleep(0.01)
    finally:
        watch.cancel()
    assert (await service.status("order:left-open-1", OWNER)).status == "filled"
    assert len(rig.chain.sent) == 1


# --- Orders nobody approved ----------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_live_wallet_is_checked_against_the_chain(rig: Rig) -> None:
    service = await rig.build()
    assert confirmed(client_for(rig, service, PERSON), BUY).json()["status"] == "filled"
    asked: list[str] = []

    class Reader:
        def __init__(self, balance: Decimal) -> None:
            self.balance = balance

        async def token_balance(self, *, chain: str, address: str, token_address: str) -> Decimal:
            asked.append(address)
            return self.balance

    with rig.sessions() as session:
        held = live.live_position(session, "solana", TOKEN).quantity
        agrees = await onchain.verify_book(
            session, readers={"solana": Reader(held)}, book=BOOK_LIVE
        )
        assert (agrees.checked, agrees.drifts, agrees.unverified) == (1, (), ())
        assert asked == [rig.chain.wallet]
        drift = await onchain.verify_book(
            session, readers={"solana": Reader(held - 1)}, book=BOOK_LIVE
        )
        assert len(drift.drifts) == 1
    # A drift stops new entries until a person has looked.
    again = confirmed(client_for(rig, service, PERSON), BUY, key="order-key-2")
    assert again.json()["detail"]["code"] == "RECONCILE_DRIFT"


def test_a_book_follows_the_wallet_recorded_last(rig: Rig) -> None:
    with rig.sessions() as session:
        for address in ("first", "second", "second", "first"):
            onchain.track_account(session, book=BOOK_LIVE, chain="solana", address=address)
            assert onchain._tracked(session, BOOK_LIVE) == {"solana": address}
        assert session.query(TrackedAccountRow).count() == 2


def stop(quantity: str, key: str = STOP_KEY) -> OrderRequest:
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
@pytest.mark.parametrize("failure", ["simulation", "revert", "drop"])
async def test_a_stop_that_failed_once_sells_on_a_later_try(
    rig: Rig, failure: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same order key goes again, because nothing traded the first time."""
    service = await rig.build()
    assert service is not None
    assert confirmed(client_for(rig, service, PERSON), BUY).json()["status"] == "filled"
    with rig.sessions() as session:
        held = live.live_position(session, "solana", TOKEN).quantity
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
    simulate = rig.chain.rpc_simulateTransaction
    if failure == "simulation":
        rig.chain.rpc_simulateTransaction = lambda *_: {  # type: ignore[method-assign]
            "context": {"slot": rig.chain.height},
            "value": {"err": {"InstructionError": [2, {"Custom": 6001}]}, "logs": []},
        }
    else:
        rig.chain.mode = failure
    with pytest.raises(OrderRejected):
        await service.place_order(stop(str(held)))
    with rig.sessions() as session:
        assert live.live_position(session, "solana", TOKEN).quantity == held

    rig.chain.rpc_simulateTransaction = simulate  # type: ignore[method-assign]
    rig.chain.mode = "land"
    # A later try is built on a later block, so it is a different transaction.
    monkeypatch.setattr(solana_chain, "BLOCKHASH", b"\x62" * 32)
    order_id = await service.place_order(stop(str(held)))
    assert (await service.status(order_id, OWNER)).status == "filled"
    with rig.sessions() as session:
        assert live.live_position(session, "solana", TOKEN).quantity == 0
    sent = len(rig.chain.sent)
    assert await service.place_order(stop(str(held))) == order_id
    assert len(rig.chain.sent) == sent


def unattended_scope() -> SessionScope:
    return SessionScope(
        owner=OWNER,
        chain="solana",
        token_allowlist=(TOKEN,),
        max_per_trade_usd=Decimal(1),
        max_per_day_usd=Decimal(1),
        expires_at=utcnow() + live.timedelta(days=1),
    )


class PooledMarket(Market):
    """The real adapter rule over a real pool, and one like the pool of 26 December 2026."""

    false_price = "3939.23"

    async def get_token(self, chain: str, address: str, **_: Any) -> Any:
        def pool(name: str, quote: str, price: str, depth: float) -> dict[str, Any]:
            return {
                "chainId": "solana",
                "dexId": "amm",
                "pairAddress": name,
                "baseToken": {"address": address, "symbol": "T", "name": "Test"},
                "quoteToken": {"address": quote, "symbol": "Q", "name": "Quote"},
                "priceUsd": price,
                "priceNative": price,
                "liquidity": {"usd": depth, "base": depth, "quote": depth},
                "volume": {"h24": depth},
                "pairCreatedAt": 1_700_000_000_000,
            }

        solana = get_chain("solana")
        assert solana is not None
        pools = [
            pool("false", "UnknownQuoteToken", self.false_price, 9e9),
            pool("real", USDC_MINT, str(make_snapshot().price_usd), 500_000),
        ]
        read = snapshot_from_pairs(solana, address, pools, observed_at=utcnow())
        return replace(read, safety={"status": "verified", "reason": "TEST_ONLY"})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("false_price", "kind", "params"),
    [
        ("3939.23", "take_profit", {"price_usd": "4"}),
        ("0.0001", "stop_loss", {"price_usd": "1"}),
    ],
)
async def test_a_false_pool_neither_prices_nor_sells_a_live_position(
    rig: Rig, false_price: str, kind: str, params: dict[str, Any]
) -> None:
    """The cause of the JUP fault, on the live path: buy, then a target and a stop."""
    rig.market = PooledMarket()
    rig.market.false_price = false_price
    service = await rig.build()
    assert service is not None
    assert confirmed(client_for(rig, service, PERSON), BUY).json()["status"] == "filled"
    rig.operator.set_session_scope(scope=unattended_scope())
    with rig.sessions() as session:
        held = live.live_position(session, "solana", TOKEN).quantity
        protection.create_arm(
            session,
            chain="solana",
            token_address=TOKEN,
            token_symbol="T",
            kind=kind,  # type: ignore[arg-type]
            params=params,
            book=BOOK_LIVE,
        )
    sent = len(rig.chain.sent)
    results = await evaluate_all_arms(
        rig.sessions,
        rig.market,  # type: ignore[arg-type]
        KillSwitchExecutor(service, lambda: False),
        mode="live",
    )
    assert [(item.action, item.arm_status) for item in results] == [("hold", "armed")]
    assert len(rig.chain.sent) == sent
    with rig.sessions() as session:
        assert live.live_position(session, "solana", TOKEN).quantity == held


@pytest.mark.asyncio
@pytest.mark.parametrize("market_price", ["3939.23", "0.0001"])
async def test_a_live_buy_is_refused_while_quote_and_market_disagree(
    rig: Rig, market_price: str
) -> None:
    """Should a false price get past the pool rule, nothing is signed, and an exit still is."""
    service = await rig.build()
    assert service is not None
    client = client_for(rig, service, PERSON)
    token = client.post("/api/v1/live/quote", json=BUY).json()["confirm_token"]

    honest = rig.market.get_token

    async def false(*args: Any, **kwargs: Any) -> Any:
        return replace(await honest(*args, **kwargs), price_usd=Decimal(market_price))

    rig.market.get_token = false  # type: ignore[method-assign]
    refused = client.post("/api/v1/live/quote", json=BUY)
    assert refused.json()["detail"]["code"] == "PRICE_SOURCES_DISAGREE"
    # A person who confirmed before the price went wrong is stopped before the signature.
    late = client.post(
        "/api/v1/live/orders",
        json={**BUY, "idempotency_key": "order-key-2", "confirm_token": token},
    ).json()
    assert (late["status"], late["reason"]) == ("refused", "PRICE_SOURCES_DISAGREE")
    with pytest.raises(OrderRejected) as unattended:
        await service.place_order(
            OrderRequest(
                chain="solana",
                token_address=TOKEN,
                side="buy",
                amount_usd=Decimal(1),
                idempotency_key="unattended-buy-1",
            )
        )
    assert unattended.value.reason == "PRICE_SOURCES_DISAGREE"
    assert rig.signed == []

    rig.market.get_token = honest  # type: ignore[method-assign]
    assert confirmed(client, BUY, key="order-key-3").json()["status"] == "filled"
    rig.market.get_token = false  # type: ignore[method-assign]
    rig.operator.set_session_scope(scope=unattended_scope())
    with rig.sessions() as session:
        held = live.live_position(session, "solana", TOKEN).quantity
    order_id = await service.place_order(stop(str(held)))
    assert (await service.status(order_id, OWNER)).status == "filled"


@pytest.mark.asyncio
async def test_a_stop_that_settled_late_never_answers_for_a_new_position(
    rig: Rig, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = await rig.build()
    assert service is not None
    client = client_for(rig, service, PERSON)
    assert confirmed(client, BUY).json()["status"] == "filled"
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

    def arm() -> str:
        with rig.sessions() as session:
            return protection.create_arm(
                session,
                chain="solana",
                token_address=TOKEN,
                token_symbol="T",
                kind="stop_loss",
                params={"price_usd": "1000000"},
                book=BOOK_LIVE,
            ).id

    async def tick() -> list[tuple[str, str, str]]:
        results = await evaluate_all_arms(
            rig.sessions,
            rig.market,  # type: ignore[arg-type]
            KillSwitchExecutor(service, lambda: False),
            mode="live",
        )
        return [(item.action, item.reason, item.arm_status) for item in results]

    arm()
    receipt = rig.chain.rpc_getTransaction
    rig.chain.rpc_getTransaction = lambda *_: None  # type: ignore[method-assign]
    assert await tick() == [("hold", "BROADCAST_UNRESOLVED", "armed")]
    sent = len(rig.chain.sent)
    # Still out: the next tick waits for it and signs nothing new.
    signed = len(rig.signed)
    assert await tick() == [("hold", "BROADCAST_UNRESOLVED", "armed")]
    assert (len(rig.chain.sent), len(rig.signed)) == (sent, signed)

    rig.chain.rpc_getTransaction = receipt  # type: ignore[method-assign]
    await service.pipeline.reconcile(min_age_seconds=0)
    assert await tick() == [("trigger", "EXIT_SETTLED_LATE", "triggered")]
    assert len(rig.chain.sent) == sent

    # A new position needs its own stop, and that stop sells it.
    monkeypatch.setattr(solana_chain, "BLOCKHASH", b"\x62" * 32)
    rig.jupiter._cache.clear()
    assert confirmed(client, BUY, key="bought-again-1").json()["status"] == "filled"
    assert await tick() == []
    arm()
    assert await tick() == [("trigger", "STOP_LOSS", "triggered")]
    with rig.sessions() as session:
        assert live.live_position(session, "solana", TOKEN).quantity == 0


@pytest.mark.asyncio
async def test_a_trade_in_motion_is_not_reported_as_a_drift(rig: Rig) -> None:
    service = await rig.build()
    assert service is not None
    assert confirmed(client_for(rig, service, PERSON), BUY).json()["status"] == "filled"
    reads = iter([Decimal(0), Decimal(0), Decimal(7), Decimal(8)])

    class Chain:
        async def token_balance(self, **_: Any) -> Decimal:
            return next(reads)

    with rig.sessions() as session:
        moving = await onchain.verify_book(
            session,
            readers={"solana": Chain()},
            book=BOOK_LIVE,
            settling=lambda: frozenset({"solana"}),
        )
        steady = await onchain.verify_book(
            session, readers={"solana": Chain()}, book=BOOK_LIVE, settling=frozenset
        )
        changing = await onchain.verify_book(
            session, readers={"solana": Chain()}, book=BOOK_LIVE, recheck_seconds=0.01
        )
    assert (moving.drifts, len(moving.unverified)) == ((), 1)
    assert len(steady.drifts) == 1
    assert (changing.drifts, len(changing.unverified)) == ((), 1)


@pytest.mark.asyncio
async def test_an_unreadable_chain_at_start_up_leaves_the_api_running(rig: Rig) -> None:
    def unreachable(*_: Any) -> None:
        raise RuntimeError("https://rpc.invalid/?key=TEST_ONLY")

    rig.chain.rpc_getMultipleAccounts = unreachable  # type: ignore[method-assign,assignment]
    assert await rig.build() is None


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
