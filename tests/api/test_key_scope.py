# SPDX-License-Identifier: AGPL-3.0-or-later
"""A scoped key is bounded by its resources and its own notional ceiling (GH-465).

The global scopes say which verbs a key may use; these two bounds say on what and how
much. The tests pin the matching grammar (exact, kind wildcard, a token's chain), the
independent ceiling, and that the paper order route refuses before the order path runs.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from ezchain_adapters import QuoteRouter
from ezchain_api.deps import get_dexscreener, get_quote_router, get_session
from ezchain_api.routers import paper as paper_router
from ezchain_api.services import api_keys, key_scope
from ezchain_api.services.api_keys import Principal

CHAIN = "blast"
TOKEN = "0x0000000000000000000000000000000000000abc"
OTHER_TOKEN = "0x0000000000000000000000000000000000000def"


def principal(**overrides: Any) -> Principal:
    values: dict[str, Any] = {
        "subject": "user-1",
        "scopes": frozenset({"trade"}),
        "key_id": "key-1",
    }
    values.update(overrides)
    return Principal(**values)


# --- The matching grammar ---------------------------------------------------


def test_a_key_with_no_resources_and_no_ceiling_is_unrestricted() -> None:
    subject = principal()

    assert (
        key_scope.check(subject, strategy_id="anything", chain=CHAIN, token_address=TOKEN) is None
    )
    assert key_scope.check(subject, notional_usd=Decimal("1000000")) is None


def test_a_strategy_confined_key_cannot_name_another_strategy() -> None:
    confined = principal(allowed_resources=frozenset({"strategy:alpha"}))

    assert key_scope.check(confined, strategy_id="alpha") is None
    assert key_scope.check(confined, strategy_id="beta") == key_scope.KEY_RESOURCE_DENIED


def test_a_kind_wildcard_allows_every_resource_of_that_kind() -> None:
    confined = principal(allowed_resources=frozenset({"strategy:*"}))

    assert key_scope.check(confined, strategy_id="anything") is None


def test_a_token_resource_allows_its_chain_and_no_other_chain() -> None:
    confined = principal(allowed_resources=frozenset({f"token:{CHAIN}:{TOKEN}"}))

    assert key_scope.check(confined, chain=CHAIN, token_address=TOKEN) is None
    assert (
        key_scope.check(confined, chain=CHAIN, token_address=OTHER_TOKEN)
        == key_scope.KEY_RESOURCE_DENIED
    )
    assert (
        key_scope.check(confined, chain="solana", token_address=TOKEN)
        == key_scope.KEY_RESOURCE_DENIED
    )


def test_a_chain_resource_allows_every_token_on_it() -> None:
    confined = principal(allowed_resources=frozenset({f"chain:{CHAIN}"}))

    assert key_scope.check(confined, chain=CHAIN, token_address=OTHER_TOKEN) is None


def test_a_key_confined_to_a_strategy_is_refused_an_unattributed_order() -> None:
    confined = principal(allowed_resources=frozenset({"strategy:alpha"}))

    assert (
        key_scope.check(confined, chain=CHAIN, token_address=TOKEN) == key_scope.KEY_RESOURCE_DENIED
    )


def test_the_ceiling_holds_even_below_the_global_caps() -> None:
    bounded = principal(max_notional_usd=Decimal("50"))

    assert key_scope.check(bounded, notional_usd=Decimal("50")) is None
    assert key_scope.check(bounded, notional_usd=Decimal("50.01")) == (
        key_scope.KEY_NOTIONAL_ABOVE_CEILING
    )


def test_each_denial_has_its_own_code() -> None:
    bounded = principal(
        allowed_resources=frozenset({"strategy:alpha"}), max_notional_usd=Decimal("10")
    )

    assert key_scope.check(bounded, strategy_id="beta") == "KEY_RESOURCE_DENIED"
    assert key_scope.check(bounded, strategy_id="alpha", notional_usd=Decimal("11")) == (
        "KEY_NOTIONAL_ABOVE_CEILING"
    )


def test_no_principal_is_not_a_key_and_is_left_to_the_route() -> None:
    assert key_scope.check(None, strategy_id="anything") is None


# --- Key metadata -----------------------------------------------------------


def test_a_key_records_its_resources_ceiling_and_owner(session: Session) -> None:
    row, _ = api_keys.create_key(
        session,
        subject="hermes",
        scopes=["trade"],
        owner="user-1",
        allowed_resources=["strategy:alpha", "token:solana:Mint"],
        max_notional_usd=Decimal("25"),
    )
    public = api_keys.public_key(row)

    assert public["owner"] == "user-1"
    assert public["allowed_resources"] == ["strategy:alpha", "token:solana:Mint"]
    assert public["max_notional_usd"] == "25"


def test_a_key_with_an_unknown_resource_kind_is_refused(session: Session) -> None:
    with pytest.raises(api_keys.ApiKeyError) as raised:
        api_keys.create_key(
            session, subject="hermes", scopes=["trade"], allowed_resources=["moon:x"]
        )

    assert raised.value.code == "API_KEY_RESOURCE_INVALID"


# --- The order route --------------------------------------------------------


def _client(session: Session, subject: Principal) -> TestClient:
    app = FastAPI()

    @app.middleware("http")
    async def _principal(request: Any, call_next: Any) -> Any:
        request.state.principal = subject
        return await call_next(request)

    app.include_router(paper_router.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_dexscreener] = lambda: object()
    app.dependency_overrides[get_quote_router] = lambda: QuoteRouter(
        providers=[],
        dexscreener=object(),  # type: ignore[arg-type]
    )
    return TestClient(app)


def _order(client: TestClient, **overrides: Any) -> Any:
    body = {
        "chain": CHAIN,
        "token_address": TOKEN,
        "side": "buy",
        "amount_usd": "100",
        "idempotency_key": "key-scope-0001",
    }
    body.update(overrides)
    return client.post("/api/v1/paper/orders", json=body)


def test_the_order_route_refuses_a_resource_the_key_does_not_hold(
    client_for: Any, session: Session
) -> None:
    confined = principal(allowed_resources=frozenset({f"token:{CHAIN}:{OTHER_TOKEN}"}))

    response = _order(_client(session, confined))

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "KEY_RESOURCE_DENIED"


def test_the_order_route_refuses_an_amount_above_the_keys_ceiling(
    client_for: Any, session: Session
) -> None:
    bounded = principal(max_notional_usd=Decimal("50"))

    response = _order(_client(session, bounded))

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "KEY_NOTIONAL_ABOVE_CEILING"
