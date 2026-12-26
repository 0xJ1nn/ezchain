# SPDX-License-Identifier: AGPL-3.0-or-later
"""More requests at once than pooled connections must queue, never deadlock."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from ezchain_adapters import CHAINS
from ezchain_api import db, deps
from ezchain_api.offload import on_worker, provider_wait
from ezchain_api.routers import discovery, markets
from ezchain_core import SourceRef, utcnow

POOL = 13  # one more than the requests that may hold a session at once
REQUESTS = 80  # twice the server's 40 worker threads, so every thread can be waiting


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[FastAPI]:
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'burst.db'}",
        connect_args={"check_same_thread": False},
        pool_size=POOL,
        max_overflow=0,
        pool_timeout=3,
    )
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(deps, "session_factory", lambda: factory)
    app = FastAPI()

    def query(session: Session) -> int:
        return int(session.execute(text("select 1")).scalar_one())

    @app.get("/sync")
    def sync_read(session: Session = Depends(deps.get_session)) -> int:
        return query(session)

    @app.get("/async")
    async def async_read(session: Session = Depends(deps.get_session)) -> int:
        # The second query needs a worker thread while the first one's connection is held.
        await on_worker(query, session)
        return await on_worker(query, session)

    yield app
    engine.dispose()


async def _burst(app: FastAPI, *paths: str) -> list[int]:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        calls = [client.get(paths[index % len(paths)]) for index in range(REQUESTS)]
        return [reply.status_code for reply in await asyncio.gather(*calls)]


@pytest.mark.parametrize("paths", [("/sync",), ("/async",), ("/sync", "/async")])
async def test_a_burst_of_reads_never_waits_out_the_pool(
    app: FastAPI, paths: tuple[str, ...]
) -> None:
    assert await _burst(app, *paths) == [200] * REQUESTS


async def test_provider_waits_do_not_block_other_requests(app: FastAPI) -> None:
    """Many requests waiting on a slow provider leave the slots to everyone else."""
    release = asyncio.Event()
    waiting = 0

    @app.get("/provider")
    async def provider(session: Session = Depends(deps.get_session)) -> int:
        nonlocal waiting
        session.execute(text("select 1"))
        async with provider_wait(session):
            waiting += 1
            await release.wait()
        return 1

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        slow = [asyncio.create_task(client.get("/provider")) for _ in range(REQUESTS)]
        while waiting < REQUESTS:
            await asyncio.sleep(0.01)
        reply = await asyncio.wait_for(client.get("/sync"), timeout=2)
        release.set()
        assert reply.status_code == 200
        assert {done.status_code for done in await asyncio.gather(*slow)} == {200}


@pytest.mark.parametrize("path", ["/api/v1/markets", "/api/v1/discovery/new-pairs"])
async def test_market_lists_hold_no_slot_while_the_provider_answers(
    app: FastAPI, path: str
) -> None:
    release = asyncio.Event()
    waiting = 0

    class SlowSource:
        async def discover_markets(self, **_: Any) -> tuple[list[Any], SourceRef, None]:
            nonlocal waiting
            waiting += 1
            await release.wait()
            return [], SourceRef("dexscreener", None, utcnow()), None

    app.include_router(markets.router)
    app.include_router(discovery.router)
    app.state.dexscreener = SlowSource()
    chains = [chain.id for chain in CHAINS][: db.REQUEST_SESSIONS + 4]
    assert len(chains) > db.REQUEST_SESSIONS  # each asks for its own list, so none is shared
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        slow = [asyncio.create_task(client.get(path, params={"chain": c})) for c in chains]
        try:
            async with asyncio.timeout(3):
                while waiting < len(chains):
                    await asyncio.sleep(0.01)
                assert (await client.get("/sync")).status_code == 200
        finally:
            release.set()
            replies = await asyncio.gather(*slow)
    assert {reply.status_code for reply in replies} == {200}


@pytest.mark.parametrize("url", ["sqlite://", "sqlite:///:memory:"])
def test_an_in_memory_database_still_starts(url: str) -> None:
    engine = db._engine_for(url)
    with engine.connect() as connection:
        assert connection.execute(text("select 1")).scalar_one() == 1
    engine.dispose()


def test_the_pool_is_larger_than_the_requests_that_may_hold_it() -> None:
    assert db.REQUEST_SESSIONS < db.POOL_SIZE + db.POOL_OVERFLOW
