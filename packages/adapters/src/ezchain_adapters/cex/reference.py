# SPDX-License-Identifier: AGPL-3.0-or-later
"""A trade-only CEX adapter contract and one reference implementation.

This is a reference behind the venue slot, not a claim that any exchange is supported: the
request paths are generic and every call is answered by an injected client. The adapter has
no withdrawal method at all, so a withdrawal cannot be reached through it even by a caller
that ignores types. Before each request it asks the executor's authorizer for a trade
permission; a key the user added is then never used for anything else. No key, secret or
credential reference is stored in this module.
"""

from __future__ import annotations

from typing import Literal, Protocol, runtime_checkable

from ezchain_core import VAULT_APPROVAL_DENIED

TradeOperation = Literal["trade"]


class TradeOnlyRefusal(ValueError):
    """A non-trade action was requested from a trade-only adapter."""

    code = VAULT_APPROVAL_DENIED


@runtime_checkable
class CexTradeClient(Protocol):
    """A signed request transport supplied by the executor; it owns the key reference."""

    async def request(
        self, method: str, path: str, body: dict[str, object]
    ) -> dict[str, object]: ...


@runtime_checkable
class CexAuthorizer(Protocol):
    """The executor's vault check, called before any venue request is built."""

    def authorize(self, venue: str, owner: str, *, operation: TradeOperation) -> object: ...


@runtime_checkable
class CexVenueAdapter(Protocol):
    """The trade-only CEX slot. There is deliberately no withdrawal operation."""

    async def place_order(
        self, *, symbol: str, side: str, quantity: str, price: str
    ) -> dict[str, object]: ...

    async def cancel_order(self, *, order_id: str) -> dict[str, object]: ...

    async def order_status(self, *, order_id: str) -> dict[str, object]: ...


class ReferenceCexAdapter:
    """One minimal adapter proving the CEX slot can be trade-only by construction."""

    def __init__(
        self, *, venue: str, owner: str, client: CexTradeClient, authorizer: CexAuthorizer
    ) -> None:
        if not venue or not owner:
            raise ValueError("a CEX adapter needs a venue and an owner")
        self.venue = venue
        self.owner = owner
        self.client = client
        self.authorizer = authorizer

    def _guard(self) -> None:
        self.authorizer.authorize(self.venue, self.owner, operation="trade")

    async def place_order(
        self, *, symbol: str, side: str, quantity: str, price: str
    ) -> dict[str, object]:
        self._guard()
        if side not in ("buy", "sell") or not symbol or not quantity or not price:
            raise TradeOnlyRefusal("an order needs a symbol, side, quantity and price")
        return await self.client.request(
            "POST",
            "/orders",
            {"symbol": symbol, "side": side, "quantity": quantity, "price": price},
        )

    async def cancel_order(self, *, order_id: str) -> dict[str, object]:
        self._guard()
        if not order_id:
            raise TradeOnlyRefusal("a cancel needs an order id")
        return await self.client.request("DELETE", f"/orders/{order_id}", {})

    async def order_status(self, *, order_id: str) -> dict[str, object]:
        self._guard()
        if not order_id:
            raise TradeOnlyRefusal("a status read needs an order id")
        return await self.client.request("GET", f"/orders/{order_id}", {})


__all__ = [
    "CexAuthorizer",
    "CexTradeClient",
    "CexVenueAdapter",
    "ReferenceCexAdapter",
    "TradeOnlyRefusal",
    "TradeOperation",
]
