# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live orders on a local fork of mainnet: real routes, real bytes, a real signer process.

The key is made inside the run, imported through a pipe and thrown away. The fork listens
on loopback and forwards nothing, so no order here can reach a public network. The shipped
switch is never touched: the derived mode comes through the composition's own seam, as in
``tests/api/test_live_execution.py``.

Needs the ``surfpool`` program and the network (mainnet is read, the aggregator is asked
for routes). ``EZCHAIN_FORK_REHEARSAL=1`` turns it on; otherwise every case skips.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import secrets
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from tools.testbench import fork as forks
from tools.testbench.processes import ToolMissing

from ezchain_adapters import DexScreenerClient
from ezchain_adapters.chains.rpc_simulate import HttpJsonRpcCall
from ezchain_adapters.chains.solana import b58decode, b58encode
from ezchain_adapters.chains.solana_swap import JUPITER_PROGRAM, USDC_MINT
from ezchain_adapters.http import DEFAULT_TIMEOUT_SECONDS
from ezchain_adapters.jupiter import LITE_BASE, JupiterClient
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_session
from ezchain_api.mode import LIVE_EXECUTOR_SHIPPED, ExecutionModeState
from ezchain_api.models import Base, ProtectionArmRow, SystemFlagRow
from ezchain_api.routers import live_orders as router
from ezchain_api.services import live_execution as live
from ezchain_api.services import onchain, protection
from ezchain_api.services.api_keys import Principal
from ezchain_api.services.chain_rpc import ChainRpc
from ezchain_api.services.system_flags import KILL_SWITCH_KEY
from ezchain_core.ledger import BOOK_LIVE
from ezchain_engine.protection import evaluate_all_arms

BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
OWNER = "user:rehearsal"
ORDINARY_POOLS = "Raydium,Raydium CLMM,Whirlpool,Meteora DLMM"
QUOTE_SERVICE_PAUSE_SECONDS = 15
CENTS = 100_000_000  # ledger minor units in one dollar
PERSON = Principal(subject=OWNER, scopes=frozenset({"admin"}), legacy=True)
VAULT = [sys.executable, "-c", "from ezchain_api.vault_cli import main; raise SystemExit(main())"]


def live_mode(_: Settings) -> ExecutionModeState:
    return ExecutionModeState(mode="live", live_available=True, live_blocked_reason=None)


def market() -> DexScreenerClient:
    return DexScreenerClient(
        httpx.AsyncClient(base_url=DexScreenerClient.base_url, timeout=DEFAULT_TIMEOUT_SECONDS)
    )


@pytest.fixture()
def fork() -> Iterator[forks.Fork]:
    # One fork for each case: its copy of a pool ages from the moment it is first read.
    if os.environ.get("EZCHAIN_FORK_REHEARSAL") != "1":
        pytest.skip("the fork rehearsal is off (set EZCHAIN_FORK_REHEARSAL=1)")
    try:
        forks.binary()
    except ToolMissing as exc:
        pytest.skip(str(exc))
    with forks.running() as running:
        yield running
    # The public quote service is shared and limits each caller; the next case starts fresh.
    time.sleep(QUOTE_SERVICE_PAUSE_SECONDS)


class ProcessStopped(BaseException):
    """The process ends right after a send: nothing in it may catch this and go on."""


@dataclass
class Wire(HttpJsonRpcCall):
    """The API's own RPC client, with the two faults a rehearsal needs to cause."""

    drop_sends: bool = False
    die_after_send: bool = False
    sent: list[str] = field(default_factory=list)
    timeout: float = 30.0

    async def call(self, url: str, method: str, params: list[object]) -> dict[str, Any]:
        assert url.startswith("http://127.0.0.1:"), "a rehearsal only talks to loopback"
        if method == "sendTransaction":
            self.sent.append(str(params[0]))
            if self.drop_sends:
                signature = base64.b64decode(str(params[0]))[1:65]
                return {"jsonrpc": "2.0", "id": 1, "result": b58encode(signature)}
        answer = await super().call(url, method, params)
        if method == "sendTransaction" and self.die_after_send:
            raise ProcessStopped
        return answer


