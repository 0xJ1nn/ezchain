# SPDX-License-Identifier: AGPL-3.0-or-later
"""Survival drill: an armed exit outlives a client disconnect and a daemon restart (#495).

The arm is a durable row and the engine tick is the only thing that evaluates it, so no
client connection may recall an exit or keep one alive. This drill creates the arm through
the HTTP route, then runs the tick in two separate sessions standing in for two daemon
processes: the first sees a safe mark and holds, the second sees the stop crossed and sells
once. A third process proves the triggered arm does not fire again, and the ledger proves
exactly one order, one fill and one balanced group across the gap — nothing invented.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker

from ezchain_adapters import QuoteRouter
from ezchain_api.config import Settings
from ezchain_api.models import LedgerEntryRow, PaperFillRow, PaperOrderRow, ProtectionArmRow
from ezchain_api.routers import protection
from ezchain_api.services.executor import PaperOrderExecutor
from ezchain_core.ledger import replay_balances
from ezchain_core.types import (
    OrderRequest,
    PairInfo,
    Quote,
    SourceRef,
    TokenSnapshot,
    utcnow,
)
from ezchain_engine.protection import evaluate_arm_row

CHAIN = "solana"
TOKEN = "So11111111111111111111111111111111111111112"
NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


class MovingSource:
    """A mark that the test moves between the two daemon starts."""

    def __init__(self, price: Decimal) -> None:
        self.price = price

    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        observed = utcnow()
        return TokenSnapshot(
            chain=chain,
            address=address,
            symbol="TEST",
            name="Test",
            safety={"status": "verified", "reason": "TEST_ONLY"},
            price_usd=self.price,
            liquidity_usd=Decimal("500000"),
            volume_24h_usd=Decimal("1000000"),
            price_change_m5=Decimal("0"),
            price_change_h1=Decimal("0"),
            price_change_h6=Decimal("0"),
            price_change_h24=Decimal("0"),
            pairs=(
                PairInfo(
                    pair_address="pair-1",
                    dex="jupiter",
                    quote_token="USDC",
                    price_usd=self.price,
                    liquidity_usd=Decimal("500000"),
                    volume_24h_usd=Decimal("1000000"),
                    url=None,
                ),
            ),
            source=SourceRef("test", None, observed),
            pair_created_at=observed - timedelta(days=1),
        )


class FixedQuote:
    """One executable Jupiter rung at the drill's price, for the buy and the exit."""

    kind = "jupiter"

    def __init__(self, price: Decimal) -> None:
        self.price = price

    def supports(self, chain: Any) -> bool:
        return chain.id == CHAIN

    async def quote(self, request: Any) -> Quote:
        if request.side == "buy":
            amount_in = request.amount_usd
            amount_out = amount_in / self.price
            token_in, token_out = "USDC", request.token_address
        else:
            amount_in = request.quantity
            amount_out = amount_in * self.price
            token_in, token_out = request.token_address, "USDC"
        return Quote(
            chain=CHAIN,
            token_in=token_in,
            token_out=token_out,
            side=request.side,
            amount_in=amount_in,
            amount_out=amount_out,
            price=self.price,
            price_impact_pct=Decimal("0.01"),
            fee_usd=Decimal(0),
            kind="jupiter",
            route="Jupiter",
            source=SourceRef("jupiter", None, utcnow()),
        )


def settings_for_drill() -> Settings:
    return Settings(
        environment="test",
        data_mode="fixture",
        database_url="sqlite+pysqlite://",
        auto_create_schema=False,
        paper_starting_cash_usd=Decimal("10000"),
        max_order_usd=Decimal("1000"),
        max_position_usd=Decimal("2500"),
        max_open_positions=10,
        max_daily_loss_usd=Decimal("500"),
        min_liquidity_usd=Decimal("10000"),
        paper_mark_max_order_usd=Decimal("250"),
    )


def process(engine: Engine, *, price: Decimal, settings: Settings) -> Any:
    """One daemon's tick: its own session factory and its own collaborators."""
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    source = MovingSource(price)
    router = QuoteRouter(providers=[FixedQuote(price)], dexscreener=source)  # type: ignore[arg-type]
    executor = PaperOrderExecutor(factory, settings, source, router)
    return factory, source, executor


