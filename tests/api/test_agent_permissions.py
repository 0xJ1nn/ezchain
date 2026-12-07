# SPDX-License-Identifier: AGPL-3.0-or-later
"""Permission modes: one decision function, one writer, enforced on the order path."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from test_order_actor import CHAIN, DEPLOYMENT, PEPPER, TOKEN, FakeDex

from ezchain_adapters import QuoteRouter
from ezchain_api.auth import BearerAuthMiddleware
from ezchain_api.config import Settings
from ezchain_api.deps import get_dexscreener, get_quote_router, get_session
from ezchain_api.models import AgentPermissionDecisionRow, PaperFillRow
from ezchain_api.routers import agent_permissions as mode_router
from ezchain_api.routers import paper as paper_router
from ezchain_api.services import agent_permissions, agent_pin, api_keys

pytestmark = pytest.mark.anyio


# --- the decision function --------------------------------------------------------------


def test_the_decision_matrix() -> None:
    limit = Decimal("100")
    cases = [
        ("ask", "configure", None, False, "queue", "PERMISSION_ASK"),
        ("ask", "trade", None, False, "queue", "PERMISSION_ASK"),
        ("auto", "configure", None, False, "allow", "PERMISSION_AUTO"),
        ("auto", "trade", Decimal("50"), False, "allow", "PERMISSION_AUTO"),
        ("auto", "trade", Decimal("100"), False, "allow", "PERMISSION_AUTO"),
        ("auto", "trade", Decimal("101"), False, "queue", "PERMISSION_LIMIT_EXCEEDED"),
        ("bypass", "configure", None, False, "allow", "PERMISSION_BYPASS"),
        ("bypass", "trade", Decimal("101"), False, "allow", "PERMISSION_BYPASS"),
        ("bypass", "trade", Decimal("1"), True, "refuse", "KILL_SWITCH_ACTIVE"),
        ("read_only", "read", None, False, "allow", "PERMISSION_READ"),
        ("read_only", "configure", None, False, "refuse", "PERMISSION_READ_ONLY"),
        ("read_only", "trade", None, False, "refuse", "PERMISSION_READ_ONLY"),
        ("auto", "trade", Decimal("1"), True, "refuse", "KILL_SWITCH_ACTIVE"),
    ]
    for mode, effect, amount, switch, outcome, code in cases:
        assert agent_permissions.decide(
            mode=mode,  # type: ignore[arg-type]
            effect=effect,  # type: ignore[arg-type]
            limit_usd=limit,
            amount_usd=amount,
            kill_switch_active=switch,
        ) == (outcome, code)


def test_read_only_queues_a_reduce_only_exit() -> None:
    # A refusal here would strand the position, so a person still sees the exit.
    assert agent_permissions.decide(
        mode="read_only",
        effect="trade",
        limit_usd=Decimal("100"),
        amount_usd=Decimal("10"),
        exit_only=True,
    ) == ("queue", "PERMISSION_READ_ONLY")


def test_kill_switch_does_not_refuse_a_reduce_only_exit() -> None:
    # The switch stops the agent; an exit must reach a person in every mode.
    for mode in ("ask", "auto", "bypass", "read_only"):
        assert agent_permissions.decide(
            mode=mode,  # type: ignore[arg-type]
            effect="trade",
            limit_usd=Decimal("100"),
            amount_usd=Decimal("10"),
            kill_switch_active=True,
            exit_only=True,
        ) == ("queue", "KILL_SWITCH_ACTIVE")


def test_read_only_still_refuses_an_entry() -> None:
    assert agent_permissions.decide(
        mode="read_only",
        effect="trade",
        limit_usd=Decimal("100"),
        amount_usd=Decimal("10"),
    ) == ("refuse", "PERMISSION_READ_ONLY")


def test_unknown_mode_fails_closed_to_ask() -> None:
    assert agent_permissions.normalize_mode("legacy") == "ask"
    assert agent_permissions.decide(mode="legacy", effect="trade", limit_usd=Decimal("1")) == (
        "queue",
        "PERMISSION_ASK",
    )


def test_the_mode_is_a_machine_with_one_writer() -> None:
    assert agent_permissions.MODES == ("ask", "auto", "bypass", "read_only")
    for state, action in agent_permissions.STATES.items():
        assert action
        assert agent_permissions.ACTIONS[state]
    assert agent_permissions.TRANSITIONS["read_only"] == ("ask",)
    assert "bypass" in agent_permissions.TRANSITIONS["ask"]
    assert set(agent_permissions.TRANSITIONS["bypass"]) == {"ask", "auto", "read_only"}


# --- persistence and API ----------------------------------------------------------------


@pytest.fixture
def authed_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={"api_token": SecretStr(DEPLOYMENT), "api_key_pepper": SecretStr(PEPPER)}
    )


@pytest.fixture
def key_factory(engine: Any) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def _client(settings: Settings, session: Session, key_factory: sessionmaker[Session]) -> TestClient:
    source = FakeDex()
    app = FastAPI()
    app.add_middleware(BearerAuthMiddleware, settings=settings, session_factory=key_factory)
    app.include_router(paper_router.router)
    app.include_router(mode_router.router)
    app.dependency_overrides[get_session] = lambda: key_factory()
    app.dependency_overrides[get_dexscreener] = lambda: source
    app.dependency_overrides[get_quote_router] = lambda: QuoteRouter(
        providers=[],
        dexscreener=source,  # type: ignore[arg-type]
    )
    return TestClient(app)


def _agent_token(key_factory: sessionmaker[Session], subject: str = "hermes") -> str:
    with key_factory() as session:
        _, token = api_keys.create_key(
            session, subject=subject, scopes=["read", "trade"], expires_in_days=30, pepper=PEPPER
        )
        return token


def _bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def test_mode_defaults_to_ask_and_only_a_person_changes_it(
    engine: Any, authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    token = _agent_token(key_factory)

    read = client.get("/api/v1/agent/permission-mode", headers=_bearer(token))
    assert read.status_code == 200
    assert read.json()["mode"] == "ask"
    assert read.json()["max_order_usd"] == str(authed_settings.max_order_usd)

    denied = client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "auto"},
        headers=_bearer(token),
    )
    assert denied.status_code == 409
    assert denied.json()["detail"]["code"] == "PERMISSION_REQUIRES_PERSON"

    changed = client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "auto", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )
    assert changed.status_code == 200
    assert changed.json()["mode"] == "auto"
    assert (
        client.get("/api/v1/agent/permission-mode", headers=_bearer(token)).json()["mode"] == "auto"
    )


def test_an_agent_cannot_read_another_owners_mode(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    token = _agent_token(key_factory)
    response = client.get(
        "/api/v1/agent/permission-mode", params={"user_id": "someone-else"}, headers=_bearer(token)
    )
    assert response.status_code == 200
    assert response.json()["user_id"] == "hermes"


# --- the optional PIN (gates approve, Bypass on and real-mode actions) -------------------


def _set_pin(client: TestClient, pin: str = "1234", user: str = "hermes") -> Any:
    return client.put(
        f"/api/v1/agent/pin?user_id={user}",
        json={"pin": pin},
        headers=_bearer(DEPLOYMENT),
    )


def test_the_pin_is_off_by_default_and_only_a_person_sets_it(
    engine: Any, authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    from ezchain_api.models import AgentPinRow

    client = _client(authed_settings, session, key_factory)
    token = _agent_token(key_factory)

    read = client.get("/api/v1/agent/pin?user_id=hermes", headers=_bearer(DEPLOYMENT))
    assert read.status_code == 200
    assert read.json()["set"] is False

    denied = client.put("/api/v1/agent/pin", json={"pin": "1234"}, headers=_bearer(token))
    assert denied.status_code == 403
    assert denied.json()["detail"]["code"] == "PERMISSION_REQUIRES_PERSON"

    saved = _set_pin(client)
    assert saved.status_code == 200
    assert saved.json()["set"] is True
    assert saved.json()["code"] == "PERMISSION_PIN_SET"
    # The answer is a boolean, never the PIN, a hash or a hint about its digits.
    assert "1234" not in saved.text
    assert "pin_hash" not in saved.text
    with key_factory() as check:
        row = check.get(AgentPinRow, "hermes")
        assert row is not None
        assert row.pin_hash.startswith("scrypt$")
        assert "1234" not in row.pin_hash


def test_a_malformed_pin_is_refused(
    engine: Any, authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    for bad in ("12", "1234567", "12ab", ""):
        response = _set_pin(client, bad)
        assert response.status_code == 422, bad
        assert response.json()["detail"]["code"] == "PERMISSION_PIN_FORMAT"


def test_bypass_needs_the_pin_when_one_is_set(
    engine: Any, authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    change = lambda pin: client.put(  # noqa: E731 - one call shape, three cases
        "/api/v1/agent/permission-mode",
        json={"mode": "bypass", "user_id": "hermes", **({} if pin is None else {"pin": pin})},
        headers=_bearer(DEPLOYMENT),
    )

    # With no PIN set, the mode change is the person's own call.
    assert change(None).status_code == 200
    assert change(None).json()["mode"] == "bypass"
    assert (
        client.put(
            "/api/v1/agent/permission-mode",
            json={"mode": "ask", "user_id": "hermes"},
            headers=_bearer(DEPLOYMENT),
        ).status_code
        == 200
    )

    _set_pin(client)
    missing = change(None)
    assert missing.status_code == 403
    assert missing.json()["detail"]["code"] == "PERMISSION_PIN_REQUIRED"
    wrong = change("9999")
    assert wrong.status_code == 403
    assert wrong.json()["detail"]["code"] == "PERMISSION_PIN_INVALID"
    mode = client.get(
        "/api/v1/agent/permission-mode?user_id=hermes", headers=_bearer(DEPLOYMENT)
    ).json()
    assert mode["mode"] == "ask"
    assert mode["pin_set"] is True

    allowed = change("1234")
    assert allowed.status_code == 200
    assert allowed.json()["mode"] == "bypass"

    # Leaving Bypass never needs the PIN: turning questions back on is not the risky way.
    off = client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "ask", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )
    assert off.status_code == 200
    assert off.json()["mode"] == "ask"


def test_clearing_the_pin_needs_the_current_one(
    engine: Any, authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    _set_pin(client)

    wrong = client.request(
        "DELETE",
        "/api/v1/agent/pin?user_id=hermes",
        json={"pin": "0000"},
        headers=_bearer(DEPLOYMENT),
    )
    assert wrong.status_code == 403
    assert wrong.json()["detail"]["code"] == "PERMISSION_PIN_INVALID"

    cleared = client.request(
        "DELETE",
        "/api/v1/agent/pin?user_id=hermes",
        json={"pin": "1234"},
        headers=_bearer(DEPLOYMENT),
    )
    assert cleared.status_code == 200
    assert cleared.json() == {
        "user_id": "hermes",
        "set": False,
        "code": "PERMISSION_PIN_CLEARED",
    }

    again = client.request(
        "DELETE",
        "/api/v1/agent/pin?user_id=hermes",
        json={"pin": "1234"},
        headers=_bearer(DEPLOYMENT),
    )
    assert again.status_code == 409
    assert again.json()["detail"]["code"] == "PERMISSION_PIN_NOT_SET"


def test_replacing_the_pin_needs_the_current_one(
    engine: Any, authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    assert _set_pin(client).status_code == 200

    def replace(**body: str) -> Any:
        return client.put(
            "/api/v1/agent/pin?user_id=hermes", json=body, headers=_bearer(DEPLOYMENT)
        )

    missing = replace(pin="5678")
    assert missing.status_code == 403
    assert missing.json()["detail"]["code"] == "PERMISSION_PIN_REQUIRED"

    wrong = replace(pin="5678", current_pin="0000")
    assert wrong.status_code == 403
    assert wrong.json()["detail"]["code"] == "PERMISSION_PIN_INVALID"

    changed = replace(pin="5678", current_pin="1234")
    assert changed.status_code == 200
    assert changed.json()["code"] == "PERMISSION_PIN_SET"

    # The replaced PIN is dead: it no longer clears what it used to gate.
    stale = client.request(
        "DELETE",
        "/api/v1/agent/pin?user_id=hermes",
        json={"pin": "1234"},
        headers=_bearer(DEPLOYMENT),
    )
    assert stale.status_code == 403
    assert stale.json()["detail"]["code"] == "PERMISSION_PIN_INVALID"


def test_pin_attempts_have_their_own_budget(
    engine: Any, authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    """The write limiter can be off; the PIN's own budget still bounds a guess."""
    client = _client(authed_settings, session, key_factory)
    _set_pin(client)

    def wrong() -> Any:
        return client.request(
            "DELETE",
            "/api/v1/agent/pin?user_id=hermes",
            json={"pin": "0000"},
            headers=_bearer(DEPLOYMENT),
        )

    for _ in range(agent_pin.PIN_ATTEMPT_LIMIT):
        response = wrong()
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "PERMISSION_PIN_INVALID"

    locked = client.request(
        "DELETE",
        "/api/v1/agent/pin?user_id=hermes",
        json={"pin": "1234"},
        headers=_bearer(DEPLOYMENT),
    )
    assert locked.status_code == 429
    assert locked.json()["detail"]["code"] == "PERMISSION_PIN_LOCKED"

    # The same budget covers every PIN check, including entering Bypass.
    bypass = client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "bypass", "user_id": "hermes", "pin": "1234"},
        headers=_bearer(DEPLOYMENT),
    )
    assert bypass.status_code == 429
    assert bypass.json()["detail"]["code"] == "PERMISSION_PIN_LOCKED"

    # It is the PIN's budget, not the caller's: an ordinary read still runs.
    mode = client.get("/api/v1/agent/permission-mode?user_id=hermes", headers=_bearer(DEPLOYMENT))
    assert mode.status_code == 200


