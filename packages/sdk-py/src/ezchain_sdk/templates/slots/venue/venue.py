# SPDX-License-Identifier: Apache-2.0
"""Reference venue slot plugin: a fixed test-vector adapter, not a supported venue."""

from __future__ import annotations

from typing import Any

SOURCE: dict[str, Any] = {
    "name": "test-vector",
    "url": None,
    "observed_at": "2026-01-01T00:00:00+00:00",
}


class StaticVenue:
    """Wraps the adapter contract's shapes with deterministic, obviously fake values."""

    def quote(
        self, *, chain: str, token_address: str, side: str, amount_usd: str
    ) -> dict[str, Any]:
        return {
            "chain": chain,
            "token_in": "TEST_ONLY_QUOTE_TOKEN",
            "token_out": token_address,
            "side": side,
            "amount_in": amount_usd,
            "amount_out": amount_usd,
            "price": "1",
            "fee_usd": "0",
            "route": "test-vector",
            "source": dict(SOURCE),
        }

    def markets(
        self, *, chain: str | None, query: str | None, limit: int
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        market = {
            "chain": chain or "solana",
            "address": "TEST_ONLY_MARKET_ADDRESS",
            "symbol": query or "test",
            "price_usd": "1",
            "liquidity_usd": "0",
            "source": dict(SOURCE),
        }
        return [market][: max(0, limit)], dict(SOURCE)
