# SPDX-License-Identifier: AGPL-3.0-or-later
"""The server-side metadata alert loop.

Rules are evaluated from the API process, so a fired alert does not depend on the browser
being open. One metadata read serves every rule on the same token; each rule then records
its own observation and decides on its own window. The loop never places an order — an
exit rule arms the protection path, which is evaluated on the engine's existing tick.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from ..metadata.service import MetadataFetcher, MetadataService
from .models import MetadataAlertRuleRow
from .service import all_rules, evaluate_rule, prune_samples

logger = logging.getLogger(__name__)


class MetadataAlertRunner:
    def __init__(
        self,
        session_factory: Callable[[], Session],
        fetcher: MetadataFetcher,
        *,
        interval_seconds: float = 30.0,
        ttl_seconds: float = 30.0,
    ) -> None:
        self._sessions = session_factory
        self._service = MetadataService(fetcher=fetcher, ttl_seconds=ttl_seconds)
        self._interval = interval_seconds
        self._stop = asyncio.Event()

    async def run_once(self, *, now: datetime | None = None) -> int:
        moment = now or datetime.now(UTC)
        with self._sessions() as session:
            rules = [(row.id, row.chain, row.token_address) for row in all_rules(session)]
        snapshots: dict[tuple[str, str], dict[str, Any]] = {}
        for _, chain, address in rules:
            key = (chain, address)
            if key not in snapshots:
                snapshots[key] = await self._service.read(chain, address)

        triggered = 0
        for rule_id, chain, address in rules:
            try:
                with self._sessions() as session:
                    row = session.get(MetadataAlertRuleRow, rule_id)
                    if row is None:
                        continue
                    event = evaluate_rule(session, row, snapshots[(chain, address)], now=moment)
                    if event is not None:
                        triggered += 1
            except Exception:
                logger.exception("metadata alert rule %s evaluation crashed", rule_id)
        with self._sessions() as session:
            prune_samples(session, now=moment)
        return triggered

    def stop(self) -> None:
        self._stop.set()

    async def run_forever(self) -> None:
        while not self._stop.is_set():
            try:
                await self.run_once()
            except Exception:
                logger.exception("metadata alert pass failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except TimeoutError:
                pass