# --- the order gate (money path) --------------------------------------------------------


def _place(client: TestClient, token: str, key: str, amount: str = "25") -> Any:
    return client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": amount,
            "idempotency_key": key,
        },
        headers=_bearer(token),
    )


def test_ask_queues_and_read_only_refuses_an_agent_order(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    token = _agent_token(key_factory)

    asked = _place(client, token, "perm-ask-1")
    assert asked.status_code == 201
    assert asked.json()["status"] == "pending_approval"

    client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "read_only", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )
    refused = _place(client, token, "perm-readonly-1")
    # The platform reports an order-level refusal as a rejected order, never a fill.
    assert refused.status_code == 201
    assert refused.json()["status"] == "rejected"
    assert refused.json()["reason"] == "PERMISSION_READ_ONLY"
    assert session.scalars(select(PaperFillRow)).all() == []


def _open_a_position(client: TestClient) -> None:
    opened = client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "buy",
            "amount_usd": "25",
            "idempotency_key": "perm-exit-open-1",
        },
        headers=_bearer(DEPLOYMENT),
    )
    assert opened.json()["status"] == "filled"


def _agent_exit(client: TestClient, token: str, key: str) -> Any:
    return client.post(
        "/api/v1/paper/orders",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "side": "sell",
            "amount_usd": "10",
            "reduce_only": True,
            "idempotency_key": key,
        },
        headers=_bearer(token),
    )