class Aggregator(httpx.AsyncHTTPTransport):
    """The real aggregator, asked for routes a fork can run.

    Some market makers on mainnet push a new price every slot and refuse to trade without
    it. A fork gets no pushes, so quotes here are limited to ordinary pools. ``tamper``
    swaps the aggregator's program for a stranger's in the build.
    """

    tamper = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/quote"):
            request.url = request.url.copy_merge_params({"dexes": ORDINARY_POOLS})
        response = await super().handle_async_request(request)
        if not self.tamper or not request.url.path.endswith("/swap"):
            return response
        await response.aread()
        body = response.json()
        raw = base64.b64decode(body["swapTransaction"])
        known = b58decode(JUPITER_PROGRAM)
        assert known in raw
        body["swapTransaction"] = base64.b64encode(raw.replace(known, b"\x51" * 32)).decode()
        return httpx.Response(200, json=body)


@dataclass
class Rig:
    fork: forks.Fork
    settings: Settings
    sessions: Any
    address: str
    handle: str
    environ: dict[str, str]
    phrase: str
    wire: Wire = field(default_factory=Wire)
    aggregator: Aggregator = field(default_factory=Aggregator)

    def vault(self, *args: str, stdin: str = "") -> str:
        # A session of its own has no terminal, so the prompts read the pipe.
        done = subprocess.run(  # noqa: S603 - this interpreter, no shell
            [*VAULT, *args], input=stdin, env=self.environ, capture_output=True, text=True,
            timeout=60, start_new_session=True, check=False,
        )  # fmt: skip
        assert done.returncode == 0, done.stderr[-400:]
        return done.stdout

    def unlock(self) -> None:
        self.vault("unlock", "--handle", self.handle, stdin=f"{self.phrase}\n")

    async def build(self) -> live.LiveExecution:
        service = await live.build_live_execution(
            self.settings,
            self.sessions,
            dexscreener=market(),
            jupiter=JupiterClient(
                httpx.AsyncClient(
                    base_url=LITE_BASE, transport=self.aggregator, timeout=DEFAULT_TIMEOUT_SECONDS
                )
            ),
            call=self.wire,
            derive=live_mode,
        )
        assert service is not None
        return service

    async def verify(self) -> onchain.Verification:
        """Does the ledger agree with the fork, read through the API's own reader?"""
        seam = ChainRpc.from_settings(self.settings)
        assert seam is not None
        try:
            with self.sessions() as session:
                return await onchain.verify_book(
                    session, readers=seam.balance_readers(), book=BOOK_LIVE
                )
        finally:
            await seam.aclose()

    def held(self) -> Decimal:
        with self.sessions() as session:
            return live.live_position(session, "solana", BONK).quantity


