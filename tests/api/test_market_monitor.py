# SPDX-License-Identifier: AGPL-3.0-or-later
"""Market monitor: observation-driven all-chain scanning, no network.

Every source here is a local fake. The monitor's job is bounded scanning, fail-closed
status and persistence; HTTP adapters are covered by the adapter suite.
"""

from __future__ import annotations

import asyncio
import re
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
import respx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

import ezchain_api.models  # noqa: F401  (register tables on Base.metadata)
from ezchain_adapters import (
    CHAINS,
    ChainCoverage,
    DexScreenerClient,
    UpstreamError,
    get_chain,
)
from ezchain_adapters.dexscreener import BASE, CoverageReason
from ezchain_adapters.ratelimit import TokenBucket
from ezchain_api.config import Settings
from ezchain_api.db import Base
from ezchain_api.deps import get_dexscreener, get_market_monitor, get_session
from ezchain_api.models import LedgerEntryRow, MarketSnapshotRow
from ezchain_api.routers import markets
from ezchain_api.services import market_snapshots
from ezchain_api.services.market_monitor import (
    MarketMonitor,
    build_overview,
    stale_after_seconds,
)
from ezchain_core import MarketRow, SourceRef, TokenSnapshot
from ezchain_core.ledger import BOOKS, position_account

ETH_TOKEN = "0x0000000000000000000000000000000000000abc"
SOL_TOKEN = "So11111111111111111111111111111111111111112"
BASE_TOKEN = "0x4200000000000000000000000000000000000006"


def _reference_quote(chain: str) -> str:
    meta = get_chain(chain)
    if meta is None or meta.quote_asset is None:
        raise ValueError(f"chain has no reference quote asset: {chain}")
    return meta.quote_asset.address


def make_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "environment": "test",
        "data_mode": "fixture",
        "database_url": "sqlite+pysqlite://",
        "market_scan_interval_seconds": 30,
        "market_scan_limit": 50,
    }
    values.update(overrides)
    return Settings(**values)


def make_row(
    *,
    chain: str = "ethereum",
    token: str = ETH_TOKEN,
    symbol: str = "TEST",
    price: str = "2000",
    liquidity: str = "500000",
    observed_at: datetime | None = None,
    dex: str = "uniswap",
    quote_token: str | None = None,
) -> MarketRow:
    observed = observed_at or datetime.now(UTC)
    return MarketRow(
        chain=chain,
        pair_address=f"pair-{chain}-{token}",
        dex=dex,
        base_token=token,
        quote_token=_reference_quote(chain) if quote_token is None else quote_token,
        symbol=symbol,
        name=symbol,
        price_usd=Decimal(price),
        liquidity_usd=Decimal(liquidity),
        volume_24h_usd=Decimal("100000"),
        price_change_m5=Decimal("0"),
        price_change_h1=Decimal("1"),
        price_change_h6=None,
        price_change_h24=None,
        pair_created_at=None,
        url=f"https://dexscreener.com/{chain}/{token}",
        source=SourceRef("dexscreener", "https://dexscreener.com", observed),
    )


