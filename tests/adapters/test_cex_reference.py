# SPDX-License-Identifier: AGPL-3.0-or-later
"""The reference CEX adapter has no withdrawal surface and authorizes every request.

All requests go through a recorded in-memory client. No credential, key, exchange account
or network is involved. A refused authorization must produce no request at all.
"""

from __future__ import annotations

import pytest

from ezchain_adapters.cex import CexVenueAdapter, ReferenceCexAdapter, TradeOnlyRefusal
from ezchain_core import VAULT_APPROVAL_DENIED, VaultRefused


class RecordingClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, object]]] = []

    async def request(self, method: str, path: str, body: dict[str, object]) -> dict[str, object]:
        self.calls.append((method, path, body))
        return {"id": "order-1", "status": "accepted"}


class AllowingAuthorizer:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def authorize(self, venue: str, owner: str, *, operation: str) -> object:
        self.calls.append(operation)
        return object()


class RefusingAuthorizer:
    def __init__(self) -> None:
        self.calls = 0

    def authorize(self, venue: str, owner: str, *, operation: str) -> object:
        self.calls += 1
        raise VaultRefused(VAULT_APPROVAL_DENIED)


def adapter(client: RecordingClient, authorizer: object) -> ReferenceCexAdapter:
    return ReferenceCexAdapter(
        venue="reference-venue",
        owner="user-1",
        client=client,
        authorizer=authorizer,  # type: ignore[arg-type]
    )


@pytest.mark.asyncio
async def test_reference_adapter_satisfies_the_trade_only_contract() -> None:
    client = RecordingClient()
    subject = adapter(client, AllowingAuthorizer())
    assert isinstance(subject, CexVenueAdapter)

    placed = await subject.place_order(symbol="TEST/USD", side="buy", quantity="10", price="2")
    assert placed["id"] == "order-1"
    await subject.cancel_order(order_id="order-1")
    await subject.order_status(order_id="order-1")
    assert [path for _, path, _ in client.calls] == [
        "/orders",
        "/orders/order-1",
        "/orders/order-1",
    ]


@pytest.mark.asyncio
async def test_authorization_refusal_sends_nothing() -> None:
    client = RecordingClient()
    authorizer = RefusingAuthorizer()
    with pytest.raises(VaultRefused) as raised:
        await adapter(client, authorizer).place_order(
            symbol="TEST/USD", side="buy", quantity="10", price="2"
        )
    assert raised.value.code == VAULT_APPROVAL_DENIED
    assert client.calls == [] and authorizer.calls == 1


@pytest.mark.asyncio
async def test_invalid_order_shape_refuses_without_a_request() -> None:
    client = RecordingClient()
    with pytest.raises(TradeOnlyRefusal) as raised:
        await adapter(client, AllowingAuthorizer()).place_order(
            symbol="TEST/USD", side="withdraw", quantity="10", price="2"
        )
    assert raised.value.code == VAULT_APPROVAL_DENIED
    assert client.calls == []


def test_adapter_has_no_withdraw_method() -> None:
    assert not hasattr(ReferenceCexAdapter, "withdraw")
