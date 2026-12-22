# SPDX-License-Identifier: AGPL-3.0-or-later
"""The browse list's short memory: answer at once, refresh behind the answer.

One all-chain discovery is about thirty provider calls behind a five-per-second limit, so
it takes several seconds however fast the provider is. Home and Markets both read it, and
making each reader wait for a whole scan made the two busiest pages the slowest ones.

This keeps the last scan per ``(chain, sort)`` and hands it out with the observation time
it was scanned at. Age is never hidden: the source clock is the scan's own, so the route's
``stale`` flag and each row's age are computed exactly as before. Past ``HOLD_SECONDS``
the held list is not served at all and the reader waits for a new scan.

It is a browse aid only. Quotes, marks and risk read the provider through their own
paths and never through here.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from ezchain_core import MarketRow, SourceRef, utcnow

logger = logging.getLogger(__name__)

#: A scan younger than this is current: serving it starts no new scan. It matches the
#: provider payload cache, below which a rescan would return the same payloads anyway.
FRESH_SECONDS = 15.0
#: The oldest scan a reader may be shown while a new one runs behind it.
HOLD_SECONDS = 300.0
#: Distinct ``(chain, sort)`` lists held at once; the least recently stored goes first.
MAX_LISTS = 64

Scan = tuple[list[MarketRow], SourceRef, Any]


class DiscoverySource(Protocol):
    async def discover_markets(
        self, *, chain: str | None, query: str | None, sort: Any, limit: int
    ) -> Scan: ...


@dataclass(frozen=True)
class _Held:
    scan: Scan
    limit: int

    def age(self, now: datetime) -> float:
        """Seconds since the scan; a clock that moved backwards reads as expired."""
        seconds = (now - self.scan[1].observed_at).total_seconds()
        return seconds if seconds >= 0 else HOLD_SECONDS + 1


class MarketBrowse:
    """Holds recent scans of one source and runs at most one scan per list."""

    def __init__(self, source: DiscoverySource, *, clock: Any = utcnow) -> None:
        self.source = source
        self._clock = clock
        self._held: dict[tuple[str, str], _Held] = {}
        self._running: dict[tuple[str, str], asyncio.Task[Scan]] = {}

    async def read(self, *, chain: str, query: str | None, sort: Any, limit: int) -> Scan:
        if query:
            # A search is one provider call for one reader: nothing to share or wait out.
            return await self.source.discover_markets(
                chain=chain, query=query, sort=sort, limit=limit
            )
        key = (chain, str(sort))
        held = self._held.get(key)
        if held is not None and held.limit >= limit:
            age = held.age(self._clock())
            if age <= HOLD_SECONDS:
                if age > FRESH_SECONDS:
                    self._scan(key, limit)
                rows, source, coverage = held.scan
                return rows[:limit], source, coverage
        # Shielded: a reader that disconnects must not cancel a scan others wait for.
        return await asyncio.shield(self._scan(key, limit))

    def _scan(self, key: tuple[str, str], limit: int) -> asyncio.Task[Scan]:
        running = self._running.get(key)
        if running is not None and not running.done():
            return running
        task = asyncio.create_task(self._run(key, limit))
        self._running[key] = task
        task.add_done_callback(lambda done: self._finished(key, done))
        return task

    async def _run(self, key: tuple[str, str], limit: int) -> Scan:
        chain, sort = key
        scan = await self.source.discover_markets(chain=chain, query=None, sort=sort, limit=limit)
        if scan[0]:
            # An empty scan is usually a provider outage reported per chain. It is
            # returned to whoever waited for it, and never replaces a list with rows.
            self._held.pop(key, None)
            self._held[key] = _Held(scan, limit)
            while len(self._held) > MAX_LISTS:
                self._held.pop(next(iter(self._held)))
        return scan

    def _finished(self, key: tuple[str, str], task: asyncio.Task[Scan]) -> None:
        if self._running.get(key) is task:
            del self._running[key]
        if not task.cancelled() and task.exception() is not None:
            logger.warning("market browse scan failed: %s", type(task.exception()).__name__)

    async def close(self) -> None:
        tasks = list(self._running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


__all__ = ["FRESH_SECONDS", "HOLD_SECONDS", "MarketBrowse"]