@pytest.fixture()
def rig(fork: forks.Fork, tmp_path: Path) -> Iterator[Rig]:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    public = key.public_key().public_bytes_raw()
    address, fingerprint = b58encode(public), hashlib.sha256(public).hexdigest()
    fork.give_sol(address, 1_000_000_000)
    fork.give_tokens(address, USDC_MINT, 1_000_000_000)

    if postgres := os.environ.get("EZCHAIN_TEST_POSTGRES_URL"):
        engine = create_engine(postgres)
        Base.metadata.drop_all(engine)
    else:
        engine = create_engine(
            f"sqlite+pysqlite:///{tmp_path / 'live.db'}",
            connect_args={"check_same_thread": False},
        )
    Base.metadata.create_all(engine)
    with tempfile.TemporaryDirectory(prefix="ezl-") as folder:
        path, api_secret = str(Path(folder) / "s"), secrets.token_hex(32)
        environ = {
            **{name: os.environ[name] for name in ("PATH", "PYTHONPATH") if name in os.environ},
            "HOME": folder,
            "EZCHAIN_VAULT_DAEMON_SECRET": api_secret,
            "EZCHAIN_VAULT_OPERATOR_SECRET": secrets.token_hex(32),
            "EZCHAIN_VAULT_DAEMON_SOCKET": path,
        }
        phrase, file = secrets.token_hex(16), str(Path(folder) / "vault.json")
        rig = Rig(fork, None, sessionmaker(bind=engine), address, "", environ, phrase)  # type: ignore[arg-type]
        secret = b58encode(key.private_bytes_raw() + public)
        rig.vault(
            "import", "--vault", file, "--format", "solana_base58", "--family", "svm",
            "--owner", OWNER, "--address", address, "--fingerprint", fingerprint,
            stdin=f"{secret}\n{phrase}\n{phrase}\n",
        )  # fmt: skip
        daemon = subprocess.Popen(  # noqa: S603 - this interpreter, no shell
            [*VAULT, "serve", "--vault", file, "--socket", path],
            env=environ, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )  # fmt: skip
        try:
            deadline = time.monotonic() + 30
            while not Path(path).exists():
                assert daemon.poll() is None and time.monotonic() < deadline
                time.sleep(0.05)
            from ezchain_executor.vault_local import EncryptedLocalVaultStore

            rig.handle = EncryptedLocalVaultStore(path=Path(file)).records()[0].id
            rig.unlock()
            rig.settings = Settings(  # type: ignore[call-arg]
                environment="test",
                execution_mode="paper",
                live_enabled_chains=["solana"],
                chain_rpc_urls={"solana": fork.url},
                executor_outbox_path=str(tmp_path / "attempts.jsonl"),
                vault_daemon_secret=api_secret,
                vault_daemon_socket=path,
                live_signer_handle=rig.handle,
                live_signer_owner=OWNER,
                live_max_order_minor=50 * CENTS,
                live_max_daily_notional_minor=200 * CENTS,
                live_max_daily_loss_minor=100 * CENTS,
            ).model_copy(update={"execution_mode": "live"})
            yield rig
        finally:
            daemon.terminate()
            daemon.wait(timeout=10)
            engine.dispose()


def client_for(rig: Rig, service: live.LiveExecution) -> httpx.AsyncClient:
    app = FastAPI()
    app.include_router(router.router)
    app.dependency_overrides[get_settings] = lambda: rig.settings
    app.state.live_execution = service

    @app.middleware("http")
    async def _principal(request: Request, call_next: Any) -> Any:
        request.state.principal = PERSON
        return await call_next(request)

    def session() -> Iterator[Any]:
        with rig.sessions() as value:
            yield value

    app.dependency_overrides[get_session] = session
    # In this loop, not a test client's own: the service keeps its connections open.
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://rehearsal")


# As long as a key the web client sends, so a short column would show here.
RUN = "3f0c1a52-6a0e-4c1e-9b53-0d4d7f1f2a11"
BUY = {"chain": "solana", "token_address": BONK, "side": "buy", "amount_usd": "20"}
SELL = {"chain": "solana", "token_address": BONK, "side": "sell"}


async def order(client: httpx.AsyncClient, trade: dict[str, Any], key: str) -> dict[str, Any]:
    quote = await client.post("/api/v1/live/quote", json=trade)
    assert quote.status_code == 200, quote.text
    answer = await client.post(
        "/api/v1/live/orders",
        json={**trade, "idempotency_key": key, "confirm_token": quote.json()["confirm_token"]},
    )
    body: dict[str, Any] = answer.json()
    print(f"[fork] {trade['side']}: HTTP {answer.status_code} {body}")
    return body


def test_the_switch_is_still_off() -> None:
    assert LIVE_EXECUTOR_SHIPPED is False


async def test_a_buy_and_a_full_sell_settle_and_agree_with_the_chain(rig: Rig) -> None:
    client = client_for(rig, await rig.build())
    bought = await order(client, BUY, f"fork-buy-1-{RUN}")
    assert bought["status"] == "filled", bought
    seen = await rig.verify()
    assert (seen.checked, seen.drifts, seen.unverified) == (1, (), ())
    sold = await order(client, SELL, f"fork-sell-1-{RUN}")
    assert sold["status"] == "filled", sold
    assert rig.held() == 0
    seen = await rig.verify()
    assert (seen.drifts, seen.unverified) == ((), ())