async def _buy(session, settings: Settings, price: Decimal) -> None:
    from ezchain_api.services import paper

    source = MovingSource(price)
    router = QuoteRouter(providers=[FixedQuote(price)], dexscreener=source)  # type: ignore[arg-type]
    row = await paper.place_order(
        session,
        OrderRequest(
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            amount_usd=Decimal("100"),
            idempotency_key="drill-buy-1",
        ),
        settings,
        source,  # type: ignore[arg-type]
        router,
    )
    assert row.status == "filled"


async def _tick(engine: Engine, arm_id: str, *, price: Decimal, settings: Settings):
    factory, source, executor = process(engine, price=price, settings=settings)
    with factory() as daemon:
        row = daemon.get(ProtectionArmRow, arm_id)
        assert row is not None
        return await evaluate_arm_row(daemon, row, source, executor, now=NOW)


async def test_an_armed_exit_survives_a_disconnect_and_a_restart(
    engine: Engine, session, client_for
) -> None:
    settings = settings_for_drill()
    await _buy(session, settings, Decimal("1.00"))

    client = client_for(protection.router)
    created = client.post(
        "/api/v1/protection/arms",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "token_symbol": "TEST",
            "kind": "stop_loss",
            "params": {"price_usd": "0.90"},
        },
    )
    assert created.status_code == 201, created.text
    arm_id = created.json()["id"]

    # Every client disconnects: nothing is subscribed to any stream and the shared session
    # is closed. The arm is a row, not a connection, so it is still armed.
    session.close()
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    with factory() as observer:
        armed = observer.get(ProtectionArmRow, arm_id)
        assert armed is not None and armed.status == "armed"
        assert Decimal(str(armed.params["price_usd"])) == Decimal("0.90")

    # First daemon: the mark is safe. A hold must leave the exit armed and place nothing.
    first = await _tick(engine, arm_id, price=Decimal("0.95"), settings=settings)
    assert first.action == "hold"
    with factory() as observer:
        assert observer.get(ProtectionArmRow, arm_id).status == "armed"
        assert observer.scalar(select(PaperOrderRow).where(PaperOrderRow.side == "sell")) is None

    # The daemon restarts. Its schedule, its connections and its in-memory state are gone;
    # only the database survives. The crossed stop still fires.
    second = await _tick(engine, arm_id, price=Decimal("0.85"), settings=settings)
    assert second.action == "trigger"
    assert second.order_id is not None

    # A third process must not fire the same exit again.
    third = await _tick(engine, arm_id, price=Decimal("0.85"), settings=settings)
    assert third.action == "hold"
    assert third.reason == "NOT_ARMED"

    with factory() as observer:
        sells = list(observer.scalars(select(PaperOrderRow).where(PaperOrderRow.side == "sell")))
        fills = list(observer.scalars(select(PaperFillRow).where(PaperFillRow.side == "sell")))
        assert len(sells) == 1, "one order, never a second across the restart"
        assert len(fills) == 1, "one fill"
        assert fills[0].order_id == second.order_id

        rows = list(observer.scalars(select(LedgerEntryRow)).all())
        groups: dict[str, Decimal] = {}
        for row in rows:
            groups[row.group_id] = groups.get(row.group_id, Decimal(0)) + row.usd_value
        assert len(groups) == 3, "genesis, the buy and the exit group"
        assert all(total == 0 for total in groups.values()), "every group balances"

        # The exit moved exactly the held position to cash; nothing was invented. The
        # expected cash is derived from the persisted fills, not assumed.
        balances = {balance.account: balance.amount for balance in replay_balances(rows)}
        all_fills = list(observer.scalars(select(PaperFillRow)))
        expected_cash = Decimal("10000") + sum(
            fill.notional_usd if fill.side == "sell" else -fill.notional_usd for fill in all_fills
        )
        expected_cash -= sum(fill.fee_usd for fill in all_fills)
        from ezchain_core.ledger import cash_account, position_account

        assert balances[cash_account()] == expected_cash
        assert balances[position_account(CHAIN, TOKEN)] == Decimal("0")
