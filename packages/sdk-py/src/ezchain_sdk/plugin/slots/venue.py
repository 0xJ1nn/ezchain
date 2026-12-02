# SPDX-License-Identifier: Apache-2.0
"""Venue slot: a DEX or CEX adapter behind the existing adapter contract."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable

from .base import MethodContract, SlotContract, register_slot

_SOURCE_KEYS = ("name", "url", "observed_at")


@runtime_checkable
class VenueConnector(Protocol):
    """Wraps the adapter contract; adapter internals stay in ``packages/adapters``."""

    def quote(
        self, *, chain: str, token_address: str, side: str, amount_usd: str
    ) -> dict[str, Any]: ...

    def markets(
        self, *, chain: str | None, query: str | None, limit: int
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]: ...


CONTRACT = register_slot(
    SlotContract(
        slot="venue",
        kind="venue",
        summary=(
            "Supplies quotes and markets through the adapter contract. A quote carries a "
            "source and an observation time; the host still applies fail-closed rules "
            "before any quote can reach the ledger."
        ),
        methods=(
            MethodContract(
                "quote",
                ("chain", "token_address", "side", "amount_usd"),
                "quote",
                "object",
                "One quote for the requested side and notional.",
            ),
            MethodContract(
                "markets",
                ("chain", "query", "limit"),
                "market",
                "array",
                "Markets with a source reference each.",
            ),
        ),
        shapes={
            "quote": (
                "chain",
                "token_in",
                "token_out",
                "side",
                "amount_in",
                "amount_out",
                "price",
                "fee_usd",
                "route",
                "source",
            ),
            "market": ("chain", "address", "symbol", "price_usd", "liquidity_usd", "source"),
            "source": _SOURCE_KEYS,
        },
        capabilities=("read_market",),
        forbidden_fields=("api_key", "private_key", "seed_phrase", "secret", "ledger_write"),
    )
)


__all__ = ["CONTRACT", "VenueConnector"]
