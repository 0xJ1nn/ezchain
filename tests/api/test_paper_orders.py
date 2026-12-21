# SPDX-License-Identifier: AGPL-3.0-or-later
"""The manual paper-order route cannot claim strategy attribution."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from ezchain_adapters import QuoteRouter
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_dexscreener, get_quote_router
from ezchain_api.models import PaperFillRow, PaperOrderRow
from ezchain_api.routers import paper as paper_router
from ezchain_api.services.system_flags import set_kill_switch
from ezchain_core.types import PairInfo, SourceRef, TokenSnapshot

# A chain with no keyless executable quote: this test is about attribution, not venue.
CHAIN = "blast"
TOKEN = "0x0000000000000000000000000000000000000abc"


class PrincipalInjector(BaseHTTPMiddleware):
    """Resolve a principal from a header, as the auth middleware would."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Any:
        subject = request.headers.get("x-principal")
        agent = request.headers.get("x-agent-key")
        if subject:
            request.state.principal = SimpleNamespace(
                subject=subject,
                key_id=agent,
                legacy=agent is None,
                allowed_resources=frozenset(),
                max_notional_usd=None,
            )
        return await call_next(request)


class FakeDex:
    def __init__(self, price: Decimal | None = Decimal("2")) -> None:
        self.price = price

    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot:
        observed = datetime.now(UTC)
        return TokenSnapshot(
            safety={"status": "verified", "reason": "TEST_ONLY"},
            chain=chain,
            address=address,
            symbol="TEST",
            name="Test",
            price_usd=self.price,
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
                    self.price or Decimal(0),
                    Decimal("500000"),
                    Decimal("1000000"),
                    None,
                ),
            ),
            source=SourceRef("dexscreener", None, observed),
            pair_created_at=datetime(2020, 1, 1, tzinfo=UTC),
        )


def test_manual_order_with_strategy_id_is_refused_and_names_it(
    client_for, session: Session
) -> None:
    """A hand-written request cannot claim strategy attribution.

    The field is refused rather than dropped, so the caller learns it was ignored: the
    422 loc carries ``strategy_id``. A refusal happens before the quote or any journal
    write, so no order and no fill row appears.
    """
    dex = FakeDex()
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    client: TestClient = client_for(
        paper_router.router,
        {get_dexscreener: lambda: dex, get_quote_router: lambda: router},
    )

    response = client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "25",
            "idempotency_key": "manual-attribution",
            "strategy_id": "strategy-1",
        },
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert [error["loc"] for error in detail] == [["body", "strategy_id"]]
    assert detail[0]["type"] == "extra_forbidden"
    assert session.scalar(select(func.count()).select_from(PaperOrderRow)) == 0
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


def _paper_client(client_for, dex: FakeDex) -> TestClient:
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    return client_for(
        paper_router.router,
        {get_dexscreener: lambda: dex, get_quote_router: lambda: router},
    )


def _payload(key: str) -> dict[str, str]:
    return {
        "chain": CHAIN,
        "token_address": TOKEN,
        "side": "buy",
        "amount_usd": "25",
        "idempotency_key": key,
    }


def test_an_armed_kill_switch_refuses_a_route_buy(client_for, session: Session) -> None:
    """The manual route carries no strategy, so the global level is its guard."""
    set_kill_switch(session, active=True, reason="incident drill")
    client = _paper_client(client_for, FakeDex())

    response = client.post("/api/v1/paper/orders", json=_payload("armed-route-buy"))

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "rejected"
    assert body["reason"] == "KILL_SWITCH_ARMED"
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 0


def test_http_idempotency_is_201_then_200_then_409(client_for, session: Session) -> None:
    client = _paper_client(client_for, FakeDex())
    payload = _payload("http-idem-replay")

    first = client.post("/api/v1/paper/orders", json=payload)
    assert first.status_code == 201
    assert first.json()["status"] == "filled"

    replay = client.post("/api/v1/paper/orders", json={**payload, "amount_usd": "25.00"})
    assert replay.status_code == 200
    assert replay.json()["id"] == first.json()["id"]

    conflict = client.post("/api/v1/paper/orders", json={**payload, "amount_usd": "26"})
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"

    assert session.scalar(select(func.count()).select_from(PaperOrderRow)) == 1
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 1