def test_bypass_never_outruns_the_automation_consent(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    # Bypass removes the question, not the consent: unattended fills still need the
    # person's recorded full-auto opt-in. The mode may only make the gate stricter.
    from ezchain_api.actor import ACTOR_HUMAN, OrderActor
    from ezchain_api.services import approvals

    client = _client(authed_settings, session, key_factory)
    token = _agent_token(key_factory)
    client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "bypass", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )

    held = _place(client, token, "perm-bypass-consent-1")
    assert held.status_code == 201
    assert held.json()["status"] == "pending_approval"

    with key_factory() as consent:
        approvals.set_tier(
            consent,
            tier="full_auto",
            actor=OrderActor(ACTOR_HUMAN, "hermes", owner="hermes"),
            settings=authed_settings,
            acknowledge_risk=True,
        )

    filled = _place(client, token, "perm-bypass-consent-2")
    assert filled.status_code == 201
    assert filled.json()["status"] == "filled"
    with key_factory() as check:
        rows = check.scalars(select(AgentPermissionDecisionRow)).all()
    assert [row.code for row in rows] == ["PERMISSION_BYPASS", "PERMISSION_BYPASS"]


def test_read_only_queues_an_agent_exit_on_the_order_path(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    _open_a_position(client)
    client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "read_only", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )

    exit_order = _agent_exit(client, _agent_token(key_factory), "perm-exit-readonly-1")
    assert exit_order.status_code == 201
    assert exit_order.json()["status"] == "pending_approval"


