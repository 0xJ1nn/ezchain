# SPDX-License-Identifier: AGPL-3.0-or-later
"""The browse list answers at once from its last scan and never hides that scan's age."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest

from ezchain_api.services.market_browse import FRESH_SECONDS, HOLD_SECONDS, MarketBrowse
from ezchain_core import MarketRow, SourceRef

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def row(token: str, observed: datetime) -> MarketRow:
    return MarketRow(
        chain="solana",
        pair_address=f"pair-{token}",
        dex="testdex",
        base_token=token,
        quote_token="USDC",
        symbol=token,
        name=token,
        price_usd=Decimal("1.5"),
        liquidity_usd=Decimal(1000),
        volume_24h_usd=Decimal(1000),
        price_change_m5=None,
        price_change_h1=None,
        price_change_h6=None,
        price_change_h24=None,
        pair_created_at=None,
        url=None,
        source=SourceRef("dexscreener", None, observed),
    )


class Source:
    """A provider whose scan finishes only when the test says so."""

    def __init__(self) -> None:
        self.now = NOW
        self.calls: list[dict[str, Any]] = []
        self.gate = asyncio.Event()
        self.gate.set()
        self.empty = False
        self.error: Exception | None = None

    async def discover_markets(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        observed, serial = self.now, len(self.calls)
        await self.gate.wait()
        if self.error is not None:
            raise self.error
        rows = [] if self.empty else [row(f"t{serial}", observed), row("other", observed)]
        return rows, SourceRef("dexscreener", None, observed), None


@pytest.fixture
def source() -> Source:
    return Source()


@pytest.fixture
def browse(source: Source) -> MarketBrowse:
    return MarketBrowse(source, clock=lambda: source.now)


async def read(browse: MarketBrowse, **overrides: Any) -> Any:
    query = {"chain": "all", "query": None, "sort": "trending", "limit": 10, **overrides}
    return await asyncio.wait_for(browse.read(**query), timeout=2)


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


async def test_a_fresh_list_is_reused_without_a_scan(browse: MarketBrowse, source: Source) -> None:
    first = await read(browse)
    source.now += timedelta(seconds=FRESH_SECONDS)
    assert await read(browse) == first
    assert len(source.calls) == 1


async def test_an_aged_list_is_served_at_once_with_its_own_clock(
    browse: MarketBrowse, source: Source
) -> None:
    await read(browse)
    source.now += timedelta(seconds=90)
    source.gate.clear()  # the new scan cannot finish, so waiting for it would time out
    rows, ref, _ = await read(browse)
    assert rows[0].base_token == "t1"
    assert ref.observed_at == NOW  # never re-stamped as current
    await settle()
    assert len(source.calls) == 2
    source.gate.set()
    await settle()
    rows, ref, _ = await read(browse)
    assert rows[0].base_token == "t2"
    assert ref.observed_at == source.now


async def test_a_list_past_the_hold_is_not_served(browse: MarketBrowse, source: Source) -> None:
    await read(browse)
    source.now += timedelta(seconds=HOLD_SECONDS + 1)
    rows, _, _ = await read(browse)
    assert rows[0].base_token == "t2"
    source.now += timedelta(seconds=HOLD_SECONDS + 1)
    source.error = RuntimeError("provider down")
    with pytest.raises(RuntimeError):
        await read(browse)


async def test_a_clock_that_moved_back_expires_the_list(
    browse: MarketBrowse, source: Source
) -> None:
    await read(browse)
    source.now -= timedelta(seconds=30)
    rows, _, _ = await read(browse)
    assert rows[0].base_token == "t2"


async def test_concurrent_readers_share_one_scan(browse: MarketBrowse, source: Source) -> None:
    source.gate.clear()
    readers = [asyncio.create_task(read(browse)) for _ in range(5)]
    await settle()
    readers[0].cancel()  # a reader that leaves does not take the scan with it
    source.gate.set()
    results = await asyncio.gather(*readers[1:])
    assert len(source.calls) == 1
    assert all(result == results[0] for result in results)


@pytest.mark.parametrize("failure", ["empty", "error"])
async def test_a_failed_rescan_keeps_the_last_list_and_its_age(
    browse: MarketBrowse, source: Source, failure: str
) -> None:
    await read(browse)
    source.now += timedelta(seconds=60)
    if failure == "empty":
        source.empty = True
    else:
        source.error = RuntimeError("provider down")
    await read(browse)
    await settle()
    rows, ref, _ = await read(browse)
    assert rows[0].base_token == "t1"
    assert ref.observed_at == NOW


async def test_lists_are_kept_apart_and_a_search_is_never_held(
    browse: MarketBrowse, source: Source
) -> None:
    await read(browse)
    await read(browse, chain="solana")
    await read(browse, sort="liquidity")
    assert len(source.calls) == 3
    await read(browse, query="bonk")
    await read(browse, query="bonk")
    assert len(source.calls) == 5


async def test_a_wider_read_scans_again(browse: MarketBrowse, source: Source) -> None:
    await read(browse, limit=1)
    rows, _, _ = await read(browse, limit=1)
    assert len(rows) == 1
    assert len(source.calls) == 1
    await read(browse, limit=10)
    assert len(source.calls) == 2


async def test_close_cancels_a_running_scan(browse: MarketBrowse, source: Source) -> None:
    source.gate.clear()
    reader = asyncio.create_task(read(browse))
    await settle()
    await browse.close()
    with pytest.raises(asyncio.CancelledError):
        await reader
