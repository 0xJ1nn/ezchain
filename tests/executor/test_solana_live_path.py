# SPDX-License-Identifier: AGPL-3.0-or-later
"""The live path end to end: one pipeline, a real key, a chain in memory.

Build, bind, simulate, sign, broadcast, receipt and journal run through
:class:`ExecutionPipeline` in live mode with the Jupiter live venue. The chain checks the
ed25519 signature itself, so these tests fail if the signed bytes are not the message.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from ezchain_adapters.chains.solana_live import (
    JupiterLiveVenue,
    SolanaEffectSimulation,
    SolanaRpc,
)
from ezchain_adapters.chains.solana_swap import (
    JUPITER_PROGRAM,
    SOLANA_CLUSTER,
    TOKEN_PROGRAM,
    USDC_MINT,
    SolanaSwapDecoder,
    associated_token_account,
)
from ezchain_adapters.jupiter import JupiterClient
from ezchain_adapters.quotes import TokenBucket
from ezchain_core import (
    ApprovedIntent,
    Intent,
    KeyHandle,
    LiveSpendLimits,
    PositionState,
    to_minor_units,
    utcnow,
)
from ezchain_core.execution import Journal
from ezchain_core.live_limits import LiveDayUsage
from ezchain_core.vault import SessionScope
from ezchain_executor import (
    ExecutionPipeline,
    FileAttemptLog,
    KillSwitch,
    MemoryJournal,
    Reconciler,
    SigningBoundary,
)
from ezchain_executor.daemon import PublicAccount, VaultDaemon
from ezchain_executor.vault import HardwareSignerVault, SignerSignature, VaultTransactionSigner

from .solana_chain import (
    OTHER_TOKEN,
    RENT,
    STRANGER,
    TOKEN,
    Account,
    Aggregator,
    SolanaChain,
    new_wallet,
    swap_message,
    token_account,
)
from .test_outbox_restart import make_snapshot, risk_limits

OWNER = "user-1"


@dataclass
class KeyTransport:
    """Signs exactly the bytes it is given, as a vault does, and counts them."""

    key: Ed25519PrivateKey
    fingerprint: str
    payloads: list[bytes] = field(default_factory=list)

    def sign(self, handle_id: str, payload: bytes) -> SignerSignature:
        self.payloads.append(payload)
        return SignerSignature(signature=self.key.sign(payload), fingerprint=self.fingerprint)


class BookedJournal(MemoryJournal):
    """The in-memory journal, keeping each journal so a test can read its book and fill."""

    def __init__(self) -> None:
        super().__init__()
        self.journals: list[Journal] = []

    def append(self, journal: Journal) -> None:
        super().append(journal)
        self.journals.append(journal)


@dataclass
class Rig:
    chain: SolanaChain
    aggregator: Aggregator
    venue: JupiterLiveVenue
    transport: KeyTransport
    journal: BookedJournal
    pipeline: ExecutionPipeline
    outbox: Path

    async def buy(self, amount: str = "100", key: str = "buy-1") -> Any:
        intent = Intent(
            side="buy",
            amount_usd=Decimal(amount),
            chain="solana",
            token_address=TOKEN,
            idempotency_key=key,
            actor=OWNER,
        )
        return await self.pipeline.run(intent, snapshot=snapshot())

    async def sell(self, quantity: str, *, held: str, cost: str) -> Any:
        intent = Intent(
            side="sell",
            amount_usd=Decimal(0),
            quantity=Decimal(quantity),
            chain="solana",
            token_address=TOKEN,
            idempotency_key="sell-1",
            reduce_only=True,
            actor=OWNER,
        )
        position = PositionState(
            chain="solana",
            token_address=TOKEN,
            symbol="TEST",
            quantity=Decimal(held),
            cost_usd=Decimal(held) * Decimal(cost),
        )
        return await self.pipeline.run(intent, snapshot=snapshot(), position=position)

    def reconciler(self) -> Reconciler:
        """A new process: the same outbox file, and a venue that remembers nothing."""
        return Reconciler(
            attempts=FileAttemptLog(self.outbox),
            venue=venue_for(self.chain, self.aggregator),
            sink=self.journal,
            mode="live",
            min_age_seconds=0,
        )


def snapshot() -> Any:
    return replace(make_snapshot(), address=TOKEN)


def venue_for(chain: SolanaChain, aggregator: Aggregator, *, cap: int = 0) -> JupiterLiveVenue:
    async def no_wait(_: float) -> None:
        chain.height += 10

    client = JupiterClient(
        httpx.AsyncClient(
            base_url="https://aggregator.invalid", transport=httpx.MockTransport(aggregator.handler)
        ),
        limiter=TokenBucket(rate_per_second=1_000, burst=1_000),
    )
    return JupiterLiveVenue(
        client=client,
        rpc=SolanaRpc(url="http://chain.invalid", call=chain),
        wallet=chain.wallet,
        max_priority_fee_lamports=cap,
        sleep=no_wait,
    )


def rig(tmp_path: Path, *, cap: int = 0, **chain_values: Any) -> Rig:
    address, key = new_wallet()
    chain = SolanaChain(address, **chain_values)
    aggregator = Aggregator(chain)
    venue = venue_for(chain, aggregator, cap=cap)
    fingerprint = hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()
    transport = KeyTransport(key, fingerprint)
    handle = KeyHandle(
        handle_id="test-handle",
        owner=OWNER,
        custody="local_vault",
        chain="solana",
        address=address,
        fingerprint=fingerprint,
    )
    journal = BookedJournal()
    outbox = tmp_path / "attempts.jsonl"
    pipeline = ExecutionPipeline(
        venue=venue,
        sink=journal,
        limits=risk_limits(),
        kill_switch=KillSwitch(read=lambda: False),
        timeout_seconds=10,
        mode="live",
        attempts=FileAttemptLog(outbox),
        signing=SigningBoundary(
            cluster=SOLANA_CLUSTER,
            recipient=address,
            program_id=JUPITER_PROGRAM,
            adapter=venue,
            signer=VaultTransactionSigner(HardwareSignerVault(transport), handle),
            decoder=venue,
        ),
        simulation=SolanaEffectSimulation(venue.rpc, max_priority_fee_lamports=cap),
        live_limits=LiveSpendLimits(
            max_order_minor=to_minor_units(Decimal("1000")),
            max_daily_notional_minor=to_minor_units(Decimal("10000")),
            max_daily_loss_minor=to_minor_units(Decimal("1000")),
            enabled_chains=frozenset({"solana"}),
        ),
        live_usage=lambda intent: LiveDayUsage(),
    )
    return Rig(chain, aggregator, venue, transport, journal, pipeline, outbox)


# --- A trade that settles -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_live_buy_is_signed_landed_and_booked_from_the_receipt(tmp_path: Path) -> None:
    r = rig(tmp_path)
    result = await r.buy()

    assert result.status == "filled", result.reason
    fill = result.fill
    # What left the wallet is what is booked, and the chain's own name is the digest.
    assert fill.notional_usd == Decimal("100")
    assert fill.quantity == Decimal("50")
    assert fill.price_usd == Decimal("2")
    assert fill.transaction_digest in r.chain.settled
    assert fill.signer_fingerprint == r.transport.fingerprint
    # The network fee and the new account's rent, priced in USD by the same venue.
    assert fill.fee_usd == Decimal(5_000 + RENT) / Decimal(10**9) * 150
    assert len(r.transport.payloads) == 1 and len(r.chain.sent) == 1
    assert r.chain.sent[0][65:] == r.transport.payloads[0]
    assert r.journal.groups
    assert all(journal.book == "live" for journal in r.journal.journals)
    assert FileAttemptLog(r.outbox).pending(before=result.fill.created_at) == ()
    # SOL is never wrapped, and no priority fee is asked for when none is allowed.
    assert r.aggregator.swap_bodies[0]["wrapAndUnwrapSol"] is False
    assert r.aggregator.swap_bodies[0]["prioritizationFeeLamports"] == 0


@pytest.mark.asyncio
async def test_the_journal_follows_the_receipt_when_it_differs_from_the_quote(
    tmp_path: Path,
) -> None:
    r = rig(tmp_path, fill_ratio=Decimal("0.996"))
    result = await r.buy()
    assert result.status == "filled", result.reason
    assert result.order.quantity == Decimal("50")
    assert result.fill.quantity == Decimal("49.8")
    assert result.fill.notional_usd == Decimal("100")


@pytest.mark.asyncio
async def test_a_better_price_than_quoted_is_booked_not_refused(tmp_path: Path) -> None:
    r = rig(tmp_path, fill_ratio=Decimal("1.02"))
    result = await r.buy()
    assert result.status == "filled", result.reason
    assert result.fill.quantity == Decimal("51")
    assert result.fill.notional_usd == Decimal("100")


@pytest.mark.asyncio
async def test_a_live_sell_books_its_proceeds(tmp_path: Path) -> None:
    r = rig(tmp_path, tokens=50 * 10**9)
    result = await r.sell("20", held="50", cost="1.5")
    assert result.status == "filled", result.reason
    assert result.fill.quantity == Decimal("20")
    assert result.fill.notional_usd == Decimal("40")
    assert result.fill.price_usd == Decimal("2")


@pytest.mark.asyncio
async def test_the_same_bytes_are_sent_again_and_signed_once(tmp_path: Path) -> None:
    r = rig(tmp_path, send_errors=3)
    result = await r.buy()
    assert result.status == "filled", result.reason
    assert len(r.chain.sent) == 4 and len(set(r.chain.sent)) == 1
    assert len(r.transport.payloads) == 1


# --- Bytes that never reach the key -------------------------------------------------------


def replace_amount(account: Account, amount: int) -> Account:
    data = bytearray(account.data)
    data[64:72] = amount.to_bytes(8, "little")
    return Account(account.program, account.lamports, bytes(data))


@pytest.mark.parametrize(
    ("override", "code"),
    [
        ({"in_raw": 200_000_000}, "TRANSACTION_AMOUNT_MISMATCH"),
        ({"out_raw": 40 * 10**9}, "TRANSACTION_MIN_OUT_MISMATCH"),
        ({"slippage_bps": 5_000}, "TRANSACTION_MIN_OUT_MISMATCH"),
        ({"platform_fee": 10}, "TRANSACTION_APPROVAL_MISMATCH"),
        ({"unit_price": 1_000_000}, "TRANSACTION_APPROVAL_MISMATCH"),
        ({"destination": STRANGER}, "TRANSACTION_RECIPIENT_MISMATCH"),
        ({"explicit_destination": STRANGER}, "TRANSACTION_RECIPIENT_MISMATCH"),
        ({"source": STRANGER}, "TRANSACTION_MINT_MISMATCH"),
        ({"out_mint": OTHER_TOKEN}, "TRANSACTION_RECIPIENT_MISMATCH"),
        # A token approval to a stranger, which no balance would show.
        (
            {"extra": ((TOKEN_PROGRAM, (STRANGER,), b"\x04" + bytes(8)),)},
            "TRANSACTION_PROGRAM_MISMATCH",
        ),
    ],
)
@pytest.mark.asyncio
async def test_a_build_that_is_not_the_approved_trade_never_reaches_the_key(
    tmp_path: Path, override: dict[str, Any], code: str
) -> None:
    r = rig(tmp_path)
    r.aggregator.build_overrides = override
    result = await r.buy()
    assert (result.status, result.reason) == ("rejected", code)
    assert r.transport.payloads == [] and r.chain.sent == []


def lose_other_token(chain: SolanaChain) -> None:
    account = associated_token_account(chain.wallet, OTHER_TOKEN)
    chain.accounts[account] = Account(
        TOKEN_PROGRAM, RENT, token_account(OTHER_TOKEN, chain.wallet, 77)
    )

    def effect(after: dict[str, Account]) -> None:
        after[account] = replace_amount(after[account], 0)

    chain.also = effect


def lose_sol(chain: SolanaChain) -> None:
    def effect(after: dict[str, Account]) -> None:
        after[chain.wallet].lamports -= 1

    chain.also = effect


def give_wallet_away(chain: SolanaChain) -> None:
    def effect(after: dict[str, Account]) -> None:
        after[chain.wallet].program = TOKEN_PROGRAM

    chain.also = effect


def gain_delegate(chain: SolanaChain) -> None:
    source = associated_token_account(chain.wallet, USDC_MINT)

    def effect(after: dict[str, Account]) -> None:
        amount = int.from_bytes(after[source].data[64:72], "little")
        after[source].data = token_account(USDC_MINT, chain.wallet, amount, delegate=STRANGER)

    chain.also = effect


def new_account_with_delegate(chain: SolanaChain) -> None:
    target = associated_token_account(chain.wallet, TOKEN)

    def effect(after: dict[str, Account]) -> None:
        amount = int.from_bytes(after[target].data[64:72], "little")
        after[target].data = token_account(TOKEN, chain.wallet, amount, delegate=STRANGER)

    chain.also = effect


def pay_too_little(chain: SolanaChain) -> None:
    chain.fill_ratio = Decimal("0.9")


@pytest.mark.parametrize(
    "hostile",
    [
        lose_sol,
        lose_other_token,
        give_wallet_away,
        gain_delegate,
        new_account_with_delegate,
        pay_too_little,
    ],
)
@pytest.mark.asyncio
async def test_a_route_that_also_harms_the_wallet_is_stopped_by_its_effect(
    tmp_path: Path, hostile: Callable[[SolanaChain], None]
) -> None:
    r = rig(tmp_path)
    hostile(r.chain)
    # A transaction can only touch accounts it names, so the hostile route names it.
    other = associated_token_account(r.chain.wallet, OTHER_TOKEN)
    if other in r.chain.accounts:
        r.aggregator.build_overrides = {"also_names": (other,)}
    result = await r.buy()
    assert (result.status, result.reason) == ("rejected", "SIMULATION_FAILED")
    assert r.transport.payloads == [] and r.chain.sent == []


@pytest.mark.asyncio
async def test_a_balance_that_moves_during_the_simulation_refuses(tmp_path: Path) -> None:
    r = rig(tmp_path)
    simulate = r.chain.rpc_simulateTransaction

    def and_a_deposit(raw: str, options: Any) -> dict[str, Any]:
        answer = simulate(raw, options)
        r.chain.accounts[r.chain.wallet].lamports += 1
        return answer

    r.chain.rpc_simulateTransaction = and_a_deposit  # type: ignore[method-assign]
    result = await r.buy()
    assert (result.status, result.reason) == ("rejected", "SIMULATION_FAILED")
    assert r.transport.payloads == []


@pytest.mark.asyncio
async def test_a_priority_fee_inside_its_cap_is_allowed(tmp_path: Path) -> None:
    r = rig(tmp_path, cap=50_000)
    r.aggregator.build_overrides = {"unit_price": 100_000}
    result = await r.buy()
    assert result.status == "filled", result.reason
    asked = r.aggregator.swap_bodies[0]["prioritizationFeeLamports"]
    assert asked["priorityLevelWithMaxLamports"]["maxLamports"] == 50_000


# --- Broadcasts that do not settle --------------------------------------------------------


@pytest.mark.asyncio
async def test_a_transaction_that_expires_is_a_proven_failure(tmp_path: Path) -> None:
    r = rig(tmp_path, mode="drop")
    result = await r.buy()
    assert result.reason == "BROADCAST_EXPIRED"
    assert r.journal.groups == ()
    # Nothing moved, so the wallet may trade again.
    r.chain.mode = "land"
    assert (await r.buy(key="buy-2")).status == "filled"


@pytest.mark.asyncio
async def test_a_transaction_that_fails_on_chain_books_nothing(tmp_path: Path) -> None:
    r = rig(tmp_path, mode="revert")
    result = await r.buy()
    assert result.reason == "UNBOOKABLE_RECEIPT"
    assert r.journal.groups == ()


@pytest.mark.asyncio
async def test_a_restart_books_the_landed_trade_once_from_its_signature(tmp_path: Path) -> None:
    r = rig(tmp_path)

    # The transaction lands, and the process loses the chain before it can read that.
    def unreachable(*_: Any) -> Any:
        raise RuntimeError("the node did not answer")

    readable = r.chain.rpc_getTransaction
    r.chain.rpc_getTransaction = unreachable  # type: ignore[method-assign]
    result = await r.buy()
    assert result.reason == "BROADCAST_UNRESOLVED"
    assert r.journal.groups == () and len(r.chain.settled) == 1
    # Until that is known, the wallet places no new entry.
    assert (await r.buy(key="buy-2")).reason in ("BROADCAST_UNRESOLVED", "BROADCAST_UNKNOWN")

    r.chain.rpc_getTransaction = readable  # type: ignore[method-assign]
    outcomes = [row.outcome for row in await r.reconciler().run()]
    assert outcomes == ["journaled"]
    assert await r.reconciler().run() == ()
    (booked,) = r.journal.journals
    assert booked.book == "live"
    assert booked.fill.notional_usd == Decimal("100") and booked.fill.quantity == Decimal("50")


@pytest.mark.asyncio
async def test_one_empty_answer_never_releases_a_claim_that_can_still_land(tmp_path: Path) -> None:
    r = rig(tmp_path, mode="drop")
    r.venue.sleep = _give_up
    result = await r.buy()
    assert result.status == "rejected"

    rows = await r.reconciler().run()
    assert [row.outcome for row in rows] == ["pending"]
    # Past the expiry height, the same empty answer is proof.
    r.chain.height += 1_000
    rows = await r.reconciler().run()
    assert [(row.outcome, row.reason) for row in rows] == [("failed", "BROADCAST_EXPIRED")]


async def _give_up(_: float) -> None:
    raise RuntimeError("the process stopped")


@pytest.mark.asyncio
async def test_a_restart_closes_a_claim_whose_transaction_failed(tmp_path: Path) -> None:
    r = rig(tmp_path, mode="revert")

    def unreachable(*_: Any) -> Any:
        raise RuntimeError("the node did not answer")

    readable = r.chain.rpc_getTransaction
    r.chain.rpc_getTransaction = unreachable  # type: ignore[method-assign]
    assert (await r.buy()).reason == "BROADCAST_UNRESOLVED"
    r.chain.rpc_getTransaction = readable  # type: ignore[method-assign]
    assert [row.outcome for row in await r.reconciler().run()] == ["failed"]
    assert r.journal.groups == ()


def test_the_venue_never_shows_its_endpoint() -> None:
    address, _ = new_wallet()
    chain = SolanaChain(address)
    assert "chain.invalid" not in repr(venue_for(chain, Aggregator(chain)))


# --- The signer process reads the same bytes ----------------------------------------------


def signer_request(
    message: bytes, approved: ApprovedIntent, *, decimals: int | None = 9
) -> dict[str, Any]:
    from ezchain_executor.daemon_client import _approved_body

    body: dict[str, Any] = {
        "op": "sign_approved_transaction",
        "handle_id": "test-handle",
        "prepared": base64.b64encode(message).decode(),
        "approved": _approved_body(approved),
        "unattended": False,
        "nonce": secrets.token_hex(16),
    }
    if decimals is not None:
        body["token_decimals"] = decimals
    return body


def signer_process(address: str, key: Ed25519PrivateKey) -> tuple[VaultDaemon, KeyTransport]:
    fingerprint = hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()
    transport = KeyTransport(key, fingerprint)
    daemon = VaultDaemon(
        secret=b"TEST_ONLY_" * 4,
        transport=transport,
        accounts={"test-handle": PublicAccount(address, fingerprint)},
        decoders={"solana": SolanaSwapDecoder(max_priority_fee_lamports=0)},
    )
    daemon.state.unlocked_at = daemon.clock()
    daemon.state.unlocked_handle = "test-handle"
    return daemon, transport


def approval(address: str, **changes: Any) -> ApprovedIntent:
    values: dict[str, Any] = {
        "chain": "solana",
        "cluster": SOLANA_CLUSTER,
        "mint": TOKEN,
        "side": "buy",
        "amount": Decimal("100"),
        "min_out": Decimal("49.75"),
        "recipient": address,
        "program_id": JUPITER_PROGRAM,
        "idempotency_key": "signer-1",
        "actor": OWNER,
    }
    values.update(changes)
    return ApprovedIntent(**values)


def ask(daemon: VaultDaemon, body: dict[str, Any]) -> dict[str, Any]:
    return daemon.handle_request({"auth": daemon.auth_for(body), "body": body})


def built(address: str, **changes: Any) -> bytes:
    values: dict[str, Any] = {
        "in_mint": USDC_MINT,
        "out_mint": TOKEN,
        "in_raw": 100_000_000,
        "out_raw": 50 * 10**9,
    }
    values.update(changes)
    return swap_message(address, **values)


def test_the_signer_process_signs_a_real_swap_message() -> None:
    address, key = new_wallet()
    daemon, transport = signer_process(address, key)
    message = built(address)
    answer = ask(daemon, signer_request(message, approval(address)))
    assert answer["ok"] is True
    key.public_key().verify(base64.b64decode(answer["signature"]), message)
    assert transport.payloads == [message]


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"in_raw": 100_000_001}, "TRANSACTION_AMOUNT_MISMATCH"),
        ({"slippage_bps": 10_000}, "TRANSACTION_MIN_OUT_MISMATCH"),
        ({"destination": STRANGER}, "TRANSACTION_RECIPIENT_MISMATCH"),
        ({"unit_price": 1}, "TRANSACTION_APPROVAL_MISMATCH"),
    ],
)
def test_the_signer_process_refuses_a_message_that_is_not_the_approval(
    changes: dict[str, Any], code: str
) -> None:
    address, key = new_wallet()
    daemon, transport = signer_process(address, key)
    answer = ask(daemon, signer_request(built(address, **changes), approval(address)))
    assert answer["ok"] is False and code in str(answer)
    assert transport.payloads == []


def test_the_signer_process_refuses_another_wallet_and_missing_decimals() -> None:
    address, key = new_wallet()
    stranger, _ = new_wallet()
    daemon, transport = signer_process(address, key)
    for body in (
        signer_request(built(stranger), approval(address)),
        signer_request(built(address), approval(address), decimals=None),
        signer_request(b"{}", approval(address)),
    ):
        assert ask(daemon, body)["ok"] is False
    assert transport.payloads == []


def test_a_derived_token_account_matches_the_recorded_chain() -> None:
    """The two accounts in the recorded build belong to this wallet on the real chain."""
    from ezchain_adapters.jupiter import SOL_MINT

    wallet = "1nc1nerator11111111111111111111111111111111"
    assert (
        associated_token_account(wallet, USDC_MINT)
        == "HJBFa89kpAX47JnpEP3u1TpxxQkLomY5M8XttaYx7N1Y"
    )
    assert (
        associated_token_account(wallet, SOL_MINT) == "4eLJBMQH3D6kP5ErUke3EdJu85ifYDhpx8v7nGjjNKPh"
    )


# --- What a receipt must not hide ----------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("harm", [lose_other_token, lose_sol])
async def test_a_receipt_with_a_loss_outside_the_trade_is_not_booked(
    tmp_path: Path, harm: Callable[[SolanaChain], None]
) -> None:
    """The simulation is skipped here, so only the receipt can notice the loss."""
    r = rig(tmp_path)

    class Blind:
        async def simulate(self, approved: ApprovedIntent, raw: bytes) -> object:
            return {"ok": True}

    r.pipeline.simulation = Blind()
    harm(r.chain)
    result = await r.buy()
    assert (result.status, result.reason) == ("rejected", "RECEIPT_EXCEEDS_ORDER")
    assert r.journal.journals == []
    # The money moved, so the claim stays open for a person.
    assert len(FileAttemptLog(r.outbox).pending(before=utcnow())) == 1


@pytest.mark.parametrize(
    ("side", "expired", "signed"),
    [("sell", False, True), ("sell", True, False), ("buy", False, False)],
)
def test_an_unattended_exit_without_a_known_value_is_signed_inside_its_scope(
    side: str, expired: bool, signed: bool
) -> None:
    """No price must not trap an exit; an expired scope and an unpriced entry still refuse."""
    address, key = new_wallet()
    daemon, _ = signer_process(address, key)
    daemon.state.scopes[OWNER] = SessionScope(
        owner=OWNER,
        chain="solana",
        token_allowlist=(TOKEN,),
        max_per_trade_usd=Decimal(500),
        max_per_day_usd=Decimal(500),
        expires_at=utcnow() + timedelta(days=-1 if expired else 1),
    )
    if side == "buy":
        message, approved = built(address), approval(address)
    else:
        message = built(
            address, in_mint=TOKEN, out_mint=USDC_MINT, in_raw=50 * 10**9, out_raw=100_000_000
        )
        approved = approval(address, side="sell", amount=Decimal(50), min_out=Decimal("99.5"))
    body = {**signer_request(message, approved), "unattended": True, "notional_usd": None}
    assert ask(daemon, body)["ok"] is signed
