# SPDX-License-Identifier: AGPL-3.0-or-later
"""The approval API and the per-user automation tier.

An agent order waits in the queue under ``manual``; a person approves or rejects it and
the decision is attributed. ``full_auto`` is an explicit opt-in that requires the risk
acknowledgement, and only then does an agent order skip the queue.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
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
from ezchain_api.actor import ACTOR_AGENT, ACTOR_HUMAN, OrderActor
from ezchain_api.auth import BearerAuthMiddleware
from ezchain_api.config import Settings
from ezchain_api.deps import get_dexscreener, get_quote_router, get_session
from ezchain_api.models import (
    AutomationConsentRow,
    AutomationSettingRow,
    BacktestRow,
    PaperFillRow,
    PaperOrderRow,
    StrategyArmingRow,
    StrategyRow,
)
from ezchain_api.routers import approvals as approvals_router
from ezchain_api.routers import paper as paper_router
from ezchain_api.schemas import StrategyArmIn
from ezchain_api.services import api_keys
from ezchain_api.services.strategies import arm_strategy
from ezchain_core.strategy import approval_identity

pytestmark = pytest.mark.anyio


@pytest.fixture
def authed_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "api_token": SecretStr(DEPLOYMENT),
            "api_key_pepper": SecretStr(PEPPER),
        }
    )


@pytest.fixture
def key_factory(engine: Any) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def _client(settings: Settings, session: Session, key_factory: sessionmaker[Session]) -> TestClient:
    source = FakeDex()
    app = FastAPI()
    app.add_middleware(BearerAuthMiddleware, settings=settings, session_factory=key_factory)
    app.include_router(paper_router.router)
    app.include_router(approvals_router.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_dexscreener] = lambda: source
    app.dependency_overrides[get_quote_router] = lambda: QuoteRouter(
        providers=[],
        dexscreener=source,  # type: ignore[arg-type]
    )
    return TestClient(app)


def _agent_token(key_factory: sessionmaker[Session], subject: str = "hermes") -> str:
    with key_factory() as session:
        _, token = api_keys.create_key(
            session,
            subject=subject,
            scopes=["trade"],
            expires_in_days=30,
            pepper=PEPPER,
        )
        return token


def _payload(key: str, **overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "chain": CHAIN,
        "token_address": TOKEN,
        "side": "buy",
        "amount_usd": "25",
        "idempotency_key": key,
    }
    body.update(overrides)
    return body


def _bearer(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


def test_an_agent_order_returns_the_approval_id_and_status(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    token = _agent_token(key_factory)

    response = client.post(
        "/api/v1/paper/orders", json=_payload("api-pending-1"), headers=_bearer(token)
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending_approval"
    assert body["reason"] == "AWAITING_APPROVAL"
    assert body["approval_status"] == "pending"
    assert body["approval_id"]
    assert session.scalar(select(PaperFillRow.id)) is None


def test_an_agent_key_may_read_the_queue_but_not_decide(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    token = _agent_token(key_factory)
    approval_id = client.post(
        "/api/v1/paper/orders", json=_payload("api-agent-read-1"), headers=_bearer(token)
    ).json()["approval_id"]

    listed = client.get("/api/v1/paper/approvals", headers=_bearer(token))
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [approval_id]

    approved = client.post(f"/api/v1/paper/approvals/{approval_id}/approve", headers=_bearer(token))
    assert approved.status_code == 403
    assert approved.json()["detail"]["code"] == "APPROVAL_REQUIRES_PERSON"


def test_a_person_approves_through_the_api_and_the_order_fills(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    agent = _agent_token(key_factory)
    posted = client.post(
        "/api/v1/paper/orders", json=_payload("api-approve-1"), headers=_bearer(agent)
    ).json()

    approved = client.post(
        f"/api/v1/paper/approvals/{posted['approval_id']}/approve",
        json={"note": "looks fine"},
        headers=_bearer(DEPLOYMENT),
    )

    assert approved.status_code == 200
    body = approved.json()
    assert body["status"] == "executed"
    assert body["decided_by"] == {"kind": ACTOR_HUMAN, "id": "deployment"}
    assert body["decision_note"] == "looks fine"
    order = session.get(PaperOrderRow, posted["id"])
    assert order is not None
    assert order.status == "filled"
    assert (order.actor_kind, order.actor_id) == (ACTOR_AGENT, order.actor_id)


def test_approving_needs_the_owners_pin_when_one_is_set(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    from ezchain_api.services import agent_pin

    client = _client(authed_settings, session, key_factory)
    agent = _agent_token(key_factory)
    posted = client.post(
        "/api/v1/paper/orders", json=_payload("api-approve-pin-1"), headers=_bearer(agent)
    ).json()
    with key_factory() as writer:
        agent_pin.set_pin(
            writer,
            user="hermes",
            pin="1234",
            actor=OrderActor(kind=ACTOR_HUMAN, id="deployment"),
        )
    path = f"/api/v1/paper/approvals/{posted['approval_id']}/approve"

    missing = client.post(path, headers=_bearer(DEPLOYMENT))
    assert missing.status_code == 403
    assert missing.json()["detail"]["code"] == "PERMISSION_PIN_REQUIRED"

    wrong = client.post(path, headers={**_bearer(DEPLOYMENT), "x-ezchain-pin": "0000"})
    assert wrong.status_code == 403
    assert wrong.json()["detail"]["code"] == "PERMISSION_PIN_INVALID"

    # An agent key is refused for being an agent, never asked for a PIN it cannot have.
    by_agent = client.post(path, headers=_bearer(agent))
    assert by_agent.status_code == 403
    assert by_agent.json()["detail"]["code"] == "APPROVAL_REQUIRES_PERSON"

    approved = client.post(path, headers={**_bearer(DEPLOYMENT), "x-ezchain-pin": "1234"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "executed"


def test_a_person_rejects_through_the_api_with_a_reason(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    agent = _agent_token(key_factory)
    posted = client.post(
        "/api/v1/paper/orders", json=_payload("api-reject-1"), headers=_bearer(agent)
    ).json()

    rejected = client.post(
        f"/api/v1/paper/approvals/{posted['approval_id']}/reject",
        json={"note": "not this token"},
        headers=_bearer(DEPLOYMENT),
    )

    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"
    order = session.get(PaperOrderRow, posted["id"])
    assert order is not None
    assert order.status == "rejected"
    assert order.reason == "APPROVAL_REJECTED"
    assert session.scalar(select(PaperFillRow.id)) is None


def test_a_rejection_without_a_note_is_a_validation_error(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    agent = _agent_token(key_factory)
    approval_id = client.post(
        "/api/v1/paper/orders", json=_payload("api-reject-nonote-1"), headers=_bearer(agent)
    ).json()["approval_id"]

    response = client.post(
        f"/api/v1/paper/approvals/{approval_id}/reject", json={}, headers=_bearer(DEPLOYMENT)
    )

    assert response.status_code == 422


def test_the_tier_defaults_to_manual_and_names_the_disclosure(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)

    body = client.get("/api/v1/paper/automation").json()

    assert body["tier"] == "manual"
    assert body["tiers"] == ["manual", "full_auto"]
    assert body["agent_orders"] == "wait_for_a_person"
    assert body["disclosure"]["acknowledged_at"] is None
    assert "you own the risk" in body["disclosure"]["text"].lower()


def test_switching_to_full_auto_needs_the_acknowledgement(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)

    refused = client.put(
        "/api/v1/paper/automation",
        json={"tier": "full_auto"},
        headers=_bearer(DEPLOYMENT),
    )
    assert refused.status_code == 422
    assert session.scalar(select(AutomationSettingRow.user_id)) is None


def test_full_auto_opt_in_records_the_consent_with_the_user_and_time(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)

    accepted = client.put(
        "/api/v1/paper/automation",
        json={"tier": "full_auto", "acknowledge_risk": True},
        headers=_bearer(DEPLOYMENT),
    )

    assert accepted.status_code == 200
    body = accepted.json()
    assert body["tier"] == "full_auto"
    assert body["agent_orders"] == "execute_automatically"
    assert body["disclosure"]["acknowledged_at"] is not None
    consent = session.scalar(select(AutomationConsentRow))
    assert consent is not None
    assert consent.user_id == "deployment"
    assert consent.tier == "full_auto"
    assert consent.actor_kind == ACTOR_HUMAN
    assert consent.acknowledged_at is not None


def test_an_agent_cannot_change_the_tier(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    agent = _agent_token(key_factory)

    response = client.put(
        "/api/v1/paper/automation",
        json={"tier": "full_auto", "acknowledge_risk": True},
        headers=_bearer(agent),
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "APPROVAL_REQUIRES_PERSON"
    assert session.scalar(select(AutomationSettingRow.user_id)) is None


def test_a_full_auto_user_gets_agent_orders_that_fill_without_an_approval(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    client.put(
        "/api/v1/paper/automation",
        json={"tier": "full_auto", "acknowledge_risk": True},
        headers=_bearer(DEPLOYMENT),
    )
    agent = _agent_token(key_factory, subject="deployment")

    response = client.post(
        "/api/v1/paper/orders", json=_payload("api-fullauto-1"), headers=_bearer(agent)
    )

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "filled"
    assert body["approval_id"] is None
    assert body["approval_status"] is None


def test_an_agent_who_creates_then_runs_a_strategy_is_gated(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    """The reported bypass: an agent's ``trade`` key could create a strategy and run it."""
    from ezchain_api.routers import strategies as strategies_router
    from ezchain_api.services import paper

    source = FakeDex()
    quotes = QuoteRouter(providers=[], dexscreener=source)  # type: ignore[arg-type]

    class Executor:
        async def place_order(self, request: Any) -> str:
            row = await paper.place_order(
                session,
                request,
                authed_settings,
                source,
                quotes,  # type: ignore[arg-type]
            )
            return row.id

    app = FastAPI()
    app.add_middleware(BearerAuthMiddleware, settings=authed_settings, session_factory=key_factory)
    app.include_router(paper_router.router)
    app.include_router(approvals_router.router)
    app.include_router(strategies_router.router)
    app.state.order_executor = Executor()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_dexscreener] = lambda: source
    app.dependency_overrides[get_quote_router] = lambda: quotes
    client = TestClient(app)
    agent = _agent_token(key_factory, subject="alice")
    # A strategy create is a configure call, so under the default ``ask`` mode the agent's
    # own create is held before it writes. The bypass this test pins is on the run path,
    # so the owner opts into ``auto`` to get the strategy created.
    from ezchain_api.services import agent_permissions

    agent_permissions.set_mode(
        session,
        user="alice",
        mode="auto",
        actor=OrderActor(ACTOR_HUMAN, "alice"),
        settings=authed_settings,
    )

    created = client.post(
        "/api/v1/strategies",
        json={
            "name": "agent dca",
            "chain": CHAIN,
            "token_address": TOKEN,
            "token_symbol": "TEST",
            "kind": "dca",
            "params": {"order_usd": 25, "interval_minutes": 60},
        },
        headers=_bearer(agent),
    )
    assert created.status_code == 201
    strategy_id = created.json()["id"]

    # A new strategy is persisted paused until a person arms it, so the agent's
    # run is refused before it can place anything.
    run = client.post(f"/api/v1/strategies/{strategy_id}/run", headers=_bearer(agent))
    assert run.status_code == 409
    assert run.json()["detail"]["code"] == "PAUSED"
    assert (
        session.scalar(select(PaperOrderRow).where(PaperOrderRow.strategy_id == strategy_id))
        is None
    )

    # Resuming is the person's arming decision: without an arming it is refused.
    resume = client.patch(
        f"/api/v1/strategies/{strategy_id}",
        json={"status": "active"},
        headers=_bearer(DEPLOYMENT),
    )
    assert resume.status_code == 409
    assert resume.json()["detail"]["code"] == "ARMING_REQUIRED"

    # The owner arms the exact strategy version with its evidence, the same checks
    # tests/api/test_strategy_arming.py drives through the route.
    strategy = session.get(StrategyRow, strategy_id)
    assert strategy is not None
    ended = datetime.now(UTC) - timedelta(hours=1)
    started = ended - timedelta(days=2)
    session.add(BacktestRow(id="agent-backtest-1", strategy_id=strategy_id, request={}, result={}))
    session.add(
        PaperOrderRow(
            id="agent-forward-1",
            idempotency_key="agent-forward-1",
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            amount_usd=Decimal("10"),
            status="filled",
            strategy_id=strategy_id,
            created_at=started,
            filled_at=started + timedelta(hours=1),
        )
    )
    session.commit()
    graph_hash, template_version = approval_identity(
        strategy.kind, strategy.params or {}, strategy.plugin_version
    )
    arm_strategy(
        session,
        strategy,
        StrategyArmIn(
            notional_cap_usd=Decimal("250"),
            max_positions=2,
            daily_loss_limit_usd=Decimal("50"),
            approval_mode="auto",
            backtest_id="agent-backtest-1",
            paper_forward_started_at=started,
            paper_forward_ended_at=ended,
            graph_hash=graph_hash,
            template_version=template_version,
        ),
        person=OrderActor(ACTOR_HUMAN, "alice"),
    )
    assert session.get(StrategyArmingRow, strategy_id) is not None

    run = client.post(f"/api/v1/strategies/{strategy_id}/run", headers=_bearer(agent))
    assert run.status_code == 200

    orders = client.get("/api/v1/paper/orders", headers=_bearer(agent)).json()
    assert orders[0]["status"] == "pending_approval"
    assert orders[0]["reason"] == "AWAITING_APPROVAL"
    assert orders[0]["approval_status"] == "pending"


