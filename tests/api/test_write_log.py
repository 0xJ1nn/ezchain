# SPDX-License-Identifier: AGPL-3.0-or-later
"""A paper order write emits one access line with the money-path context.

The question is "why was this order rejected". The line must carry the request, the
intent, the persisted order, the strategy when there is one, and the server-derived
mode. A field the write does not have is null, never invented.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from ezchain_adapters import QuoteRouter
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_dexscreener, get_quote_router, get_session
from ezchain_api.observability import ACCESS_LOGGER, HttpMetrics, ObservabilityMiddleware
from ezchain_api.routers import paper as paper_router
from ezchain_core.types import PairInfo, SourceRef, TokenSnapshot

CHAIN = "blast"
TOKEN = "0x0000000000000000000000000000000000000abc"


class FakeDex:
    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        observed = datetime.now(UTC)
        return TokenSnapshot(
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
            source=SourceRef("dexscreener", None, observed),
            pair_created_at=datetime(2020, 1, 1, tzinfo=UTC),
        )


class ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def test_a_paper_order_write_logs_request_intent_order_strategy_and_mode(
    session: Any, settings: Settings
) -> None:
    app = FastAPI()
    app.add_middleware(ObservabilityMiddleware, metrics=HttpMetrics())
    app.include_router(paper_router.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings
    dex = FakeDex()
    app.dependency_overrides[get_dexscreener] = lambda: dex
    app.dependency_overrides[get_quote_router] = lambda: QuoteRouter(
        providers=[],
        dexscreener=dex,  # type: ignore[arg-type]
    )

    handler = ListHandler()
    logger = logging.getLogger(ACCESS_LOGGER)
    old_level = logger.level
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    try:
        response = TestClient(app).post(
            "/api/v1/paper/orders",
            headers={"x-request-id": "req-write-1"},
            json={
                "chain": CHAIN,
                "token_address": TOKEN,
                "side": "buy",
                "amount_usd": "100",
                "idempotency_key": "intent-write-1",
            },
        )
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)

    assert response.status_code == 201, response.text
    payload = json.loads(handler.messages[-1])
    assert payload["msg"] == "http_request"
    assert payload["request_id"] == "req-write-1"
    assert payload["intent_id"] == "intent-write-1"
    assert payload["order_id"] == response.json()["id"]
    assert payload["strategy_id"] is None
    assert payload["mode"] == "PAPER"


def test_a_refused_paper_order_write_still_logs_intent_and_null_order(
    session: Any, settings: Settings
) -> None:
    app = FastAPI()
    app.add_middleware(ObservabilityMiddleware, metrics=HttpMetrics())
    app.include_router(paper_router.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings
    dex = FakeDex()
    app.dependency_overrides[get_dexscreener] = lambda: dex
    app.dependency_overrides[get_quote_router] = lambda: QuoteRouter(
        providers=[],
        dexscreener=dex,  # type: ignore[arg-type]
    )

    client = TestClient(app)

    first = client.post(
        "/api/v1/paper/orders",
        headers={"x-request-id": "req-write-1"},
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "100",
            "idempotency_key": "intent-write-conflict",
        },
    )
    assert first.status_code == 201, first.text

    handler = ListHandler()
    logger = logging.getLogger(ACCESS_LOGGER)
    old_level = logger.level
    logger.setLevel(logging.INFO)
    logger.addHandler(handler)
    try:
        response = client.post(
            "/api/v1/paper/orders",
            headers={"x-request-id": "req-write-2"},
            json={
                "chain": CHAIN,
                "token_address": TOKEN,
                "side": "buy",
                "amount_usd": "200",
                "idempotency_key": "intent-write-conflict",
            },
        )
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"
    payload = json.loads(handler.messages[-1])
    assert payload["msg"] == "http_request"
    assert payload["request_id"] == "req-write-2"
    assert payload["intent_id"] == "intent-write-conflict"
    assert payload["order_id"] is None
    assert payload["strategy_id"] is None
    assert payload["mode"] == "PAPER"
