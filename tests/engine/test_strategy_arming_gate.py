# SPDX-License-Identifier: AGPL-3.0-or-later
"""The arming gate: an active strategy orders only inside the person's approval."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from helpers import CHAIN, TOKEN, make_snapshot
from sqlalchemy.orm import Session, sessionmaker

from ezchain_api.models import LedgerEntryRow, StrategyArmingRow, StrategyRow, StrategyRunRow
from ezchain_core.ledger import position_account, realized_account
from ezchain_core.types import OrderRequest, TokenSnapshot
from ezchain_engine import StrategyScheduler, evaluate_strategy
from ezchain_engine.arming import open_positions

NOW = datetime(2026, 11, 14, 9, 0, tzinfo=UTC)


class FakeSource:
    def __init__(self, snapshot: TokenSnapshot | None = None) -> None:
        self.snapshot = snapshot or make_snapshot()

    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        return self.snapshot


class FakeExecutor:
    def __init__(self) -> None:
        self.requests: list[OrderRequest] = []

    async def place_order(self, request: OrderRequest) -> str:
        self.requests.append(request)
        return "order-1"


async def _run(
    session_factory: sessionmaker[Session],
    strategy_id: str,
    source: FakeSource,
    executor: FakeExecutor,
    *,
    now: datetime = NOW,
    force: bool = False,
) -> Any:
    with session_factory() as session:
        strategy = session.get(StrategyRow, strategy_id)
        assert strategy is not None
        return await evaluate_strategy(session, strategy, source, executor, now=now, force=force)


def _set_arming(
    session_factory: sessionmaker[Session],
    strategy_id: str,
    **overrides: Any,
) -> None:
    with session_factory() as session:
        arming = session.get(StrategyArmingRow, strategy_id)
        assert arming is not None
        for key, value in overrides.items():
            setattr(arming, key, value)
        session.commit()


def _position(
    session_factory: sessionmaker[Session],
    strategy_id: str,
    *,
    quantity: str = "10",
    cost: str = "20",
    chain: str = CHAIN,
    token: str = TOKEN,
    book: str = "paper",
    entry_id: str = "leg-position",
    seq: int = 1,
) -> None:
    with session_factory() as session:
        session.add(
            LedgerEntryRow(
                id=entry_id,
                seq=seq,
                group_id=f"group-{seq}",
                account=position_account(chain, token),
                asset="TEST",
                amount=Decimal(quantity),
                usd_value=Decimal(cost),
                kind="fill",
                book=book,
                actor_kind="strategy",
                actor_id=strategy_id,
                created_at=NOW,
            )
        )
        session.commit()


def _realized(
    session_factory: sessionmaker[Session],
    strategy_id: str,
    *,
    usd_value: str,
) -> None:
    with session_factory() as session:
        session.add(
            LedgerEntryRow(
                id="leg-realized",
                seq=2,
                group_id="group-2",
                account=realized_account(),
                asset="USD",
                amount=Decimal(usd_value),
                usd_value=Decimal(usd_value),
                kind="pnl",
                actor_kind="strategy",
                actor_id=strategy_id,
                created_at=NOW,
            )
        )
        session.commit()


async def test_an_active_strategy_without_arming_places_no_order(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    strategy_id = add_strategy(armed=False)
    executor = FakeExecutor()

    result = await _run(session_factory, strategy_id, FakeSource(), executor)

    assert result.action == "hold"
    assert result.reason == "ARMING_REQUIRED"
    assert executor.requests == []


async def test_a_strategy_edited_after_arming_is_stale(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    strategy_id = add_strategy()
    with session_factory() as session:
        strategy = session.get(StrategyRow, strategy_id)
        strategy.params = {**strategy.params, "order_usd": "25"}
        session.commit()
    executor = FakeExecutor()

    result = await _run(session_factory, strategy_id, FakeSource(), executor)

    assert result.reason == "ARMING_STALE"
    assert executor.requests == []


async def test_the_notional_cap_refuses_a_buy(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    strategy_id = add_strategy()
    _set_arming(session_factory, strategy_id, notional_cap_usd=Decimal("50"))
    executor = FakeExecutor()

    result = await _run(session_factory, strategy_id, FakeSource(), executor)

    assert result.reason == "POSITION_LIMIT"
    assert result.inputs["attempted_action"] == "buy"
    assert executor.requests == []


async def test_the_notional_cap_never_blocks_an_exit(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    strategy_id = add_strategy()
    _position(session_factory, strategy_id)
    _set_arming(session_factory, strategy_id, notional_cap_usd=Decimal("1"))
    executor = FakeExecutor()

    result = await _run(
        session_factory, strategy_id, FakeSource(make_snapshot(change_h1="-6")), executor
    )

    assert result.action == "sell"
    assert len(executor.requests) == 1


async def test_an_unarmed_strategy_can_still_exit(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    strategy_id = add_strategy(armed=False)
    _position(session_factory, strategy_id)
    executor = FakeExecutor()

    result = await _run(
        session_factory, strategy_id, FakeSource(make_snapshot(change_h1="-6")), executor
    )

    assert result.action == "sell"
    assert len(executor.requests) == 1


async def test_the_daily_loss_limit_refuses_a_buy(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    strategy_id = add_strategy()
    # A realized loss of 15 today is stored as the positive PnL leg it negates.
    _realized(session_factory, strategy_id, usd_value="15")
    _set_arming(session_factory, strategy_id, daily_loss_limit_usd=Decimal("10"))
    executor = FakeExecutor()

    result = await _run(session_factory, strategy_id, FakeSource(), executor, now=NOW)

    assert result.reason == "DAILY_LOSS_LIMIT"
    assert result.inputs["daily_realized_pnl_usd"] == "-15"
    assert executor.requests == []


async def test_max_positions_refuses_another_entry(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    holder = add_strategy(chain="blast", token_address="0x0000000000000000000000000000000000000abc")
    _position(
        session_factory,
        holder,
        chain="blast",
        token="0x0000000000000000000000000000000000000abc",
    )
    with session_factory() as session:
        # A held position counts against the limit even when no entry is attempted.
        assert open_positions(session, holder) == 1

    fresh_id = add_strategy()
    _set_arming(session_factory, fresh_id, max_positions=0)
    executor = FakeExecutor()

    result = await _run(session_factory, fresh_id, FakeSource(), executor)

    assert result.reason == "MAX_OPEN_POSITIONS"
    assert result.inputs["open_positions"] == 0
    assert executor.requests == []


async def test_open_positions_reads_only_the_runs_book(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    """The paper and live books share account names, so a replay must name its book.

    A paper entry on the same position account must not count as a live position (or
    the reverse): that would size a live run from a number the live ledger does not hold.
    """
    strategy_id = add_strategy()
    _position(session_factory, strategy_id, book="paper", entry_id="leg-paper", seq=1)
    _position(session_factory, strategy_id, book="live", entry_id="leg-live-buy", seq=2)
    _position(
        session_factory,
        strategy_id,
        quantity="-10",
        cost="-20",
        book="live",
        entry_id="leg-live-sell",
        seq=3,
    )

    with session_factory() as session:
        # The live book's lot was bought and sold; only the paper book still holds one.
        # A replay that ignores the book sees paper + live = 10 and counts a live
        # position the live ledger does not hold.
        assert open_positions(session, strategy_id, mode="paper") == 1
        assert open_positions(session, strategy_id, mode="live") == 0


async def test_confirm_mode_is_refused_explicitly_not_held_silently(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    strategy_id = add_strategy()
    _set_arming(session_factory, strategy_id, approval_mode="confirm")
    executor = FakeExecutor()

    result = await _run(session_factory, strategy_id, FakeSource(), executor)

    # No approval row is ever created for a confirm hold, so reporting "awaiting
    # approval" would be a dead end nobody can resolve. The gate names the real state.
    assert result.reason == "APPROVAL_MODE_UNSUPPORTED"
    assert executor.requests == []


async def test_a_forced_run_still_passes_the_arming_gate(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    strategy_id = add_strategy(armed=False)
    executor = FakeExecutor()

    result = await _run(session_factory, strategy_id, FakeSource(), executor, force=True)

    assert result.action == "hold"
    assert result.reason == "ARMING_REQUIRED"
    assert executor.requests == []


async def test_a_forced_run_inside_the_limits_still_orders(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    strategy_id = add_strategy(status="paused", armed=True)
    executor = FakeExecutor()

    result = await _run(session_factory, strategy_id, FakeSource(), executor, force=True)

    assert result.action == "buy"
    assert len(executor.requests) == 1


async def test_a_new_paused_strategy_produces_no_order_on_the_next_tick(
    session_factory: sessionmaker[Session], add_strategy: Any
) -> None:
    strategy_id = add_strategy(status="paused", armed=False)
    executor = FakeExecutor()
    scheduler = StrategyScheduler(
        session_factory,
        FakeSource(),  # type: ignore[arg-type]
        executor,  # type: ignore[arg-type]
        interval_seconds=1,
        now=lambda: NOW,
    )

    await scheduler.run_once()

    assert executor.requests == []
    with session_factory() as session:
        runs = session.query(StrategyRunRow).filter(StrategyRunRow.strategy_id == strategy_id).all()
    assert runs == []
