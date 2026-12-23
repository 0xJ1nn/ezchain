# SPDX-License-Identifier: AGPL-3.0-or-later
"""Paper and live must agree on decisions and never share a number.

The same scenarios run through the paper order service and through the live pipeline on a
chain in memory. Nothing here contacts a venue or reads a real key.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from tests.executor.solana_chain import TOKEN as LIVE_TOKEN
from tests.executor.test_solana_live_path import OWNER, rig
from tests.executor.test_solana_live_path import snapshot as live_snapshot

from ezchain_api.actor import ACTOR_AGENT, OrderActor
from ezchain_api.config import Settings
from ezchain_api.db import Base
from ezchain_api.mode import mode_status
from ezchain_api.services import paper
from ezchain_api.services.ledger_read import ledger_rows
from ezchain_api.services.system_flags import set_kill_switch
from ezchain_core import (
    Intent,
    OrderRequest,
    PairInfo,
    Quote,
    RiskDecision,
    RiskLimits,
    SourceRef,
    TokenSnapshot,
    utcnow,
)
from ezchain_core.ledger import BOOK_PAPER
from ezchain_executor import ExecutionPipeline, FakeVenue, MemoryJournal
from ezchain_executor.kill_switch import KillSwitch

CHAIN = "solana"
TOKEN = "Mint1111111111111111111111111111111111111111"


def test_paper_mode_reports_no_live_availability() -> None:
    settings = Settings(environment="test", execution_mode="paper", build_hash="bench-paper")
    assert mode_status(settings)["execution"] == "paper"
    assert mode_status(settings)["live_available"] is False


def snapshot() -> TokenSnapshot:
    observed = utcnow()
    return TokenSnapshot(
        safety={"status": "verified", "reason": "TEST_ONLY"},
        chain=CHAIN,
        address=TOKEN,
        symbol="TEST",
        name="Test",
        price_usd=Decimal("2"),
        liquidity_usd=Decimal("500000"),
        volume_24h_usd=Decimal("1000000"),
        price_change_m5=Decimal("0"),
        price_change_h1=Decimal("1"),
        price_change_h6=Decimal("0"),
        price_change_h24=Decimal("0"),
        pairs=(
            PairInfo(
                pair_address="pair-1",
                dex="raydium",
                quote_token="USDC",
                price_usd=Decimal("2"),
                liquidity_usd=Decimal("500000"),
                volume_24h_usd=Decimal("1000000"),
                url=None,
            ),
        ),
        source=SourceRef("dexscreener", None, observed),
        stale=False,
        pair_created_at=observed - timedelta(days=1),
    )


@pytest.mark.asyncio
async def test_an_armed_kill_switch_refuses_before_a_venue_sees_the_order() -> None:
    venue = FakeVenue()
    journal = MemoryJournal()
    pipe = ExecutionPipeline(
        venue=venue,
        sink=journal,
        limits=RiskLimits(
            max_order_usd=Decimal("1000"),
            max_position_usd=Decimal("2500"),
            max_open_positions=10,
            max_daily_loss_usd=Decimal("500"),
            max_quote_age_seconds=60,
            min_liquidity_usd=Decimal("10000"),
            paper_mark_max_order_usd=Decimal("250"),
            min_pair_age_minutes=10,
            max_price_impact_pct=Decimal("0.5"),
        ),
        kill_switch=KillSwitch(read=lambda: True),
    )
    intent = Intent(
        side="buy",
        amount_usd=Decimal("100"),
        chain=CHAIN,
        token_address=TOKEN,
        idempotency_key="kill-bench",
    )

    result = await pipe.run(intent, snapshot=snapshot())

    assert result.reason == "KILL_SWITCH_ACTIVE"
    assert venue.quote_calls == 0
    assert venue.submit_calls == 0
    assert journal.groups == ()


def test_paper_and_live_numbers_never_mix() -> None:
    """The two books of one ledger: a read of one never sees the other's rows.

    The live writer and the paper writer put rows in the same table, partitioned by
    ``book`` (ADR-0056). Every read model is checked through the one read helper, with
    both books seeded with the same account name and different amounts.
    """
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    import ezchain_api.models  # noqa: F401  (register tables on Base.metadata)
    from ezchain_api.db import Base
    from ezchain_api.models import LedgerEntryRow
    from ezchain_api.services.ledger_read import ledger_rows
    from ezchain_core.ledger import BOOK_LIVE, BOOK_PAPER, LedgerEntry

    engine = create_engine("sqlite+pysqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def _foreign_keys(dbapi_connection, _record) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        for book, amount in ((BOOK_PAPER, Decimal("100")), (BOOK_LIVE, Decimal("7"))):
            entry = LedgerEntry("acct:shared", "USD", amount, amount, "seed", book=book)
            row = entry.to_row(f"group-{book}")
            session.add(LedgerEntryRow(**row))
        session.commit()

        paper = ledger_rows(session, BOOK_PAPER)
        live = ledger_rows(session, BOOK_LIVE)

        assert [row.usd_value for row in paper] == [Decimal("100")]
        assert [row.usd_value for row in live] == [Decimal("7")]
        # The account name is the same in both books: the book is the partition, not a prefix.
        assert {row.account for row in paper} == {row.account for row in live} == {"acct:shared"}
        with pytest.raises(ValueError):
            ledger_rows(session, "nonsense")
    engine.dispose()


class StubMarket:
    """One market for both books: the same snapshot and, for paper, the same price."""

    def __init__(self, token: TokenSnapshot) -> None:
        self.token = token

    async def get_token(self, chain: str, address: str, **_: Any) -> TokenSnapshot:
        return self.token

    async def quote(
        self,
        *,
        chain: str,
        token_address: str,
        side: str,
        amount_usd: Decimal,
        quantity: Decimal | None,
    ) -> Quote:
        price = Decimal("2")
        amount_in = amount_usd if side == "buy" else (quantity or Decimal(0))
        return Quote(
            chain=chain,
            token_in="USD" if side == "buy" else token_address,
            token_out=token_address if side == "buy" else "USD",
            side=side,  # type: ignore[arg-type]
            amount_in=amount_in,
            amount_out=amount_in / price if side == "buy" else amount_in * price,
            price=price,
            price_impact_pct=Decimal(0),
            fee_usd=Decimal(0),
            kind="aggregator",
            route="stub",
            source=SourceRef("stub", None, utcnow()),
        )


def thin(token: TokenSnapshot) -> TokenSnapshot:
    return replace(token, liquidity_usd=Decimal("10"))


def unpriced_liquidity(token: TokenSnapshot) -> TokenSnapshot:
    return replace(token, liquidity_usd=None)


def newborn(token: TokenSnapshot) -> TokenSnapshot:
    return replace(token, pair_created_at=utcnow())


def same(token: TokenSnapshot) -> TokenSnapshot:
    return token


# The two switch refusals were named apart before the paths were joined, and both names
# are part of a published contract.
SAME_REFUSAL = {"KILL_SWITCH_ARMED": "KILL_SWITCH_ACTIVE"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("market", "side", "armed", "verdict"),
    [
        (same, "buy", False, "filled"),
        (thin, "buy", False, "refused"),
        (unpriced_liquidity, "buy", False, "refused"),
        (newborn, "buy", False, "refused"),
        (same, "buy", True, "refused"),
        (same, "sell", False, "refused"),
    ],
)
async def test_the_same_scenario_gives_the_same_decision_in_paper_and_live(
    tmp_path: Path,
    paper_session: Session,
    market: Callable[[TokenSnapshot], TokenSnapshot],
    side: Literal["buy", "sell"],
    armed: bool,
    verdict: str,
) -> None:
    """One order, one market, both books: the same verdict for the same reason.

    The live side is the real live pipeline and venue on a chain in memory. The paper side
    is the order service. The order is an agent's that a person approved, because a
    person's own paper limits are warnings and live has no such exception.
    """
    settings = Settings(environment="test")
    token = market(live_snapshot())
    set_kill_switch(paper_session, active=armed, reason="parity")
    limits = paper.limits_from_settings(settings)

    live = rig(tmp_path)
    live.pipeline.limits = limits
    live.pipeline.kill_switch = KillSwitch(read=lambda: armed)
    amount = Decimal(100) if side == "buy" else Decimal(20)
    live_result = await live.pipeline.run(
        Intent(
            side=side,
            amount_usd=amount,
            chain="solana",
            token_address=LIVE_TOKEN,
            idempotency_key="parity-1",
            quantity=Decimal(10) if side == "sell" else None,
            actor=OWNER,
        ),
        snapshot=token,
        equity_usd=settings.paper_starting_cash_usd,
    )

    source = StubMarket(token)
    row = await paper.place_order(
        paper_session,
        OrderRequest(
            chain="solana",
            token_address=LIVE_TOKEN,
            side=side,
            amount_usd=amount,
            idempotency_key="parity-1",
            quantity=Decimal(10) if side == "sell" else None,
        ),
        settings,
        source,  # type: ignore[arg-type]
        source,  # type: ignore[arg-type]
        actor=OrderActor(ACTOR_AGENT, "key-1", owner=OWNER),
        approved=True,
    )

    assert ("filled" if live_result.status == "filled" else "refused") == verdict
    assert ("filled" if row.status == "filled" else "refused") == verdict
    if verdict == "refused":
        assert SAME_REFUSAL.get(str(row.reason), row.reason) == live_result.reason
        assert live.transport.payloads == []
        return
    # A fill books the same position at the same cost; only the book and the fee differ.
    fill = live_result.fill
    booked = ledger_rows(paper_session, BOOK_PAPER)
    position = [entry for entry in booked if entry.account.startswith("position:")]
    assert [(leg.amount, leg.usd_value) for leg in position] == [(fill.quantity, fill.notional_usd)]
    live_legs = [
        (entry.account, entry.amount, entry.usd_value)
        for entry in live.journal.entries
        if entry.account.startswith("position:")
    ]
    assert live_legs == [(leg.account, leg.amount, leg.usd_value) for leg in position]


@pytest.fixture()
def paper_session(tmp_path: Path) -> Iterator[Session]:
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'paper.db'}", connect_args={"check_same_thread": False}
    )
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine, expire_on_commit=False)() as session:
        yield session
    engine.dispose()


def test_only_paper_may_bring_its_own_risk_gate() -> None:
    def lenient(**_: Any) -> RiskDecision:
        return RiskDecision(allowed=True, reasons=())

    with pytest.raises(ValueError, match="risk gate"):
        ExecutionPipeline(venue=FakeVenue(), sink=MemoryJournal(), mode="testnet", risk=lenient)


def test_reconciliation_stays_green_across_a_restart() -> None:
    pytest.skip(
        "on-chain balance reconciliation and the reconciler boot hook are not built; "
        "LIVE-TRADE owns the adapter and AUDIT owns the claim"
    )