class FakeSource:
    """Chain-addressable discovery stand-in with optional coverage metadata.

    By default it returns all-chain coverage, so the monitor must not re-probe chains.
    Set ``coverage_available=False`` to model a source that cannot report which chains it
    attempted; only then may the monitor fall back to one probe per chain.
    """

    def __init__(
        self,
        rows: dict[str, list[MarketRow]] | None = None,
        *,
        coverage_available: bool = True,
    ) -> None:
        self.rows = rows or {}
        self.fail: dict[str, Exception] = {}
        self.error_chains: set[str] = set()
        self.coverage_available = coverage_available
        self.no_seeds_chains: set[str] = set()
        self.timeout_chains: set[str] = set()
        self.calls: list[tuple[str, int]] = []
        self.token_snapshots: dict[tuple[str, str], TokenSnapshot] = {}
        self.token_calls: list[tuple[str, str]] = []

    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        self.token_calls.append((chain, address))
        snapshot = self.token_snapshots.get((chain, address))
        if snapshot is None:
            raise RuntimeError("no token snapshot")
        return snapshot

    def _reason(self, chain_id: str, returned: int) -> CoverageReason:
        if chain_id in self.no_seeds_chains:
            return "no_seeds"
        if chain_id in self.timeout_chains:
            return "timeout"
        if chain_id in self.error_chains:
            return "error"
        return "pairs" if returned else "no_pairs"

    def _coverage(self, chain_id: str, returned: int) -> ChainCoverage:
        reason = self._reason(chain_id, returned)
        # A chain without seeds was never asked, so it requested no addresses.
        return ChainCoverage(chain_id, 0 if reason == "no_seeds" else 1, returned, reason)

    async def discover_markets(
        self,
        *,
        chain: str | None = None,
        query: str | None = None,
        sort: str = "trending",
        limit: int = 50,
    ) -> tuple[list[MarketRow], SourceRef, list[ChainCoverage] | None]:
        key = chain or "all"
        self.calls.append((key, limit))
        failure = self.fail.get(key)
        if failure is not None:
            raise failure
        now = datetime.now(UTC)
        if key == "all":
            rows = [row for chain_rows in self.rows.values() for row in chain_rows]
            coverage = None
            if self.coverage_available:
                coverage = [
                    self._coverage(meta.id, len(self.rows.get(meta.id, []))) for meta in CHAINS
                ]
        else:
            rows = list(self.rows.get(key, []))
            coverage = None
            if self.coverage_available:
                coverage = [self._coverage(key, len(rows))]
        rows.sort(key=lambda row: row.volume_24h_usd or Decimal(0), reverse=True)
        return rows[:limit], SourceRef("dexscreener", "https://dexscreener.com", now), coverage


@pytest.fixture
def session_factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    yield factory
    engine.dispose()


@pytest.fixture
def session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    with session_factory() as db:
        yield db


@pytest.fixture
def settings() -> Settings:
    return make_settings()


def _count(session: Session) -> int:
    return int(session.scalar(select(func.count(MarketSnapshotRow.id))) or 0)