def test_http_idempotency_conflicts_on_a_changed_side_or_token(
    client_for, session: Session
) -> None:
    client = _paper_client(client_for, FakeDex())
    first = client.post("/api/v1/paper/orders", json=_payload("http-idem-dimensions"))
    assert first.status_code == 201

    for change in (
        {"side": "sell"},
        {"token_address": "0x0000000000000000000000000000000000000def"},
    ):
        response = client.post(
            "/api/v1/paper/orders", json={**_payload("http-idem-dimensions"), **change}
        )
        assert response.status_code == 409, change
        assert response.json()["detail"]["code"] == "IDEMPOTENCY_CONFLICT"

    assert session.scalar(select(func.count()).select_from(PaperOrderRow)) == 1
    assert session.scalar(select(func.count()).select_from(PaperFillRow)) == 1


def _valid_payload() -> dict[str, str]:
    return {
        "chain": CHAIN,
        "token_address": TOKEN,
        "side": "buy",
        "amount_usd": "25",
        "idempotency_key": "validation-key-1",
    }


def test_float_overflow_amount_is_422_not_500(client_for, session: Session) -> None:
    dex = FakeDex()
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    client: TestClient = client_for(
        paper_router.router,
        {get_dexscreener: lambda: dex, get_quote_router: lambda: router},
    )
    payload = _valid_payload()
    payload["amount_usd"] = "1e400"

    response = client.post("/api/v1/paper/orders", json=payload)

    assert response.status_code == 422
    assert session.scalar(select(PaperOrderRow)) is None


def test_non_ascii_idempotency_key_is_422(client_for, session: Session) -> None:
    dex = FakeDex()
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    client: TestClient = client_for(
        paper_router.router,
        {get_dexscreener: lambda: dex, get_quote_router: lambda: router},
    )
    payload = _valid_payload()
    payload["idempotency_key"] = "idem-ünicode-123"

    response = client.post("/api/v1/paper/orders", json=payload)

    assert response.status_code == 422
    assert session.scalar(select(PaperOrderRow)) is None


def test_reduce_only_on_a_buy_is_422(client_for, session: Session) -> None:
    """The flag is a sell concept; a contradictory buy is refused at the edge."""
    dex = FakeDex()
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    client: TestClient = client_for(
        paper_router.router,
        {get_dexscreener: lambda: dex, get_quote_router: lambda: router},
    )
    payload = _valid_payload()
    payload["reduce_only"] = True

    response = client.post("/api/v1/paper/orders", json=payload)

    assert response.status_code == 422
    assert session.scalar(select(PaperOrderRow)) is None


def test_quantity_on_a_buy_is_422(client_for, session: Session) -> None:
    """Buys size in USD; a token quantity on a buy is a contradictory request."""
    dex = FakeDex()
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    client: TestClient = client_for(
        paper_router.router,
        {get_dexscreener: lambda: dex, get_quote_router: lambda: router},
    )
    payload = _valid_payload()
    payload["quantity"] = "12.5"

    response = client.post("/api/v1/paper/orders", json=payload)

    assert response.status_code == 422
    assert session.scalar(select(PaperOrderRow)) is None


def test_reduce_only_sell_without_a_mark_is_recorded_as_exit_no_route(
    client_for, session: Session
) -> None:
    """The API keeps the intent, the typed reason and the router evidence."""
    dex = FakeDex()
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    client: TestClient = client_for(
        paper_router.router,
        {get_dexscreener: lambda: dex, get_quote_router: lambda: router},
    )

    opened = client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "25",
            "idempotency_key": "reduce-buy-1",
        },
    )
    assert opened.status_code == 201
    assert opened.json()["status"] == "filled"

    dex.price = None
    response = client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "sell",
            "amount_usd": "25",
            "idempotency_key": "reduce-sell-1",
            "reduce_only": True,
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "rejected"
    assert body["reason"] == "EXIT_NO_ROUTE"
    row = session.get(PaperOrderRow, body["id"])
    assert row is not None
    assert row.quote_json is not None
    assert row.quote_json["reduce_only"] is True
    assert row.quote_json["error"]["code"] == "NO_SELL_ROUTE"