def test_full_auto_is_bound_to_the_key_owner_not_the_workspace(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    """User A's opt-in must not authorize user B's agent orders."""
    from ezchain_api.services import approvals

    approvals.set_tier(
        session,
        tier="full_auto",
        actor=OrderActor(ACTOR_HUMAN, "alice-user", owner="alice"),
        settings=authed_settings,
        acknowledge_risk=True,
    )
    client = _client(authed_settings, session, key_factory)
    alice = _agent_token(key_factory, subject="alice")
    bob = _agent_token(key_factory, subject="bob")

    a = client.post(
        "/api/v1/paper/orders", json=_payload("api-cross-a-1"), headers=_bearer(alice)
    ).json()
    b = client.post(
        "/api/v1/paper/orders", json=_payload("api-cross-b-1"), headers=_bearer(bob)
    ).json()

    assert a["status"] == "filled"
    assert b["status"] == "pending_approval"


def test_returning_to_manual_keeps_the_consent_history_and_gates_again(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)
    client.put(
        "/api/v1/paper/automation",
        json={"tier": "full_auto", "acknowledge_risk": True},
        headers=_bearer(DEPLOYMENT),
    )

    back = client.put(
        "/api/v1/paper/automation", json={"tier": "manual"}, headers=_bearer(DEPLOYMENT)
    )
    assert back.json()["tier"] == "manual"
    assert session.scalar(select(AutomationConsentRow.id)) is not None

    agent = _agent_token(key_factory)
    gated = client.post(
        "/api/v1/paper/orders", json=_payload("api-back-manual-1"), headers=_bearer(agent)
    ).json()
    assert gated["status"] == "pending_approval"


def test_a_full_auto_row_without_its_consent_refuses_the_order_closed(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    """An opt-in whose acknowledgement is missing refuses, rather than queueing silently."""
    session.add(AutomationSettingRow(user_id="deployment", tier="full_auto"))
    session.commit()
    client = _client(authed_settings, session, key_factory)

    assert (
        client.get("/api/v1/paper/automation", headers=_bearer(DEPLOYMENT)).json()["tier"]
        == "manual"
    )

    agent = _agent_token(key_factory, subject="deployment")
    posted = client.post(
        "/api/v1/paper/orders", json=_payload("api-orphan-auto-1"), headers=_bearer(agent)
    ).json()
    assert posted["status"] == "rejected"
    assert posted["reason"] == "AUTOMATION_CONSENT_REQUIRED"
    assert posted["approval_id"] is None


def test_a_consent_for_an_older_disclosure_version_reads_as_manual(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    """The acknowledgement that counts is the current disclosure's, not any older one."""
    session.add(AutomationSettingRow(user_id="deployment", tier="full_auto"))
    session.add(
        AutomationConsentRow(
            user_id="deployment",
            tier="full_auto",
            disclosure_version="v0",
            disclosure_text="an older wording",
        )
    )
    session.commit()
    client = _client(authed_settings, session, key_factory)

    assert (
        client.get("/api/v1/paper/automation", headers=_bearer(DEPLOYMENT)).json()["tier"]
        == "manual"
    )


def test_the_tier_in_force_is_cores_automation_setting(
    authed_settings: Settings, session: Session
) -> None:
    """One contract decides: the queue reads ``ezchain_core.AutomationSetting``, not a copy."""
    from ezchain_api.services import approvals
    from ezchain_core import AUTOMATION_FULL, AUTOMATION_MANUAL, AutomationSetting

    setting = approvals.automation_setting(session, authed_settings, "deployment")
    assert isinstance(setting, AutomationSetting)
    assert setting.tier == AUTOMATION_MANUAL and setting.requires_approval

    session.add(AutomationSettingRow(user_id="deployment", tier="full_auto"))
    session.commit()
    assert approvals.read_tier(session, authed_settings, "deployment") == AUTOMATION_MANUAL
    assert approvals.automation_setting(session, authed_settings, "deployment").requires_approval

    approvals.set_tier(
        session,
        tier=AUTOMATION_FULL,
        actor=OrderActor(ACTOR_HUMAN, "deployment"),
        settings=authed_settings,
        acknowledge_risk=True,
    )
    assert not approvals.automation_setting(
        session, authed_settings, "deployment"
    ).requires_approval


def test_a_human_order_is_never_queued_under_manual(
    authed_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = _client(authed_settings, session, key_factory)

    response = client.post(
        "/api/v1/paper/orders", json=_payload("api-human-1"), headers=_bearer(DEPLOYMENT)
    )

    assert response.status_code == 201
    assert response.json()["status"] == "filled"
    assert response.json()["approval_id"] is None
    assert response.json()["actor"] == {"kind": ACTOR_HUMAN, "id": "deployment"}
