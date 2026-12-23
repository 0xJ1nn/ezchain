# SPDX-License-Identifier: AGPL-3.0-or-later
"""The boot and periodic pass that verifies each ledger book against the chain.

``onchain.verify_book`` compares one book's held positions with what the chain says and
opens a quarantine on a drift, which refuses new buys on that chain until an operator
clears it. Nothing ran it in a deployment, so a running process never noticed an altered
on-chain balance by itself. This runner is the missing caller: one pass at boot, then one
per interval, reading the ledger and never writing it. A pass that fails is logged and
retried; the last quarantine state stays in force.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from ezchain_core import utcnow
from ezchain_core.ledger import BOOK_LIVE, BOOK_PAPER
from ezchain_executor import FileAttemptLog

from ..config import Settings
from . import onchain

logger = logging.getLogger("ezchain.onchain.reconcile")

MIN_INTERVAL_SECONDS = 60.0
# Longer than a node takes to agree about a trade that has just settled.
RECHECK_SECONDS = 30.0


@dataclass
class ChainVerifier:
    """One verifier over every book, with a graceful stop like the other loops."""

    session_factory: Callable[[], Session]
    readers: Mapping[str, onchain.ChainBalanceReader]
    interval_seconds: float = 300.0
    #: The chains with a live order still out; an unreadable outbox raises and ends the pass.
    settling: Callable[[], frozenset[str]] = frozenset
    recheck_seconds: float = RECHECK_SECONDS
    books: tuple[str, ...] = (BOOK_PAPER, BOOK_LIVE)
    _stop: asyncio.Event = field(default_factory=asyncio.Event)

    async def run_once(self) -> tuple[onchain.Verification, ...]:
        """Verify every book once; each pass opens its own session and commits it."""
        results: list[onchain.Verification] = []
        for book in self.books:
            with self.session_factory() as session:
                results.append(
                    await onchain.verify_book(
                        session,
                        readers=self.readers,
                        book=book,
                        settling=self.settling if book == BOOK_LIVE else frozenset,
                        recheck_seconds=self.recheck_seconds,
                    )
                )
        return tuple(results)

    async def run_forever(self) -> None:
        self._stop.clear()
        while not self._stop.is_set():
            try:
                await self.run_once()
            except Exception:  # noqa: BLE001 - one failed pass must not end the watch
                logger.exception("on-chain verification pass failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.interval_seconds)
            except TimeoutError:
                continue

    def stop(self) -> None:
        """Idempotent stop request; the loop exits after the current pass."""
        self._stop.set()


def build_chain_verifier(
    settings: Settings,
    session_factory: Callable[[], Session],
    readers: Mapping[str, onchain.ChainBalanceReader],
) -> ChainVerifier | None:
    """The configured verifier, or ``None`` when no chain can be read (the inert end)."""
    if not readers:
        return None
    path = (settings.executor_outbox_path or "").strip()

    def settling() -> frozenset[str]:
        if not path:
            return frozenset()
        return frozenset(item.chain for item in FileAttemptLog(path).pending(before=utcnow()))

    return ChainVerifier(
        session_factory=session_factory,
        readers=readers,
        settling=settling,
        interval_seconds=max(
            MIN_INTERVAL_SECONDS, float(settings.onchain_reconcile_interval_seconds)
        ),
    )


__all__ = ["ChainVerifier", "build_chain_verifier"]