def test_json_float_overflow_is_422_not_500(client_for, session: Session) -> None:
    dex = FakeDex()
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    client: TestClient = client_for(
        paper_router.router,
        {get_dexscreener: lambda: dex, get_quote_router: lambda: router},
    )
    body = (
        '{"chain": "'
        + CHAIN
        + '", "token_address": "'
        + TOKEN
        + '", "side": "buy", "amount_usd": 1e400, '
        + '"idempotency_key": "overflow-raw-123"}'
    )

    response = client.post(
        "/api/v1/paper/orders",
        content=body.encode(),
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 422
    assert session.scalar(select(PaperOrderRow)) is None


def test_order_and_fill_history_page_with_offset(client_for, session: Session) -> None:
    """``limit`` alone could not reach history older than the newest page."""
    client = _paper_client(client_for, FakeDex())
    for key in ("page-order-1", "page-order-2"):
        assert client.post("/api/v1/paper/orders", json=_payload(key)).status_code == 201

    orders = client.get("/api/v1/paper/orders", params={"limit": 200}).json()
    assert len(orders) == 2
    newest = client.get("/api/v1/paper/orders", params={"limit": 1, "offset": 0}).json()
    older = client.get("/api/v1/paper/orders", params={"limit": 1, "offset": 1}).json()
    assert [row["id"] for row in newest + older] == [row["id"] for row in orders]
    assert newest[0]["id"] != older[0]["id"]
    assert client.get("/api/v1/paper/orders", params={"offset": 2}).json() == []

    fills = client.get("/api/v1/paper/fills", params={"limit": 200}).json()
    assert len(fills) == 2
    newest_fill = client.get("/api/v1/paper/fills", params={"limit": 1, "offset": 0}).json()
    older_fill = client.get("/api/v1/paper/fills", params={"limit": 1, "offset": 1}).json()
    assert [row["id"] for row in newest_fill + older_fill] == [row["id"] for row in fills]
    assert client.get("/api/v1/paper/fills", params={"offset": 2}).json() == []

    assert client.get("/api/v1/paper/orders", params={"offset": -1}).status_code == 422
    assert client.get("/api/v1/paper/fills", params={"offset": -1}).status_code == 422


def test_a_huge_offset_is_refused_before_it_can_force_a_scan(client_for, session: Session) -> None:
    """``offset`` is bounded, so a paging client cannot ask the database to skip forever."""
    client = _paper_client(client_for, FakeDex())

    for path in ("/api/v1/paper/orders", "/api/v1/paper/fills"):
        assert client.get(path, params={"offset": 10000}).status_code == 200
        assert client.get(path, params={"offset": 10001}).status_code == 422


def test_a_requested_profile_other_than_the_deployment_default_is_accepted(
    client_for, session: Session
) -> None:
    """The user picks their own risk appetite; the deployment profile is only the default."""
    client = _paper_client(client_for, FakeDex())

    response = client.post(
        "/api/v1/paper/orders", json={**_payload("profile-high"), "risk_profile": "high"}
    )

    assert response.status_code == 201
    assert response.json()["status"] == "filled"


def test_a_chosen_profile_enforces_its_own_order_bound(client_for, session: Session) -> None:
    """Choosing ``high`` means its $250 bound, not a wider deployment constant.

    Round 1 removed the deployment cross-cap, which was right, but it also stopped
    enforcing the profile's own preset: a $300 ``high`` order filled against the default
    $1000 deployment value. The profile the owner chose is the ceiling; the deployment
    setting is only the fallback when no profile shapes the order. Owner decision 3
    makes the bound a warning for a person, so the order fills with the finding named.
    """
    profile_settings = Settings(
        environment="test",
        database_url="sqlite+pysqlite://",
        trade_risk_profile="mid",
        max_order_usd=Decimal("1000"),
        paper_mark_max_order_usd=Decimal("1000"),
    )
    dex = FakeDex()
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    client: TestClient = client_for(
        paper_router.router,
        {
            get_settings: lambda: profile_settings,
            get_dexscreener: lambda: dex,
            get_quote_router: lambda: router,
        },
    )

    client.app.add_middleware(PrincipalInjector)

    response = client.post(
        "/api/v1/paper/orders",
        headers={"x-principal": "person-1"},
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "300",
            "idempotency_key": "profile-ceiling-1",
            "risk_profile": "high",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "filled", body
    assert any(w["code"] == "SIZE_ABOVE_MAX" for w in body["policy"]["warnings"]), body

    # #713 and owner decision 3: the same bound refuses an agent and an unattributed caller.
    for caller, headers in (
        ("agent", {"x-principal": "person-1", "x-agent-key": "agent-key-1"}),
        ("unattributed", {}),
    ):
        held = client.post(
            "/api/v1/paper/orders",
            headers=headers,
            json={
                "chain": CHAIN,
                "token_address": TOKEN,
                "side": "buy",
                "amount_usd": "300",
                "idempotency_key": f"profile-ceiling-1-{caller}",
                "risk_profile": "high",
            },
        )
        assert held.status_code == 201, held.text
        held_body = held.json()
        assert held_body["status"] == "rejected", held_body
        assert "SIZE_ABOVE_MAX" in (held_body["reason"] or ""), held_body


def test_a_profile_order_inside_its_bound_still_fills(client_for, session: Session) -> None:
    """The bound is a ceiling, not a veto on the profile itself."""
    profile_settings = Settings(
        environment="test",
        database_url="sqlite+pysqlite://",
        trade_risk_profile="mid",
        max_order_usd=Decimal("1000"),
        paper_mark_max_order_usd=Decimal("1000"),
    )
    dex = FakeDex()
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    client: TestClient = client_for(
        paper_router.router,
        {
            get_settings: lambda: profile_settings,
            get_dexscreener: lambda: dex,
            get_quote_router: lambda: router,
        },
    )

    response = client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "250",
            "idempotency_key": "profile-ceiling-2",
            "risk_profile": "high",
        },
    )

    assert response.status_code == 201
    assert response.json()["status"] == "filled", response.json()