async def test_a_stop_fires_unattended_inside_the_host_scope(rig: Rig) -> None:
    service = await rig.build()
    assert (await order(client_for(rig, service), BUY, f"fork-buy-2-{RUN}"))["status"] == "filled"
    with rig.sessions() as session:
        protection.create_arm(
            session, chain="solana", token_address=BONK, token_symbol="BONK",
            kind="stop_loss", params={"price_usd": "1"}, book=BOOK_LIVE,
        )  # fmt: skip
    source = market()
    # Without a scope the signer refuses, and the stop stays armed for the next pass.
    await evaluate_all_arms(rig.sessions, source, service, mode="live")
    assert rig.held() > 0
    with rig.sessions() as session:
        assert session.query(ProtectionArmRow).one().status == "armed"
    rig.vault(
        "session-scope", "set", "--owner", OWNER, "--chain", "solana", "--token", BONK,
        "--per-trade", "50", "--per-day", "100", "--expires", "2030-01-01T00:00:00Z",
    )  # fmt: skip
    results = await evaluate_all_arms(rig.sessions, source, service, mode="live")
    print(f"[fork] stop: {results}")
    assert rig.held() == 0
    with rig.sessions() as session:
        assert session.query(ProtectionArmRow).one().status == "triggered"
    assert (await rig.verify()).drifts == ()


async def test_each_refusal_sends_nothing(rig: Rig) -> None:
    service = await rig.build()
    client = client_for(rig, service)
    over = await order(client, {**BUY, "amount_usd": "60"}, f"fork-cap-{RUN}")
    assert "LIVE" in str(over) and "filled" not in str(over)

    rig.vault("lock")
    assert "VAULT_LOCKED" in str(await order(client, BUY, f"fork-locked-{RUN}"))
    rig.unlock()

    rig.aggregator.tamper = True
    foreign = await order(client, BUY, f"fork-foreign-{RUN}")
    assert foreign.get("status") != "filled"
    rig.aggregator.tamper = False

    # The money leaves between the start and the order: the simulated transfer reverts.
    rig.fork.give_tokens(rig.address, USDC_MINT, 1_000_000)
    assert "SIMULATION_FAILED" in str(await order(client, BUY, f"fork-revert-{RUN}"))
    rig.fork.give_tokens(rig.address, USDC_MINT, 1_000_000_000)

    with rig.sessions() as session:
        session.add(SystemFlagRow(key=KILL_SWITCH_KEY, value={"active": True}))
        session.commit()
    assert "KILL_SWITCH" in str(await order(client, BUY, f"fork-switch-{RUN}"))
    assert rig.wire.sent == [] and rig.held() == 0


async def test_an_order_that_never_lands_expires_and_is_failed(rig: Rig) -> None:
    service = await rig.build()
    rig.wire.drop_sends = True
    lost = await order(client_for(rig, service), BUY, f"fork-expired-{RUN}")
    assert lost.get("status") != "filled" and rig.wire.sent
    status = await service.status(f"order:fork-expired-{RUN}", OWNER)
    print(f"[fork] expired: {status}")
    assert status.status == "failed" and rig.held() == 0


async def test_a_restart_after_the_send_books_the_order_once(rig: Rig) -> None:
    service = await rig.build()
    rig.wire.die_after_send = True
    with pytest.raises((ProcessStopped, BaseExceptionGroup)):
        await order(client_for(rig, service), BUY, f"fork-restart-{RUN}")
    assert rig.held() == 0 and len(rig.wire.sent) == 1
    rig.wire.die_after_send = False
    await asyncio.sleep(2)
    again = await rig.build()
    # The start-up pass skips a claim younger than two minutes and the recurring one takes
    # it up after that. Zero age stands in for the wait.
    await again.pipeline.reconcile(min_age_seconds=0)
    status = await again.status(f"order:fork-restart-{RUN}", OWNER)
    print(f"[fork] after the restart: {status}")
    assert status.status == "filled" and rig.held() > 0 and len(rig.wire.sent) == 1
    seen = await rig.verify()
    assert (seen.checked, seen.drifts, seen.unverified) == (1, (), ())