async def test_all_chain_scan_persists_rows_and_probes_only_gaps(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource(
        {
            "ethereum": [make_row()],
            "solana": [make_row(chain="solana", token=SOL_TOKEN, symbol="SOL", price="150")],
            "base": [make_row(chain="base", token=BASE_TOKEN, symbol="WETH", price="2000")],
        }
    )
    monitor = MarketMonitor(session_factory, source, settings)

    result = await monitor.run_once()

    assert result.persisted == 3
    assert _count(session) == 3
    # The all-chain pass already attempted every registered chain: no gap re-probes.
    assert source.calls == [("all", 50)]
    assert result.attempted == tuple(chain.id for chain in CHAINS)

    overview = build_overview(session, monitor, settings)
    by_id = {chain["id"]: chain for chain in overview["chains"]}
    assert len(overview["chains"]) == len(CHAINS)
    assert by_id["ethereum"]["status"] == "ok"
    assert by_id["solana"]["status"] == "ok"
    assert by_id["ethereum"]["rows"] == 1
    # Ethereum's ladder is executable now: the badge names the primary provider.
    assert by_id["ethereum"]["quote_kind"] == "kyberswap"
    assert by_id["solana"]["quote_kind"] == "jupiter"
    assert overview["totals"]["covered"] == 3
    assert overview["totals"]["snapshots"] == 3
    assert overview["totals"]["chains"] == len(CHAINS)


def test_no_row_chain_is_scanning_before_the_first_scan(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    monitor = MarketMonitor(session_factory, FakeSource(), settings)

    overview = build_overview(session, monitor, settings)

    assert {chain["status"] for chain in overview["chains"]} == {"scanning"}
    assert overview["totals"]["covered"] == 0
    assert overview["totals"]["snapshots"] == 0


async def test_chain_without_rows_is_no_data_not_zero(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource({"ethereum": [make_row()]})
    monitor = MarketMonitor(session_factory, source, settings)

    await monitor.run_once()

    overview = build_overview(session, monitor, settings)
    base = next(chain for chain in overview["chains"] if chain["id"] == "base")
    assert base["status"] == "no_data"
    assert base["rows"] == 0
    assert base["last_observed_at"] is None
    assert base["age_seconds"] is None
    assert base["last_attempt_at"] is not None
    assert base["last_error"] is None
    # Coverage said no_pairs; the monitor must not spend a second request on it.
    assert source.calls == [("all", 50)]


async def test_chain_without_seeds_is_not_recorded_as_an_empty_observation(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource({"ethereum": [make_row()]})
    source.no_seeds_chains = {"base"}
    monitor = MarketMonitor(session_factory, source, settings)

    result = await monitor.run_once()

    # No address existed for Base, so nothing was asked and nothing was observed. It must
    # not become no_data (an empty but real observation) or count as a successful scan.
    assert result.persisted == 1
    assert "base" not in result.attempted
    assert "base" not in result.rows_by_chain
    assert source.calls == [("all", 50)]

    overview = build_overview(session, monitor, settings)
    base = next(chain for chain in overview["chains"] if chain["id"] == "base")
    assert base["status"] == "scanning"
    assert base["rows"] == 0
    assert base["last_attempt_at"] is None
    assert base["last_observed_at"] is None


async def test_chain_timeout_is_an_error_not_an_empty_observation(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource({"ethereum": [make_row()]})
    source.timeout_chains = {"base"}
    monitor = MarketMonitor(session_factory, source, settings)

    result = await monitor.run_once()

    # Base was asked and timed out. Its zero rows are a missing observation, not a feed
    # that answered with nothing.
    assert result.persisted == 1
    assert "base" in result.attempted
    assert result.rows_by_chain["base"] == 0
    assert result.errors["base"] == "all-chain probe timed out"
    assert source.calls == [("all", 50)]

    overview = build_overview(session, monitor, settings)
    base = next(chain for chain in overview["chains"] if chain["id"] == "base")
    assert base["status"] == "error"
    assert base["rows"] == 0
    assert base["last_error"] == "all-chain probe timed out"


async def test_all_chain_timeout_is_not_a_successful_empty_scan(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource({})
    source.timeout_chains = {chain.id for chain in CHAINS}
    monitor = MarketMonitor(session_factory, source, settings)

    # Every chain timed out: nothing was observed, so this must fail rather than return an
    # empty successful scan.
    with pytest.raises(UpstreamError, match="market discovery failed for all providers"):
        await monitor.run_once()


async def test_coverage_unavailable_falls_back_to_one_probe_per_chain(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource(
        {
            "ethereum": [make_row()],
            "base": [make_row(chain="base", token=BASE_TOKEN, symbol="WETH")],
        },
        coverage_available=False,
    )
    monitor = MarketMonitor(session_factory, source, settings)

    result = await monitor.run_once()

    assert source.calls[0] == ("all", 50)
    assert len(source.calls) == 1 + len(CHAINS)
    assert result.rows_by_chain["base"] == 1
    overview = build_overview(session, monitor, settings)
    base = next(chain for chain in overview["chains"] if chain["id"] == "base")
    assert base["status"] == "ok"
    assert base["rows"] == 1


async def test_open_positions_get_a_fresh_mark(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    session.add(
        LedgerEntryRow(
            group_id="position-seed",
            account=position_account("base", BASE_TOKEN),
            asset=BASE_TOKEN,
            amount=Decimal("2"),
            usd_value=Decimal("4000"),
            kind="buy",
            created_at=datetime.now(UTC),
        )
    )
    session.commit()
    source = FakeSource({"base": [make_row(chain="base", token=BASE_TOKEN, symbol="WETH")]})
    source.token_snapshots[("base", BASE_TOKEN)] = TokenSnapshot(
        safety={"status": "verified", "reason": "TEST_ONLY"},
        chain="base",
        address=BASE_TOKEN,
        symbol="WETH",
        name="Wrapped Ether",
        price_usd=Decimal("2500"),
        liquidity_usd=Decimal("1000000"),
        volume_24h_usd=Decimal("500000"),
        price_change_m5=None,
        price_change_h1=None,
        price_change_h6=None,
        price_change_h24=None,
        source=SourceRef("dexscreener", None, datetime.now(UTC)),
    )
    monitor = MarketMonitor(session_factory, source, settings)

    result = await monitor.run_once()

    assert result.positions_refreshed == 1
    assert source.token_calls == [("base", BASE_TOKEN)]
    stored = session.scalar(
        select(MarketSnapshotRow).where(MarketSnapshotRow.token_address == BASE_TOKEN)
    )
    assert stored is not None
    assert stored.price_usd == Decimal("2500.00000000")


@pytest.mark.parametrize("book", BOOKS)
async def test_a_scan_never_marks_a_held_token(
    book: str, session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    """A scan sees some of the pools, so a held token waits for its own full read."""
    session.add(
        LedgerEntryRow(
            group_id="position-seed",
            account=position_account("base", BASE_TOKEN),
            asset=BASE_TOKEN,
            amount=Decimal("2"),
            usd_value=Decimal("4000"),
            kind="buy",
            book=book,
            created_at=datetime.now(UTC),
        )
    )
    session.commit()
    source = FakeSource({"base": [make_row(chain="base", token=BASE_TOKEN, price="3939.23")]})
    monitor = MarketMonitor(session_factory, source, settings)

    await monitor.run_once()

    # The full read was tried, in paper and in live, and failed: no mark, not the scan's.
    assert source.token_calls == [("base", BASE_TOKEN)]
    assert _count(session) == 0


async def test_failed_all_chain_scan_falls_back_to_at_most_one_probe_per_chain(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource({})
    source.fail["all"] = RuntimeError("all-chain down")
    monitor = MarketMonitor(session_factory, source, settings)

    result = await monitor.run_once()

    assert source.calls[0] == ("all", 50)
    assert len(source.calls) == 1 + len(CHAINS)
    assert result.attempted == tuple(chain.id for chain in CHAINS)


async def test_all_chain_coverage_error_is_reported(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource({"ethereum": [make_row()]})
    source.error_chains.add("ethereum")
    monitor = MarketMonitor(session_factory, source, settings)

    await monitor.run_once()

    overview = build_overview(session, monitor, settings)
    ethereum = next(chain for chain in overview["chains"] if chain["id"] == "ethereum")
    assert ethereum["status"] == "error"
    assert ethereum["rows"] == 0
    assert ethereum["last_error"] == "all-chain probe failed"
    assert overview["totals"]["error"] == 1
    assert source.calls == [("all", 50)]


async def test_stale_row_is_stale_and_keeps_its_decimal_value(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    observed = datetime.now(UTC) - timedelta(minutes=10)
    session.add(
        MarketSnapshotRow(
            chain="ethereum",
            token_address=ETH_TOKEN,
            symbol="WETH",
            name="Wrapped Ether",
            price_usd=Decimal("2000.5"),
            liquidity_usd=Decimal("1234.5"),
            volume_24h_usd=Decimal("0"),
            price_change_m5=Decimal("0"),
            price_change_h1=Decimal("1"),
            price_change_h6=None,
            price_change_h24=None,
            source="dexscreener",
            observed_at=observed,
        )
    )
    session.commit()
    monitor = MarketMonitor(session_factory, FakeSource(), settings)
    await monitor.run_once()

    overview = build_overview(session, monitor, settings)
    ethereum = next(chain for chain in overview["chains"] if chain["id"] == "ethereum")
    assert ethereum["status"] == "stale"
    assert ethereum["rows"] == 1
    assert ethereum["age_seconds"] is not None and ethereum["age_seconds"] >= 600
    assert overview["totals"]["stale"] == 1

    from ezchain_api.services.market_monitor import stored_snapshots

    rows = stored_snapshots(session, chain="ethereum")
    assert rows[0].price_usd == Decimal("2000.5")
    assert rows[0].liquidity_usd == Decimal("1234.5")


async def test_stale_threshold_includes_last_scan_duration(
    session: Session, session_factory: sessionmaker[Session]
) -> None:
    settings = make_settings(market_scan_interval_seconds=90)
    fixed_now = datetime.now(UTC)
    observed = fixed_now - timedelta(seconds=200)
    session.add(
        MarketSnapshotRow(
            chain="ethereum",
            token_address=ETH_TOKEN,
            symbol="WETH",
            name="Wrapped Ether",
            price_usd=Decimal("2000"),
            liquidity_usd=Decimal("1234"),
            volume_24h_usd=Decimal("0"),
            price_change_m5=None,
            price_change_h1=None,
            price_change_h6=None,
            price_change_h24=None,
            source="dexscreener",
            observed_at=observed,
        )
    )
    session.commit()

    times = iter([100.0, 220.0])  # a 120-second scan
    monitor = MarketMonitor(session_factory, FakeSource(), settings, monotonic=lambda: next(times))
    await monitor.run_once()

    assert monitor.last_scan_duration_seconds == 120
    # max(60, 90 + 120 + 15) = 225, so a 200-second-old row is not stale.
    assert stale_after_seconds(settings, 120) == 225
    assert stale_after_seconds(settings, 0) == 105
    overview = build_overview(session, monitor, settings, now=fixed_now)
    ethereum = next(chain for chain in overview["chains"] if chain["id"] == "ethereum")
    assert ethereum["status"] == "ok"

    short_scan = MarketMonitor(session_factory, FakeSource(), settings)
    stale_overview = build_overview(session, short_scan, settings, now=fixed_now)
    stale_ethereum = next(chain for chain in stale_overview["chains"] if chain["id"] == "ethereum")
    assert stale_ethereum["status"] == "stale"


async def test_error_with_existing_rows_does_not_double_count_totals(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    session.add(
        MarketSnapshotRow(
            chain="ethereum",
            token_address=ETH_TOKEN,
            symbol="WETH",
            name="Wrapped Ether",
            price_usd=Decimal("2000"),
            liquidity_usd=Decimal("1234"),
            volume_24h_usd=Decimal("0"),
            price_change_m5=None,
            price_change_h1=None,
            price_change_h6=None,
            price_change_h24=None,
            source="dexscreener",
            observed_at=datetime.now(UTC),
        )
    )
    session.commit()
    source = FakeSource({"ethereum": []})
    source.error_chains.add("ethereum")
    monitor = MarketMonitor(session_factory, source, settings)

    await monitor.run_once()

    overview = build_overview(session, monitor, settings)
    ethereum = next(chain for chain in overview["chains"] if chain["id"] == "ethereum")
    assert ethereum["status"] == "error"
    assert ethereum["rows"] == 1
    assert overview["totals"]["covered"] == 1
    assert overview["totals"]["error"] == 0
    assert overview["totals"]["covered"] + overview["totals"]["error"] == 1


async def test_provider_exception_records_error_and_scan_continues(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource({"solana": [make_row(chain="solana", token=SOL_TOKEN, symbol="SOL")]})
    source.fail["all"] = RuntimeError("discovery down")
    source.fail["ethereum"] = RuntimeError("provider exploded")
    monitor = MarketMonitor(session_factory, source, settings)

    result = await monitor.run_once()

    assert result.persisted == 1
    assert _count(session) == 1
    # Every chain was still attempted after Ethereum failed.
    assert result.attempted == tuple(chain.id for chain in CHAINS)
    assert "provider exploded" in result.errors["ethereum"]

    overview = build_overview(session, monitor, settings)
    by_id = {chain["id"]: chain for chain in overview["chains"]}
    assert by_id["ethereum"]["status"] == "error"
    assert "provider exploded" in (by_id["ethereum"]["last_error"] or "")
    assert by_id["solana"]["status"] == "ok"
    assert by_id["metis"]["status"] == "no_data"
    assert overview["totals"]["error"] == 1
    assert overview["totals"]["covered"] == 1


@respx.mock
async def test_successful_scan_stays_within_upstream_call_budget(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    respx.get(f"{BASE}/token-profiles/latest/v1").mock(return_value=httpx.Response(200, json=[]))
    for path in ("/token-boosts/latest/v1", "/token-boosts/top/v1"):
        respx.get(f"{BASE}{path}").mock(return_value=httpx.Response(200, json=[]))
    respx.get(f"{BASE}/community-takeovers/latest/v1").mock(
        return_value=httpx.Response(200, json=[])
    )
    token_route = respx.get(url__regex=rf"^{re.escape(BASE)}/latest/dex/tokens/.+$").mock(
        return_value=httpx.Response(200, json={"pairs": []})
    )
    pairs_route = respx.get(url__regex=rf"^{re.escape(BASE)}/token-pairs/v1/.+$").mock(
        return_value=httpx.Response(200, json=[])
    )
    client = DexScreenerClient(limiter=TokenBucket(rate_per_second=10_000, burst=10_000))
    monitor = MarketMonitor(session_factory, client, settings)

    async with client:
        result = await monitor.run_once()

    upstream_calls = 4 + token_route.call_count + pairs_route.call_count
    assert token_route.call_count <= len(CHAINS)
    # Four hint feeds, one token lookup per registered chain, and one chain-filtered
    # fallback for each shared seed address (Base and Optimism share WETH).
    assert upstream_calls == 4 + len(CHAINS) + 2
    assert result.attempted == tuple(chain.id for chain in CHAINS)


class BlockingSource(FakeSource):
    """Blocks inside discovery until released, so a running scan can be cancelled."""

    def __init__(self) -> None:
        super().__init__({})
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.block = True

    async def discover_markets(
        self,
        *,
        chain: str | None = None,
        query: str | None = None,
        sort: str = "trending",
        limit: int = 50,
    ) -> tuple[list[MarketRow], SourceRef, list[ChainCoverage] | None]:
        if self.block:
            self.calls.append((chain or "all", limit))
            self.started.set()
            await self.release.wait()
            raise AssertionError("a blocking scan must be cancelled, not completed")
        return await super().discover_markets(chain=chain, query=query, sort=sort, limit=limit)


class ManualClock:
    """A monotonic clock the test advances by hand."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


async def test_cancelled_scan_releases_the_half_open_permit(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    """A cancelled probe must release the half-open permit the scan consumed.

    ``_scan`` takes the one permit through ``is_open()`` before discovery and records
    an outcome only on a completed call. A scan cancelled while probing (shutdown, a
    superseded manual scan) left ``probe_in_flight`` set for ever, so every later scan
    was rejected as "circuit open" until the process restarted.
    """
    clock = ManualClock()
    source = BlockingSource()
    monitor = MarketMonitor(session_factory, source, settings, monotonic=clock)
    for _ in range(settings.market_provider_failure_threshold):
        monitor.breaker.record_failure()
    clock.advance(settings.market_provider_cooldown_seconds + 1)
    assert monitor.breaker.state == "half_open"

    task = asyncio.create_task(monitor.run_once())
    await asyncio.wait_for(source.started.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert monitor.breaker.state == "half_open"
    # If the permit leaked, this scan is rejected as "circuit open" and never probes.
    source.block = False
    source.rows["ethereum"] = [make_row()]
    try:
        result = await monitor.run_once()
    except UpstreamError as exc:
        pytest.fail(f"a cancelled probe wedged the breaker: {exc}")

    assert result.persisted == 1
    assert "circuit open" not in result.errors.values()


async def test_run_forever_stops_gracefully(
    session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource({"ethereum": [make_row()]})
    monitor = MarketMonitor(session_factory, source, settings)

    task = asyncio.create_task(monitor.run_forever())
    for _ in range(50):
        if source.calls:
            break
        await asyncio.sleep(0.01)
    monitor.stop()
    await asyncio.wait_for(task, timeout=2)

    assert source.calls
    assert not monitor.scanning


def _client(session: Session, settings: Settings, monitor: MarketMonitor | None) -> TestClient:
    app = FastAPI()
    app.include_router(markets.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[markets.get_settings] = lambda: settings
    app.dependency_overrides[get_market_monitor] = lambda: monitor
    return TestClient(app)


def test_overview_and_stored_endpoints(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource(
        {
            "ethereum": [make_row()],
            "solana": [make_row(chain="solana", token=SOL_TOKEN, symbol="SOL", price="150")],
        }
    )
    monitor = MarketMonitor(session_factory, source, settings)
    asyncio.run(monitor.run_once())

    client = _client(session, settings, monitor)
    overview = client.get("/api/v1/markets/overview")
    assert overview.status_code == 200
    body = overview.json()
    assert body["totals"]["chains"] == len(CHAINS)
    assert body["totals"]["covered"] == 2
    assert len(body["chains"]) == len(CHAINS)
    assert {"id", "name", "family", "quote_kind", "status", "rows", "age_seconds"} <= set(
        body["chains"][0]
    )

    stored = client.get("/api/v1/markets/stored", params={"chain": "all", "limit": 50})
    assert stored.status_code == 200
    body = stored.json()
    rows = body["rows"]
    assert len(rows) == 2
    assert body["total"] == 2
    assert rows[0]["liquidity_usd"] == "500000"
    assert all(isinstance(row["price_usd"], str) for row in rows)
    assert rows[0]["source"]["name"] == "dexscreener"
    assert rows[0]["source"]["observed_at"]
    assert rows[0]["age_seconds"] is not None and rows[0]["age_seconds"] >= 0
    assert rows[0]["stale"] is False
    assert rows[0]["observed_at"]
    assert {row["pair_address"] for row in rows} == {
        "pair-ethereum-" + ETH_TOKEN,
        "pair-solana-" + SOL_TOKEN,
    }
    assert all(row["dex"] == "uniswap" for row in rows)
    assert all(row["pair_age_seconds"] is None for row in rows)

    solana = client.get("/api/v1/markets/stored", params={"chain": "solana"})
    assert [row["token_address"] for row in solana.json()["rows"]] == [SOL_TOKEN]

    unknown = client.get("/api/v1/markets/stored", params={"chain": "not-a-chain"})
    assert unknown.status_code == 404
    assert unknown.json()["detail"]["code"] == "CHAIN_NOT_FOUND"


def test_absent_identity_persists_null(
    session: Session, session_factory: sessionmaker[Session], settings: Settings
) -> None:
    source = FakeSource({"ethereum": [replace(make_row(dex="unknown"), url=None)]})
    monitor = MarketMonitor(session_factory, source, settings)
    asyncio.run(monitor.run_once())

    with session_factory() as s:
        rows = list(s.scalars(select(MarketSnapshotRow)))
    assert len(rows) == 1
    row = rows[0]
    assert row.dex is None
    assert row.url is None
    assert row.pair_address is not None


@pytest.mark.parametrize("quote_token", ["", "0xunknown"])
def test_a_pool_without_a_known_quote_never_becomes_the_mark(
    session: Session, session_factory: sessionmaker[Session], settings: Settings, quote_token: str
) -> None:
    """The stored mark values positions: a deeper pool in an unknown token must not set it."""
    false_mark = replace(
        make_row(quote_token=quote_token, price="3939", liquidity="9000000000"),
        pair_address="0xfalse",
    )
    source = FakeSource({"ethereum": [make_row(), false_mark]})
    asyncio.run(MarketMonitor(session_factory, source, settings).run_once())
    with session_factory() as s:
        rows = list(s.scalars(select(MarketSnapshotRow)))
    assert [row.pair_address for row in rows] == [make_row().pair_address]
    assert rows[0].price_usd == make_row().price_usd


def test_token_snapshot_to_dict_pair_age() -> None:
    created = datetime.now(UTC) - timedelta(minutes=5)
    observed = datetime.now(UTC)
    snap = TokenSnapshot(
        safety={"status": "verified", "reason": "TEST_ONLY"},
        chain="ethereum",
        address="0xabc",
        symbol="TEST",
        name="TEST",
        price_usd=None,
        liquidity_usd=None,
        volume_24h_usd=None,
        price_change_m5=None,
        price_change_h1=None,
        price_change_h6=None,
        price_change_h24=None,
        source=SourceRef("dexscreener", "https://dexscreener.com", observed),
        pair_created_at=created,
    )
    assert snap.to_dict()["pair_age_seconds"] is not None
    assert snap.to_dict()["pair_age_seconds"] > 0

    unknown = TokenSnapshot(
        safety={"status": "verified", "reason": "TEST_ONLY"},
        chain="ethereum",
        address="0xabc",
        symbol="TEST",
        name="TEST",
        price_usd=None,
        liquidity_usd=None,
        volume_24h_usd=None,
        price_change_m5=None,
        price_change_h1=None,
        price_change_h6=None,
        price_change_h24=None,
        source=SourceRef("dexscreener", "https://dexscreener.com", observed),
        pair_created_at=None,
    )
    assert unknown.to_dict()["pair_age_seconds"] is None


def test_token_endpoint_carries_pair_age() -> None:
    from fastapi import FastAPI

    created = datetime.now(UTC) - timedelta(minutes=5)
    observed = datetime.now(UTC)

    class FakeAdapter:
        async def get_token(
            self, chain: str, address: str, *, max_age_seconds: float | None = None
        ) -> TokenSnapshot:
            return TokenSnapshot(
                safety={"status": "verified", "reason": "TEST_ONLY"},
                chain=chain,
                address=address,
                symbol="TKN",
                name="Token",
                price_usd=Decimal("1.2"),
                liquidity_usd=Decimal("1000"),
                volume_24h_usd=None,
                price_change_m5=None,
                price_change_h1=None,
                price_change_h6=None,
                price_change_h24=None,
                source=SourceRef("dexscreener", "https://dexscreener.com", observed),
                stale=False,
                pair_created_at=created,
                pair_address="0xpair",
                dex="uniswap",
            )

    app = FastAPI()
    app.include_router(markets.router)
    app.dependency_overrides[get_dexscreener] = lambda: FakeAdapter()
    client = TestClient(app)
    response = client.get("/api/v1/tokens/ethereum/0xabc")
    assert response.status_code == 200
    body = response.json()
    assert body["pair_age_seconds"] is not None
    assert body["pair_age_seconds"] > 0


async def test_one_failed_snapshot_row_does_not_drop_the_batch(
    session: Session,
    session_factory: sessionmaker[Session],
    settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    other = "0x0000000000000000000000000000000000000def"
    source = FakeSource(
        {
            "ethereum": [
                make_row(token=other, symbol="BAD"),
                make_row(token=ETH_TOKEN, symbol="GOOD"),
            ]
        }
    )
    monitor = MarketMonitor(session_factory, source, settings)
    real = market_snapshots.record_snapshot

    def failing_one(db: Session, snapshot: TokenSnapshot) -> MarketSnapshotRow:
        if snapshot.address == other:
            raise RuntimeError("row rejected")
        return real(db, snapshot)

    monkeypatch.setattr(market_snapshots, "record_snapshot", failing_one)

    result = await monitor.run_once()

    # The good row committed; the rejected one cost only its own row and is reported.
    assert _count(session) == 1
    assert result.persisted == 1
    assert "ethereum" in result.errors
    assert "row rejected" in result.errors["ethereum"]
    stored = session.scalar(select(MarketSnapshotRow))
    assert stored is not None and stored.symbol == "GOOD"


def test_concurrent_scan_passes_converge_on_one_mark(tmp_path) -> None:
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'monitor-race.db'}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    settings = make_settings()
    older = datetime.now(UTC) - timedelta(seconds=30)
    newer = datetime.now(UTC) - timedelta(seconds=1)
    barrier = threading.Barrier(2)
    errors: list[BaseException] = []

    def scan(observed: datetime, price: str) -> object:
        source = FakeSource({"ethereum": [make_row(observed_at=observed, price=price)]})
        monitor = MarketMonitor(maker, source, settings)
        try:
            barrier.wait(timeout=10)
            return asyncio.run(monitor.run_once())
        except BaseException as exc:  # noqa: BLE001 - a thread failure is the test failing
            errors.append(exc)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda pair: scan(*pair), [(newer, "2001"), (older, "1999")]))

    assert not errors, errors
    assert all(result is not None and result.errors == {} for result in results), results
    with maker() as session:
        rows = list(session.scalars(select(MarketSnapshotRow)))
    assert len(rows) == 1
    assert rows[0].price_usd == Decimal("2001")
    engine.dispose()
