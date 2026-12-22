# SPDX-License-Identifier: AGPL-3.0-or-later
"""A paper order must not block the event loop while waiting on the database."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from ezchain_adapters import QuoteRouter
from ezchain_api import models
from ezchain_api.config import Settings, get_settings
from ezchain_api.db import Base
from ezchain_api.deps import (
    get_dexscreener,
    get_order_scheduler,
    get_quote_router,
    get_session,
    get_session_factory,
)
from ezchain_api.routers import paper as paper_router
from ezchain_api.routers import system as system_router
from ezchain_core.types import PairInfo, SourceRef, TokenSnapshot

CHAIN = "blast"
TOKEN = "0x0000000000000000000000000000000000000abc"


class FakeVenue:
    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        return TokenSnapshot(
            safety={"status": "verified", "reason": "TEST_ONLY"},
            chain=chain,
            address=address,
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
                    "0xpair",
                    "uniswap",
                    "USDC",
                    Decimal("2"),
                    Decimal("500000"),
                    Decimal("1000000"),
                    None,
                ),
            ),
            source=SourceRef("dexscreener", None, datetime.now(UTC)),
            pair_created_at=datetime(2020, 1, 1, tzinfo=UTC),
        )


def _payload(key: str = "loop-free-1") -> dict[str, str]:
    return {
        "chain": CHAIN,
        "token_address": TOKEN,
        "side": "buy",
        "amount_usd": "25",
        "idempotency_key": key,
    }


def _app(db_path: Path, venue: FakeVenue, **overrides: Any) -> tuple[FastAPI, sessionmaker]:
    """The paper and system routers over a file database, with the API's own pragmas."""
    engine = create_engine(
        f"sqlite+pysqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_connection: Any, _record: object) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=30000")
        finally:
            cursor.close()

    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    settings = Settings(
        environment="test",
        data_mode="fixture",
        database_url=f"sqlite+pysqlite:///{db_path}",
        auto_create_schema=False,
        **overrides,
    )
    router = QuoteRouter(providers=[], dexscreener=venue)  # type: ignore[arg-type]

    app = FastAPI()
    app.include_router(system_router.router)
    app.include_router(paper_router.router)

    def _yield_session():
        with maker() as session:
            yield session

    app.dependency_overrides[get_session] = _yield_session
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_dexscreener] = lambda: venue
    app.dependency_overrides[get_quote_router] = lambda: router
    app.dependency_overrides[get_session_factory] = lambda: maker
    app.dependency_overrides[get_order_scheduler] = lambda: lambda coro: coro.close()
    return app, maker


def _assert_one_balanced_fill(maker: sessionmaker) -> None:
    with maker() as session:
        orders = list(session.scalars(select(models.PaperOrderRow)).all())
        fills = list(session.scalars(select(models.PaperFillRow)).all())
        ledger = list(session.scalars(select(models.LedgerEntryRow)).all())
    assert [order.status for order in orders] == ["filled"]
    assert len(fills) == 1
    groups: dict[str, Decimal] = {}
    for row in ledger:
        groups[row.group_id] = groups.get(row.group_id, Decimal(0)) + Decimal(str(row.usd_value))
    assert orders[0].id in groups
    assert all(total == 0 for total in groups.values()), groups


async def _health_seconds(client: httpx.AsyncClient) -> float:
    started = time.monotonic()
    assert (await client.get("/health")).status_code == 200
    return time.monotonic() - started


class LockingVenue(FakeVenue):
    """Takes SQLite's write lock while the order waits on the market.

    The order is claimed by then, so what waits for the lock is the fill itself.
    """

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self.locker: sqlite3.Connection | None = None
        self.locked = asyncio.Event()

    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        if self.locker is None:
            self.locker = sqlite3.connect(self._db_path)
            self.locker.execute("BEGIN IMMEDIATE")
            self.locked.set()
        return await super().get_token(chain, address, max_age_seconds=max_age_seconds)

    def release(self) -> None:
        assert self.locker is not None
        self.locker.rollback()
        self.locker.close()


@pytest.mark.anyio
async def test_a_claim_waiting_for_the_write_lock_leaves_the_loop_free(tmp_path: Path) -> None:
    app, maker = _app(tmp_path / "claim.db", FakeVenue())
    locker = sqlite3.connect(tmp_path / "claim.db")
    locker.execute("BEGIN IMMEDIATE")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        order = asyncio.create_task(client.post("/api/v1/paper/orders", json=_payload()))
        await asyncio.sleep(0.5)
        assert not order.done(), "the order should be waiting for the write lock"
        assert await _health_seconds(client) < 1.0
        locker.rollback()
        locker.close()
        response = await asyncio.wait_for(order, timeout=30)
    assert response.status_code == 201
    assert response.json()["status"] == "filled"
    _assert_one_balanced_fill(maker)


@pytest.mark.anyio
async def test_a_fill_waiting_for_the_write_lock_leaves_the_loop_free(tmp_path: Path) -> None:
    venue = LockingVenue(tmp_path / "fill.db")
    app, maker = _app(tmp_path / "fill.db", venue)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        order = asyncio.create_task(client.post("/api/v1/paper/orders", json=_payload()))
        await asyncio.wait_for(venue.locked.wait(), timeout=30)
        await asyncio.sleep(0.5)
        assert not order.done(), "the fill should be waiting for the write lock"
        assert await _health_seconds(client) < 1.0
        venue.release()
        response = await asyncio.wait_for(order, timeout=30)
    assert response.status_code == 201
    assert response.json()["status"] == "filled"
    _assert_one_balanced_fill(maker)


@pytest.mark.anyio
async def test_a_budget_that_ends_during_the_fill_returns_the_fill_once(tmp_path: Path) -> None:
    """The cancellation waits for the write, so no second thread touches its session."""
    venue = LockingVenue(tmp_path / "budget.db")
    app, maker = _app(tmp_path / "budget.db", venue, order_response_budget_seconds=2.0)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        order = asyncio.create_task(client.post("/api/v1/paper/orders", json=_payload()))
        await asyncio.wait_for(venue.locked.wait(), timeout=30)
        await asyncio.sleep(3.0)
        assert not order.done(), "the budget has ended but the fill still holds the session"
        venue.release()
        response = await asyncio.wait_for(order, timeout=30)
        replay = await client.post("/api/v1/paper/orders", json=_payload())
    # Finished, not still pending: the answer is the fill, and a retry names the same order.
    assert response.status_code == 201
    assert response.json()["status"] == "filled"
    assert replay.status_code == 200
    assert replay.json()["id"] == response.json()["id"]
    _assert_one_balanced_fill(maker)
