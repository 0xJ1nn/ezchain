# SPDX-License-Identifier: AGPL-3.0-or-later
"""A paper order must not block the event loop while waiting on the database."""

from __future__ import annotations

import asyncio
import sqlite3
import time
from datetime import UTC, datetime
from decimal import Decimal

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

import ezchain_api.models  # noqa: F401
from ezchain_adapters import QuoteRouter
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


@pytest.mark.anyio
async def test_order_waiting_for_db_lock_does_not_block_health(tmp_path) -> None:
    db_path = tmp_path / "paper-loop.db"
    engine = create_engine(
        f"sqlite+pysqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_connection: object, _record: object) -> None:
        cursor = dbapi_connection.cursor()  # type: ignore[attr-defined]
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
    )
    venue = FakeVenue()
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
    app.dependency_overrides[get_session_factory] = lambda: lambda: maker()
    app.dependency_overrides[get_order_scheduler] = lambda: lambda coro: coro.close()

    locker = sqlite3.connect(str(db_path))
    locker.execute("BEGIN IMMEDIATE")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        order_task = asyncio.create_task(client.post("/api/v1/paper/orders", json=_payload()))
        for _ in range(50):
            await asyncio.sleep(0.05)
            if order_task.done():
                break
        assert not order_task.done(), "order should be waiting for the write lock"

        started = time.monotonic()
        health = await client.get("/health")
        elapsed = time.monotonic() - started

        assert health.status_code == 200
        assert elapsed < 1.0, f"health took {elapsed:.2f}s while order waited for lock"

        locker.rollback()
        locker.close()

        response = await asyncio.wait_for(order_task, timeout=5)
        assert response.status_code in {200, 201}
        body = response.json()
        assert body["status"] == "filled"

    with maker() as session:
        orders = list(session.scalars(select(ezchain_api.models.PaperOrderRow)).all())
        fills = list(session.scalars(select(ezchain_api.models.PaperFillRow)).all())
        ledger = list(session.scalars(select(ezchain_api.models.LedgerEntryRow)).all())
        assert len(orders) == 1
        assert len(fills) == 1
        groups: dict[str, Decimal] = {}
        for row in ledger:
            groups.setdefault(row.group_id, Decimal("0"))
            groups[row.group_id] += Decimal(str(row.usd_value))
        for group_id, total in groups.items():
            assert total == Decimal("0"), f"ledger group {group_id} is not balanced: {total}"

    engine.dispose()