def test_without_a_profile_the_deployment_ceiling_still_bounds_a_buy(
    client_for, session: Session
) -> None:
    """No profile shapes the order, so the deployment's ``max_order_usd`` is the ceiling."""
    deployment = Settings(
        environment="test",
        database_url="sqlite+pysqlite://",
        max_order_usd=Decimal("400"),
        paper_mark_max_order_usd=Decimal("1000"),
    )
    dex = FakeDex()
    router = QuoteRouter(providers=[], dexscreener=dex)  # type: ignore[arg-type]
    client: TestClient = client_for(
        paper_router.router,
        {
            get_settings: lambda: deployment,
            get_dexscreener: lambda: dex,
            get_quote_router: lambda: router,
        },
    )

    client.app.add_middleware(PrincipalInjector)

    response = client.post(
        "/api/v1/paper/orders",
        headers={"x-principal": "person-1"},
        json={**_payload("no-profile-ceiling"), "amount_usd": "500"},
    )

    assert response.status_code == 201
    assert response.json()["status"] == "filled", response.json()
    # With no profile the pipeline gate owns the ceiling and names both aliases.
    assert any(w["code"] == "SIZE_ABOVE_MAX" for w in response.json()["policy"]["warnings"]), (
        response.json()
    )

    # #713 and owner decision 3: the same bound refuses an agent and an unattributed caller.
    for caller, headers in (
        ("agent", {"x-principal": "person-1", "x-agent-key": "agent-key-1"}),
        ("unattributed", {}),
    ):
        held = client.post(
            "/api/v1/paper/orders",
            headers=headers,
            json={**_payload(f"no-profile-ceiling-{caller}"), "amount_usd": "500"},
        )
        assert held.status_code == 201, held.text
        held_body = held.json()
        assert held_body["status"] == "rejected", held_body
        assert "SIZE_ABOVE_MAX" in (held_body["reason"] or ""), held_body


def test_an_unknown_profile_is_still_a_typed_rejection(client_for, session: Session) -> None:
    client = _paper_client(client_for, FakeDex())

    response = client.post(
        "/api/v1/paper/orders", json={**_payload("profile-typo"), "risk_profile": "turbo"}
    )

    assert response.status_code == 201
    assert response.json()["status"] == "rejected"
    assert response.json()["reason"] == "PROFILE_UNKNOWN"