def test_every_gate_decision_is_appended(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    token = _agent_token(key_factory)
    _place(client, token, "perm-log-1")

    with key_factory() as check:
        rows = check.scalars(select(AgentPermissionDecisionRow)).all()
        assert [row.code for row in rows] == ["PERMISSION_ASK"]
        assert rows[0].user_id == "hermes"
        assert rows[0].outcome == "queue"

    logged = client.get(
        "/api/v1/agent/permission-decisions",
        params={"user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )
    assert logged.status_code == 200
    assert logged.json()["decisions"][0]["code"] == "PERMISSION_ASK"


def test_kill_switch_overrides_auto_mode(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    from ezchain_api.models import SystemFlagRow

    client = _client(authed_settings, session, key_factory)
    token = _agent_token(key_factory)
    client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "auto", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )
    session.add(SystemFlagRow(key="engine_kill_switch", value={"active": True}))
    session.commit()

    refused = _place(client, token, "perm-switch-1")
    assert refused.status_code == 201
    assert refused.json()["status"] == "rejected"
    # The platform's own kill-switch gate fires first; either code means no order moved.
    assert refused.json()["reason"] in {"KILL_SWITCH_ACTIVE", "KILL_SWITCH_ARMED"}


def test_an_unreadable_kill_switch_refuses_an_entry_and_queues_an_exit(
    authed_settings: Settings,
    session: Session,
    key_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ezchain_api.services import paper as paper_service

    client = _client(authed_settings, session, key_factory)
    _open_a_position(client)
    token = _agent_token(key_factory)
    client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "auto", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )

    def unavailable(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("switch storage unavailable")

    monkeypatch.setattr(paper_service, "read_kill_switch", unavailable)

    # Unknown is not released: a new entry is an integrity refusal, never a 500.
    entry = _place(client, token, "perm-switch-unreadable-1")
    assert entry.status_code == 201
    assert entry.json()["status"] == "rejected"
    assert entry.json()["reason"] == "KILL_SWITCH_UNAVAILABLE"

    # An exit is not stranded: it is queued for a person under the same reason code.
    exit_order = _agent_exit(client, token, "perm-switch-unreadable-exit-1")
    assert exit_order.status_code == 201
    assert exit_order.json()["status"] == "pending_approval"
    with key_factory() as check:
        rows = check.scalars(select(AgentPermissionDecisionRow)).all()
    assert rows[-1].order_id is not None
    assert rows[-1].code == "KILL_SWITCH_UNAVAILABLE"
    assert rows[-1].outcome == "queue"


# --- the configure gate (money path: what the agent could later do) ----------------------


def _configure_client(settings: Settings, key_factory: sessionmaker[Session]) -> TestClient:
    """The order gate's client plus the two routers a configure call writes through."""
    from ezchain_api.routers import protection as protection_router
    from ezchain_api.routers import strategies as strategy_router

    source = FakeDex()
    app = FastAPI()
    app.add_middleware(BearerAuthMiddleware, settings=settings, session_factory=key_factory)
    app.include_router(mode_router.router)
    app.include_router(strategy_router.router)
    app.include_router(protection_router.router)
    app.dependency_overrides[get_session] = lambda: key_factory()
    app.dependency_overrides[get_dexscreener] = lambda: source
    return TestClient(app)


def _strategy_body(name: str = "agent-dca") -> dict[str, Any]:
    return {
        "name": name,
        "chain": CHAIN,
        "token_address": TOKEN,
        "token_symbol": "TEST",
        "kind": "dca",
        "params": {"order_usd": "10", "interval_minutes": 60, "max_position_usd": "100"},
    }


def test_read_only_refuses_a_strategy_configure(
    authed_settings: Settings,
    session: Session,
    key_factory: sessionmaker[Session],
) -> None:
    client = _configure_client(authed_settings, key_factory)
    token = _agent_token(key_factory)
    client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "read_only", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )

    refused = client.post("/api/v1/strategies", json=_strategy_body(), headers=_bearer(token))

    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "PERMISSION_READ_ONLY"
    # Nothing was written: a read_only agent cannot change what it could later do.
    assert client.get("/api/v1/strategies", headers=_bearer(DEPLOYMENT)).json() == []


def test_ask_holds_a_strategy_configure_and_auto_applies_it(
    authed_settings: Settings,
    session: Session,
    key_factory: sessionmaker[Session],
) -> None:
    client = _configure_client(authed_settings, key_factory)
    token = _agent_token(key_factory)

    held = client.post("/api/v1/strategies", json=_strategy_body(), headers=_bearer(token))
    assert held.status_code == 409
    assert held.json()["detail"]["code"] == "PERMISSION_ASK"
    assert client.get("/api/v1/strategies", headers=_bearer(DEPLOYMENT)).json() == []

    client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "auto", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )
    created = client.post("/api/v1/strategies", json=_strategy_body(), headers=_bearer(token))
    assert created.status_code == 201
    assert created.json()["status"] == "paused"

    with key_factory() as check:
        rows = check.scalars(
            select(AgentPermissionDecisionRow).where(
                AgentPermissionDecisionRow.effect == "configure"
            )
        ).all()
    assert [row.code for row in rows] == ["PERMISSION_ASK", "PERMISSION_AUTO"]
    assert rows[0].user_id == "hermes"


def test_read_only_refuses_editing_a_person_created_strategy(
    authed_settings: Settings,
    session: Session,
    key_factory: sessionmaker[Session],
) -> None:
    # The bypass the review found: a read_only agent edits a *person's* strategy it can
    # reach (same owner), raising the size so the later orders carry creator_kind=human and
    # skip the trade gate. The configure gate stops the write itself.
    from ezchain_api.models import StrategyRow

    session.add(
        StrategyRow(
            id="person-dca",
            name="person-dca",
            chain=CHAIN,
            token_address=TOKEN,
            token_symbol="TEST",
            kind="dca",
            params={"order_usd": "10", "interval_minutes": 60, "max_position_usd": "100"},
            status="paused",
            created_by_kind="human",
            created_by_owner="hermes",
        )
    )
    session.commit()

    client = _configure_client(authed_settings, key_factory)
    token = _agent_token(key_factory)
    client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "read_only", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )
    edited = client.patch(
        "/api/v1/strategies/person-dca",
        json={
            "params": {
                "order_usd": "100000",
                "interval_minutes": 60,
                "max_position_usd": "100000",
            }
        },
        headers=_bearer(token),
    )
    # The key owns the row, so ownership passes and the configure gate is what refuses it.
    assert edited.status_code == 409
    assert edited.json()["detail"]["code"] == "PERMISSION_READ_ONLY"

    after = client.get("/api/v1/strategies/person-dca", headers=_bearer(DEPLOYMENT)).json()
    assert after["params"]["order_usd"] == "10"
    assert after["status"] == "paused"


def test_read_only_refuses_arming_a_protection_exit(
    authed_settings: Settings,
    session: Session,
    key_factory: sessionmaker[Session],
) -> None:
    client = _configure_client(authed_settings, key_factory)
    token = _agent_token(key_factory)
    client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "read_only", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )

    refused = client.post(
        "/api/v1/protection/arms",
        json={
            "chain": CHAIN,
            "token_address": TOKEN,
            "token_symbol": "TEST",
            "kind": "stop_loss",
            "params": {"stop_loss_pct": "5"},
        },
        headers=_bearer(token),
    )
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "PERMISSION_READ_ONLY"


def test_an_unreadable_kill_switch_refuses_a_configure(
    authed_settings: Settings,
    session: Session,
    key_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from ezchain_api.services import agent_permissions as modes

    client = _configure_client(authed_settings, key_factory)
    token = _agent_token(key_factory)
    client.put(
        "/api/v1/agent/permission-mode",
        json={"mode": "auto", "user_id": "hermes"},
        headers=_bearer(DEPLOYMENT),
    )

    def unavailable(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("switch storage unavailable")

    monkeypatch.setattr(modes, "read_kill_switch", unavailable)

    refused = client.post("/api/v1/strategies", json=_strategy_body(), headers=_bearer(token))
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "KILL_SWITCH_UNAVAILABLE"
    assert client.get("/api/v1/strategies", headers=_bearer(DEPLOYMENT)).json() == []
