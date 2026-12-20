# SPDX-License-Identifier: AGPL-3.0-or-later
"""A strategy runs only after a person arms the exact version, with its evidence."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from ezchain_api.config import Settings
from ezchain_api.deps import get_dexscreener, get_session, get_settings
from ezchain_api.models import (
    AgentPermissionModeRow,
    BacktestRow,
    PaperOrderRow,
    StrategyArmingRow,
    StrategyRow,
)
from ezchain_api.routers import strategies
from ezchain_core.strategy import approval_identity
from ezchain_core.types import PairInfo, SourceRef, TokenSnapshot

CHAIN = "solana"
TOKEN = "So11111111111111111111111111111111111111112"
PARAMS = {"order_usd": "10", "interval_minutes": 60, "max_position_usd": "100"}


class PrincipalInjector(BaseHTTPMiddleware):
    """Resolve a principal from a header, as the auth middleware would."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Any:
        subject = request.headers.get("x-principal")
        agent = request.headers.get("x-agent-key")
        if subject:
            request.state.principal = SimpleNamespace(
                subject=subject, key_id=agent, legacy=agent is None
            )
        return await call_next(request)


def _client(session: Session, settings: Settings) -> TestClient:
    app = FastAPI()
    app.add_middleware(PrincipalInjector)
    app.include_router(strategies.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def _strategy(
    session: Session,
    *,
    status: str = "paused",
    params: dict[str, Any] | None = None,
    plugin_version: str | None = None,
    created_by_owner: str | None = None,
) -> StrategyRow:
    row = StrategyRow(
        id="strategy-1",
        name="dca",
        chain=CHAIN,
        token_address=TOKEN,
        token_symbol="TEST",
        kind="dca",
        params=dict(PARAMS) if params is None else params,
        plugin_version=plugin_version,
        status=status,
        created_by_owner=created_by_owner,
    )
    session.add(row)
    session.commit()
    return row


def _evidence(
    session: Session, strategy: StrategyRow, *, ended: datetime | None = None
) -> tuple[str, datetime, datetime]:
    ended = ended or datetime.now(UTC) - timedelta(hours=1)
    started = ended - timedelta(days=2)
    session.add(BacktestRow(id="backtest-1", strategy_id=strategy.id, request={}, result={}))
    session.add(
        PaperOrderRow(
            id="order-1",
            idempotency_key="key-1",
            chain=CHAIN,
            token_address=TOKEN,
            side="buy",
            amount_usd=Decimal("10"),
            status="filled",
            strategy_id=strategy.id,
            filled_at=started + timedelta(hours=1),
        )
    )
    session.commit()
    return "backtest-1", started, ended


def _arm_body(
    strategy: StrategyRow,
    backtest_id: str,
    started: datetime,
    ended: datetime,
    **overrides: Any,
) -> dict[str, Any]:
    graph_hash, template_version = approval_identity(
        strategy.kind, strategy.params or {}, strategy.plugin_version
    )
    body: dict[str, Any] = {
        "notional_cap_usd": "250",
        "max_positions": 2,
        "daily_loss_limit_usd": "50",
        "approval_mode": "auto",
        "backtest_id": backtest_id,
        "paper_forward_started_at": started.isoformat(),
        "paper_forward_ended_at": ended.isoformat(),
        "graph_hash": graph_hash,
        "template_version": template_version,
    }
    body.update(overrides)
    return body


PERSON = {"x-principal": "person-1"}


def test_a_created_strategy_is_persisted_paused(client_for: Any, session: Session) -> None:
    client: TestClient = client_for(strategies.router)
    created = client.post(
        "/api/v1/strategies",
        json={
            "name": "new",
            "chain": CHAIN,
            "token_address": TOKEN,
            "token_symbol": "TEST",
            "kind": "dca",
            "params": PARAMS,
        },
    )

    assert created.status_code == 201, created.text
    assert created.json()["status"] == "paused"

    # A caller cannot ask for an active row: arming is the only way to make it run.
    active = client.post(
        "/api/v1/strategies",
        json={
            "name": "new",
            "chain": CHAIN,
            "token_address": TOKEN,
            "token_symbol": "TEST",
            "kind": "dca",
            "params": PARAMS,
            "status": "active",
        },
    )
    assert active.status_code == 422


def test_resuming_without_an_arming_is_refused(
    client_for: Any, session: Session, settings: Settings
) -> None:
    strategy = _strategy(session)
    client = _client(session, settings)

    response = client.patch(
        f"/api/v1/strategies/{strategy.id}", json={"status": "active"}, headers=PERSON
    )

    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "ARMING_REQUIRED"


def test_a_person_arms_the_exact_strategy_with_its_evidence(
    session: Session, settings: Settings
) -> None:
    strategy = _strategy(session)
    backtest_id, started, ended = _evidence(session, strategy)
    client = _client(session, settings)

    response = client.post(
        f"/api/v1/strategies/{strategy.id}/arm",
        json=_arm_body(strategy, backtest_id, started, ended),
        headers=PERSON,
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == "active"
    session.expire_all()
    arming = session.get(StrategyArmingRow, strategy.id)
    assert arming is not None
    assert arming.notional_cap_usd == Decimal("250")
    assert arming.max_positions == 2
    assert arming.daily_loss_limit_usd == Decimal("50")
    assert arming.backtest_id == "backtest-1"
    assert arming.approved_by_kind == "human"
    assert session.get(StrategyRow, strategy.id).status == "active"


def test_an_agent_key_cannot_arm(session: Session, settings: Settings) -> None:
    strategy = _strategy(session, created_by_owner="hermes")
    backtest_id, started, ended = _evidence(session, strategy)
    client = _client(session, settings)

    response = client.post(
        f"/api/v1/strategies/{strategy.id}/arm",
        json=_arm_body(strategy, backtest_id, started, ended),
        headers={"x-principal": "hermes", "x-agent-key": "agent-key-1"},
    )

    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "APPROVAL_REQUIRES_PERSON"
    assert session.get(StrategyArmingRow, strategy.id) is None


def test_the_approval_must_name_this_strategys_backtest(
    session: Session, settings: Settings
) -> None:
    strategy = _strategy(session)
    _backtest_id, started, ended = _evidence(session, strategy)
    session.add(BacktestRow(id="other-backtest", strategy_id="another-strategy"))
    session.commit()
    client = _client(session, settings)

    response = client.post(
        f"/api/v1/strategies/{strategy.id}/arm",
        json=_arm_body(strategy, "other-backtest", started, ended),
        headers=PERSON,
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "BACKTEST_NOT_LINKED"


def test_an_unfinished_paper_forward_window_is_refused(
    session: Session, settings: Settings
) -> None:
    strategy = _strategy(session)
    future = datetime.now(UTC) + timedelta(days=1)
    backtest_id, started, _ended = _evidence(session, strategy)
    client = _client(session, settings)

    response = client.post(
        f"/api/v1/strategies/{strategy.id}/arm",
        json=_arm_body(strategy, backtest_id, started, future),
        headers=PERSON,
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "PAPER_FORWARD_INCOMPLETE"


def test_the_approval_must_name_the_exact_graph_hash(session: Session, settings: Settings) -> None:
    strategy = _strategy(session)
    backtest_id, started, ended = _evidence(session, strategy)
    client = _client(session, settings)

    response = client.post(
        f"/api/v1/strategies/{strategy.id}/arm",
        json=_arm_body(strategy, backtest_id, started, ended, graph_hash="0" * 64),
        headers=PERSON,
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "ARMING_STALE"


def test_the_approval_must_name_the_exact_template_version(
    session: Session, settings: Settings
) -> None:
    strategy = _strategy(session)
    backtest_id, started, ended = _evidence(session, strategy)
    client = _client(session, settings)

    response = client.post(
        f"/api/v1/strategies/{strategy.id}/arm",
        json=_arm_body(strategy, backtest_id, started, ended, template_version="dca:99"),
        headers=PERSON,
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "ARMING_STALE"


def test_editing_an_armed_strategy_makes_the_arming_stale(
    session: Session, settings: Settings
) -> None:
    strategy = _strategy(session)
    backtest_id, started, ended = _evidence(session, strategy)
    client = _client(session, settings)
    armed = client.post(
        f"/api/v1/strategies/{strategy.id}/arm",
        json=_arm_body(strategy, backtest_id, started, ended),
        headers=PERSON,
    )
    assert armed.status_code == 200, armed.text

    edited = client.patch(
        f"/api/v1/strategies/{strategy.id}",
        json={"params": {**PARAMS, "order_usd": "25"}},
        headers=PERSON,
    )
    assert edited.status_code == 200, edited.text
    resumed = client.patch(
        f"/api/v1/strategies/{strategy.id}", json={"status": "active"}, headers=PERSON
    )

    assert resumed.status_code == 409
    assert resumed.json()["detail"]["code"] == "ARMING_STALE"


AGENT = {"x-principal": "hermes", "x-agent-key": "agent-key-1"}


class FakeDex:
    """A fresh, liquid pair so a manual cycle reaches its decision, not a data gate."""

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


class FakeExecutor:
    def __init__(self) -> None:
        self.requests: list[Any] = []

    async def place_order(self, request: Any) -> str:
        self.requests.append(request)
        return "order-run-1"


def _run_client(session: Session, settings: Settings, executor: FakeExecutor) -> TestClient:
    client = _client(session, settings)
    client.app.state.order_executor = executor  # type: ignore[attr-defined]
    client.app.dependency_overrides[get_dexscreener] = lambda: FakeDex()  # type: ignore[attr-defined]
    return client


def _agent_mode(session: Session, user: str = "hermes", mode: str = "auto") -> None:
    """The agent's mode, so the configure gate is not what refuses the call."""
    session.add(
        AgentPermissionModeRow(
            user_id=user,
            mode=mode,
            updated_by_kind="human",
            updated_by_id="person-1",
        )
    )
    session.commit()


def test_an_agent_run_of_a_paused_strategy_is_held_not_executed(
    session: Session, settings: Settings
) -> None:
    strategy = _strategy(session, created_by_owner="hermes")
    _agent_mode(session)
    executor = FakeExecutor()
    client = _run_client(session, settings, executor)

    response = client.post(f"/api/v1/strategies/{strategy.id}/run", headers=AGENT)

    # An agent key never turns a pause into a manual force; only a person may run one.
    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "PAUSED"
    assert executor.requests == []


def test_confirm_mode_is_refused_at_arming_with_a_reason_code(
    session: Session, settings: Settings
) -> None:
    strategy = _strategy(session)
    backtest_id, started, ended = _evidence(session, strategy)
    client = _client(session, settings)

    response = client.post(
        f"/api/v1/strategies/{strategy.id}/arm",
        json=_arm_body(strategy, backtest_id, started, ended, approval_mode="confirm"),
        headers=PERSON,
    )

    # Nothing creates an approval row for a confirm hold, so the mode is refused now
    # rather than held forever.
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "APPROVAL_MODE_UNSUPPORTED"
    assert session.get(StrategyArmingRow, strategy.id) is None


def test_an_agent_may_pause_but_not_resume(session: Session, settings: Settings) -> None:
    """Pause is risk-reducing, so it is the agent's halt; resume is the person's.

    docs/AGENT-INTEGRATION.md names ``ezchain_pause_strategy`` as an agent's halt, and
    resume already requires a person at the arming gate. This pins both halves: an
    agent key turns an active strategy off, and cannot turn it back on.
    """
    strategy = _strategy(session, status="active", created_by_owner="hermes")
    _agent_mode(session)
    client = _client(session, settings)

    paused = client.patch(
        f"/api/v1/strategies/{strategy.id}", json={"status": "paused"}, headers=AGENT
    )

    assert paused.status_code == 200, paused.text
    session.expire_all()
    assert session.get(StrategyRow, strategy.id).status == "paused"

    resumed = client.patch(
        f"/api/v1/strategies/{strategy.id}", json={"status": "active"}, headers=AGENT
    )
    assert resumed.status_code == 403
    assert resumed.json()["detail"]["code"] == "APPROVAL_REQUIRES_PERSON"
    session.expire_all()
    assert session.get(StrategyRow, strategy.id).status == "paused"


def test_an_agent_cannot_resume_or_disarm_an_armed_strategy(
    session: Session, settings: Settings
) -> None:
    strategy = _strategy(session, created_by_owner="hermes")
    _agent_mode(session)
    backtest_id, started, ended = _evidence(session, strategy)
    client = _client(session, settings)
    armed = client.post(
        f"/api/v1/strategies/{strategy.id}/arm",
        json=_arm_body(strategy, backtest_id, started, ended),
        headers=PERSON,
    )
    assert armed.status_code == 200, armed.text
    session.expire_all()
    row = session.get(StrategyRow, strategy.id)
    assert row is not None
    row.status = "paused"
    session.commit()

    resumed = client.patch(
        f"/api/v1/strategies/{strategy.id}", json={"status": "active"}, headers=AGENT
    )
    assert resumed.status_code == 403
    assert resumed.json()["detail"]["code"] == "APPROVAL_REQUIRES_PERSON"

    disarmed = client.delete(f"/api/v1/strategies/{strategy.id}/arming", headers=AGENT)
    assert disarmed.status_code == 403
    assert disarmed.json()["detail"]["code"] == "APPROVAL_REQUIRES_PERSON"
    session.expire_all()
    assert session.get(StrategyArmingRow, strategy.id) is not None
    assert session.get(StrategyRow, strategy.id).status == "paused"


def test_a_person_disarms_and_the_strategy_stops(session: Session, settings: Settings) -> None:
    strategy = _strategy(session, created_by_owner="hermes")
    backtest_id, started, ended = _evidence(session, strategy)
    client = _client(session, settings)
    armed = client.post(
        f"/api/v1/strategies/{strategy.id}/arm",
        json=_arm_body(strategy, backtest_id, started, ended),
        headers=PERSON,
    )
    assert armed.status_code == 200, armed.text

    response = client.delete(f"/api/v1/strategies/{strategy.id}/arming", headers=PERSON)

    assert response.status_code == 204, response.text
    session.expire_all()
    assert session.get(StrategyArmingRow, strategy.id) is None
    assert session.get(StrategyRow, strategy.id).status == "paused"
