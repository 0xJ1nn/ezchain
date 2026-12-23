# SPDX-License-Identifier: AGPL-3.0-or-later
"""An evaluator waiting for the database's write lock must not hold the event loop."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from collections.abc import Awaitable, Iterator
from pathlib import Path
from typing import Any

import pytest
from helpers import CHAIN, TOKEN, make_snapshot
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from test_protection import add_arm, add_position

from ezchain_api.db import Base, _engine_for
from ezchain_api.models import ProtectionArmRow, StrategyRow, StrategyRunRow
from ezchain_core.types import OrderRequest, TokenSnapshot
from ezchain_engine import evaluate_arm_row, evaluate_strategy

HELD_SECONDS = 0.6


class LockingSource:
    """Takes the write lock while the evaluator waits on the market.

    The evaluator has read its row by then, so what waits for the lock is its own write.
    """

    def __init__(self, path: Path, price: str) -> None:
        self._path = path
        self._price = price
        self.locker: sqlite3.Connection | None = None

    async def get_token(self, *_: Any, **__: Any) -> TokenSnapshot:
        self.locker = sqlite3.connect(self._path, isolation_level=None)
        self.locker.execute("BEGIN IMMEDIATE")
        return make_snapshot(price=self._price)

    def release(self) -> None:
        assert self.locker is not None
        self.locker.execute("ROLLBACK")
        self.locker.close()


class Executor:
    active = False

    async def place_order(self, request: OrderRequest) -> str:
        return "ord-1"


@pytest.fixture
def path(tmp_path: Path) -> Path:
    return tmp_path / "engine.db"


@pytest.fixture
def session_factory(path: Path) -> Iterator[sessionmaker[Session]]:
    engine = _engine_for(f"sqlite+pysqlite:///{path}")
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, expire_on_commit=False, future=True)
    engine.dispose()


async def longest_stall(work: Awaitable[Any], source: LockingSource) -> tuple[float, Any]:
    """Run ``work`` against a held lock and return the loop's longest silence."""
    task = asyncio.ensure_future(work)
    worst, last, started = 0.0, time.monotonic(), time.monotonic()
    while time.monotonic() - started < HELD_SECONDS:
        await asyncio.sleep(0.01)
        now = time.monotonic()
        worst, last = max(worst, now - last), now
    assert source.locker is not None, "the evaluator never reached the market read"
    assert not task.done(), "the evaluator should be waiting for the write lock"
    source.release()
    return worst, await asyncio.wait_for(task, timeout=10)


@pytest.mark.parametrize(
    ("price", "action", "status"), [("1.0", "hold", "armed"), ("0.5", "trigger", "triggered")]
)
async def test_a_stop_waiting_for_the_lock_leaves_the_loop_free(
    session_factory: sessionmaker[Session], path: Path, price: str, action: str, status: str
) -> None:
    add_position(session_factory)
    arm_id = add_arm(session_factory, params={"price_usd": "0.90"})
    source = LockingSource(path, price)
    with session_factory() as session:
        row = session.get(ProtectionArmRow, arm_id)
        assert row is not None
        stall, result = await longest_stall(
            evaluate_arm_row(session, row, source, Executor()), source
        )
    assert stall < HELD_SECONDS / 2
    assert result.action == action
    with session_factory() as session:
        stored = session.get(ProtectionArmRow, arm_id)
        assert stored is not None and stored.status == status


async def test_a_strategy_waiting_for_the_lock_leaves_the_loop_free(
    session_factory: sessionmaker[Session], path: Path
) -> None:
    with session_factory() as session:
        session.add(
            StrategyRow(
                name="t",
                chain=CHAIN,
                token_address=TOKEN,
                token_symbol="TEST",
                kind="momentum",
                params={},
                status="active",
            )
        )
        session.commit()
        strategy = session.scalars(select(StrategyRow)).one()
        source = LockingSource(path, "1")
        stall, result = await longest_stall(
            evaluate_strategy(session, strategy, source, Executor()), source
        )
    assert stall < HELD_SECONDS / 2
    with session_factory() as session:
        runs = list(session.scalars(select(StrategyRunRow)).all())
    assert [run.id for run in runs] == [result.run_id]
