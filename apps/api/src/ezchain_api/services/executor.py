# SPDX-License-Identifier: AGPL-3.0-or-later
"""Composition adapter: expose the paper order service through the engine port."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import UTC

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ezchain_adapters import DexScreenerClient, QuoteRouter
from ezchain_core import OrderRequest, utcnow
from ezchain_core.protection import exit_retry_wait
from ezchain_engine import OrderRejected

from ..config import Settings
from ..models import PaperOrderRow
from ..offload import on_worker
from . import paper

# A refused paper exit costs one row and no fee, so it never waits long for a route to return.
LONGEST_WAIT_SECONDS = 60


class PaperOrderExecutor:
    """One session per intent; the paper service owns idempotency and the ledger."""

    def __init__(
        self,
        session_factory: Callable[[], Session],
        settings: Settings,
        dexscreener: DexScreenerClient,
        quotes: QuoteRouter,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._dexscreener = dexscreener
        self._quotes = quotes

    def _exit_orders(self, session: Session, idempotency_key: str) -> list[PaperOrderRow]:
        """Every try of one exit, oldest first."""
        key = PaperOrderRow.idempotency_key
        retries = key.startswith(f"{idempotency_key}:retry-", autoescape=True)
        return list(
            session.scalars(
                select(PaperOrderRow)
                .where(or_(key == idempotency_key, retries))
                .order_by(PaperOrderRow.created_at, PaperOrderRow.id)
            )
        )

    async def settled_exit(self, idempotency_key: str) -> str | None:
        """The filled order of this exit, when its caller never heard about it."""

        def read() -> str | None:
            with self._session_factory() as session:
                tries = self._exit_orders(session, idempotency_key)
                return next((row.id for row in tries if row.status == "filled"), None)

        return await on_worker(read)

    def _open_key(self, request: OrderRequest) -> str:
        """The key an exit goes out under: a refused try spent its own.

        An exit's request changes with the price, so the old key could only conflict, and a
        stop refused once would never sell.
        """
        key = request.idempotency_key
        if not request.reduce_only:
            return key
        with self._session_factory() as session:
            tries = self._exit_orders(session, key)
            if not tries or tries[-1].status != "rejected":
                return tries[-1].idempotency_key if tries else key
            last = tries[-1]
            stamp = last.created_at
            waited = utcnow() - (stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC))
            if waited.total_seconds() < exit_retry_wait(len(tries), longest=LONGEST_WAIT_SECONDS):
                raise OrderRejected(last.reason, order_id=last.id)
            return f"{key}:retry-{len(tries)}"

    async def place_order(self, request: OrderRequest) -> str:
        key = await on_worker(self._open_key, request)
        if key != request.idempotency_key:
            request = replace(request, idempotency_key=key)
        with self._session_factory() as session:
            row = await paper.place_order(
                session,
                request,
                self._settings,
                self._dexscreener,
                self._quotes,
            )
            if row.status != "filled":
                raise OrderRejected(row.reason, order_id=row.id)
            return row.id