def test_a_buy_sets_laddered_take_profit_stop_and_trail_at_entry(
    client_for, session: Session
) -> None:
    """One buy flow stores all three kinds of protection, linked to the entry order."""
    from ezchain_api.models import ProtectionArmRow

    client = _paper_client(client_for, FakeDex())
    response = client.post(
        "/api/v1/paper/orders",
        json={
            **_payload("entry-protection"),
            "stop_loss_pct": "8",
            "take_profit_levels": [{"gain_pct": "4"}, {"gain_pct": "7"}, {"gain_pct": "10"}],
            "trailing_pct": "1.5",
        },
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "filled"
    arms = {arm.kind: arm for arm in session.scalars(select(ProtectionArmRow)).all()}
    assert sorted(arms) == ["stop_loss", "take_profit", "trailing_stop"]
    assert all(arm.order_id == body["id"] for arm in arms.values())
    assert [level["gain_pct"] for level in arms["take_profit"].params["levels"]] == [
        "4",
        "7",
        "10",
    ]


def test_an_exit_already_armed_never_fails_an_entry(client_for, session: Session) -> None:
    """A second entry never duplicates an armed stop, and never fails the fill (#877).

    One armed exit of each kind per position is a database invariant, so a
    ticket whose entry protection names a kind that is already armed leaves it
    alone and says so on the order. The fill must still commit: an exit is
    never allowed to block an entry.
    """
    from ezchain_api.models import ProtectionArmRow

    client = _paper_client(client_for, FakeDex())
    first = client.post(
        "/api/v1/paper/orders",
        json={**_payload("entry-protection-first"), "stop_loss_pct": "8"},
    )
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "filled"

    second = client.post(
        "/api/v1/paper/orders",
        json={**_payload("entry-protection-second"), "stop_loss_pct": "12"},
    )
    assert second.status_code == 201, second.text
    body = second.json()
    assert body["status"] == "filled"

    warnings = body["policy"]["warnings"]
    assert [warning["code"] for warning in warnings] == ["ARM_ALREADY_ARMED"]
    assert warnings[0]["detail"] == {"kind": "stop_loss"}

    stops = [
        arm
        for arm in session.scalars(select(ProtectionArmRow)).all()
        if arm.kind == "stop_loss" and arm.status == "armed"
    ]
    assert len(stops) == 1
    assert stops[0].params["loss_pct"] == "8"


def test_a_skipped_entry_exit_names_its_own_kind(client_for, session: Session) -> None:
    """One warning per skipped kind, and each names the kind it skipped.

    The warning is built while the entry loop's variable points at the last
    arm of the ticket, so a generator over `skipped` reported that arm instead
    of the skipped one: a ticket asking for a stop and a target, with only the
    stop already armed, said "a take profit is already armed".
    """
    from ezchain_api.models import ProtectionArmRow

    client = _paper_client(client_for, FakeDex())
    first = client.post(
        "/api/v1/paper/orders",
        json={**_payload("entry-protection-stop-only"), "stop_loss_pct": "8"},
    )
    assert first.status_code == 201, first.text
    assert first.json()["status"] == "filled"

    second = client.post(
        "/api/v1/paper/orders",
        json={
            **_payload("entry-protection-stop-and-target"),
            "stop_loss_pct": "12",
            "take_profit_levels": [{"gain_pct": "4"}],
        },
    )
    assert second.status_code == 201, second.text
    body = second.json()
    assert body["status"] == "filled"

    warnings = body["policy"]["warnings"]
    assert [warning["detail"] for warning in warnings] == [{"kind": "stop_loss"}]
    assert "a stop loss is already armed" in warnings[0]["message"]

    # The target the ticket asked for is armed for this fill; the armed stop is
    # the first ticket's, untouched.
    session.expire_all()
    armed = {
        arm.kind: arm
        for arm in session.scalars(select(ProtectionArmRow)).all()
        if arm.status == "armed"
    }
    assert sorted(armed) == ["stop_loss", "take_profit"]
    assert armed["stop_loss"].params["loss_pct"] == "8"


def test_more_than_three_take_profit_targets_is_422(client_for, session: Session) -> None:
    client = _paper_client(client_for, FakeDex())
    response = client.post(
        "/api/v1/paper/orders",
        json={
            **_payload("tp-ladder-4"),
            "take_profit_levels": [
                {"gain_pct": "4"},
                {"gain_pct": "7"},
                {"gain_pct": "10"},
                {"gain_pct": "14"},
            ],
        },
    )

    assert response.status_code == 422
    assert session.scalar(select(PaperOrderRow)) is None


def test_protection_on_a_sell_is_422(client_for, session: Session) -> None:
    client = _paper_client(client_for, FakeDex())
    response = client.post(
        "/api/v1/paper/orders",
        json={
            **_payload("sell-protection"),
            "side": "sell",
            "amount_usd": "10",
            "stop_loss_pct": "8",
        },
    )

    assert response.status_code == 422
    assert session.scalar(select(PaperOrderRow)) is None
