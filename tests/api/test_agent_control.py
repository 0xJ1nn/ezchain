# SPDX-License-Identifier: AGPL-3.0-or-later
"""The operator's agent control plane: persisted, attributed and operator-only.

The API writes the same flag a running session reads before its next model turn and tool
call, so one arm reaches every session process and survives a restart. The trace names the
operator, and an agent key - even an ``admin`` one - can neither arm nor release it.
"""

from __future__ import annotations

import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from tests.agent_runtime.agent_helpers import (
    ACCOUNT,
    ACCOUNT_RESULT,
    FakeMcp,
    FakeModel,
    FixedClock,
    make_limits,
)
from tests.harness.helpers import provide

from ezchain_agent_runtime import (
    AgentLoop,
    ControlPlane,
    MemoryTraceLog,
    ModelTurn,
    Operator,
    SessionState,
    StopReason,
    ToolCall,
    TraceEventKind,
)
from ezchain_agent_runtime.controlplane import ARMED_BY_KEY
from ezchain_api import db
from ezchain_api.auth import BearerAuthMiddleware
from ezchain_api.config import Settings, get_settings
from ezchain_api.deps import get_session
from ezchain_api.models import SystemFlagRow
from ezchain_api.routers import system
from ezchain_api.services import api_keys
from ezchain_api.services.agent_control import (
    CONTROL_PLANE_KEY,
    ControlPlaneFlagStore,
    control_plane,
    read_agent_control,
)
from ezchain_harness import ExitCode, cli

REMOTE_PEER = ("203.0.113.9", 50000)
TOKEN_HEADER = {"authorization": "Bearer deployment-token"}


@pytest.fixture
def key_factory(engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@pytest.fixture
def protected_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "api_token": SecretStr("deployment-token"),
            "api_key_pepper": SecretStr("pepper-for-tests"),
        }
    )


def make_client(
    settings: Settings,
    session: Session,
    key_factory: sessionmaker[Session] | None = None,
) -> TestClient:
    app = FastAPI()
    app.add_middleware(
        BearerAuthMiddleware,
        settings=settings,
        session_factory=key_factory,
    )
    app.include_router(system.router)
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app, client=REMOTE_PEER)


def _key(
    factory: sessionmaker[Session],
    *,
    scopes: list[str],
    subject: str = "hermes",
) -> str:
    with factory() as session:
        _, token = api_keys.create_key(
            session,
            subject=subject,
            scopes=scopes,
            expires_in_days=30,
            pepper="pepper-for-tests",
        )
    return token


# --- the signal and its persistence ----------------------------------------


def test_absent_flag_reads_released_without_writing(client_for, session: Session) -> None:
    client: TestClient = client_for(system.router)

    response = client.get("/api/v1/system/agent-control")

    assert response.status_code == 200
    assert response.json() == {
        "armed": False,
        "reason": None,
        "armed_by": None,
        "updated_at": None,
    }
    assert session.get(SystemFlagRow, CONTROL_PLANE_KEY) is None


def test_post_persists_the_signal_and_survives_a_new_session(client_for, engine) -> None:
    client: TestClient = client_for(system.router)

    armed = client.post(
        "/api/v1/system/agent-control", json={"active": True, "reason": "desk halted"}
    )
    assert armed.status_code == 200
    body = armed.json()
    assert body["armed"] is True
    assert body["reason"] == "desk halted"
    assert body["armed_by"] == "operator"
    assert body["updated_at"] is not None

    # A brand-new session (as a restarted process would open) reads the persisted row.
    with sessionmaker(bind=engine, expire_on_commit=False)() as fresh:
        assert control_plane(fresh).armed is True
        assert control_plane(fresh).reason == "desk halted"

    released = client.post("/api/v1/system/agent-control", json={"active": False})
    assert released.status_code == 200
    assert released.json()["armed"] is False
    assert released.json()["armed_by"] is None
    with sessionmaker(bind=engine, expire_on_commit=False)() as fresh:
        assert control_plane(fresh).armed is False


def test_a_reader_never_observes_armed_without_attribution(client_for, session: Session) -> None:
    client: TestClient = client_for(system.router)

    client.post("/api/v1/system/agent-control", json={"active": True, "reason": "halt"})

    state = read_agent_control(session)
    assert state.armed is True
    assert state.armed_by == "operator"


# --- operator-only ---------------------------------------------------------


def test_the_deployment_token_arms_and_its_subject_is_recorded(
    protected_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    client = make_client(protected_settings, session, key_factory)

    response = client.post(
        "/api/v1/system/agent-control",
        json={"active": True, "reason": "halt"},
        headers=TOKEN_HEADER,
    )

    assert response.status_code == 200
    assert response.json()["armed"] is True
    assert response.json()["armed_by"] == "deployment"


@pytest.mark.parametrize("scopes", [["admin"], ["trade"], ["read"]])
def test_an_agent_key_can_neither_arm_nor_release(
    protected_settings: Settings,
    session: Session,
    key_factory: sessionmaker[Session],
    scopes: list[str],
) -> None:
    token = _key(key_factory, scopes=scopes)
    client = make_client(protected_settings, session, key_factory)
    headers = {"authorization": f"Bearer {token}"}

    for body in ({"active": True}, {"active": False}):
        response = client.post("/api/v1/system/agent-control", json=body, headers=headers)
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "FORBIDDEN"

    assert read_agent_control(session).armed is False


def test_an_admin_agent_key_is_refused_by_the_route_itself(
    protected_settings: Settings, session: Session, key_factory: sessionmaker[Session]
) -> None:
    """Admin reaches the route; the route still refuses because the key is the agent's."""
    token = _key(key_factory, scopes=["admin"])
    client = make_client(protected_settings, session, key_factory)

    response = client.post(
        "/api/v1/system/agent-control",
        json={"active": True},
        headers={"authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403
    assert "operator-only" in response.json()["detail"]["message"]


def test_arming_without_a_token_is_401(protected_settings: Settings, session: Session) -> None:
    client = make_client(protected_settings, session)

    assert client.post("/api/v1/system/agent-control", json={"active": True}).status_code == 401


# --- the arm reaches a running session -------------------------------------


def _arm_events(trace: MemoryTraceLog, session_id: str) -> list:
    return [
        event
        for event in trace.read(session_id)
        if event.kind is TraceEventKind.KILL_SWITCH and event.fields["armed"]
    ]


def _loop(
    session: Session,
    model: FakeModel,
    mcp: FakeMcp,
    trace: MemoryTraceLog,
) -> AgentLoop:
    return AgentLoop(
        model=model,
        toolbox=mcp,
        limits=make_limits(),
        kill_switch=control_plane(session).reader(),
        clock=FixedClock(),
        trace=trace,
    )


TWO_CALLS = ModelTurn(
    tool_calls=(
        ToolCall(id="c1", name=ACCOUNT.name, arguments={}),
        ToolCall(id="c2", name=ACCOUNT.name, arguments={}),
    )
)


def test_an_arm_from_the_api_stops_before_the_next_tool_call(client_for, session: Session) -> None:
    client: TestClient = client_for(system.router)
    trace = MemoryTraceLog()

    def arm_on_first_call(name: str, _arguments: object) -> None:
        if name == ACCOUNT.name:
            response = client.post(
                "/api/v1/system/agent-control", json={"active": True, "reason": "halt"}
            )
            assert response.status_code == 200

    mcp = FakeMcp(results={ACCOUNT.name: ACCOUNT_RESULT}, on_call=arm_on_first_call)
    outcome = _loop(session, FakeModel([TWO_CALLS]), mcp, trace).run("go")

    assert outcome.state is SessionState.STOPPED
    assert outcome.reason is StopReason.KILL_SWITCH_ARMED
    assert [name for name, _ in mcp.calls] == [ACCOUNT.name]
    armed = _arm_events(trace, outcome.session_id)
    assert armed
    assert armed[-1].fields["armed_by"] == "operator"
    assert armed[-1].fields["reason"] == "halt"


def test_an_arm_from_the_api_stops_before_the_next_model_turn(client_for, session: Session) -> None:
    client: TestClient = client_for(system.router)
    trace = MemoryTraceLog()
    model = FakeModel([ModelTurn(tool_calls=(ToolCall(id="c1", name=ACCOUNT.name, arguments={}),))])

    def arm_on_first_call(name: str, _arguments: object) -> None:
        if name == ACCOUNT.name:
            assert (
                client.post(
                    "/api/v1/system/agent-control", json={"active": True, "reason": "halt"}
                ).status_code
                == 200
            )

    mcp = FakeMcp(results={ACCOUNT.name: ACCOUNT_RESULT}, on_call=arm_on_first_call)
    outcome = _loop(session, model, mcp, trace).run("go")

    assert outcome.state is SessionState.STOPPED
    assert outcome.reason is StopReason.KILL_SWITCH_ARMED
    assert len(model.requests) == 1


def test_the_shipped_command_reads_the_persisted_arm_itself(
    client_for,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
) -> None:
    """The harness builds its switch from the API factory, not from the test.

    The session starts through ``ezchain-harness`` (``cli.main``) with
    ``--control-plane`` pointing at the API's own factory over a database; an arm through
    the API during the first tool call stops the loop before the second tool call and
    before the next model turn.
    """
    url = f"sqlite+pysqlite:///{tmp_path / 'control.db'}"
    monkeypatch.setenv("EZCHAIN_DATABASE_URL", url)
    get_settings.cache_clear()
    db.engine.cache_clear()
    db.session_factory.cache_clear()
    try:
        db.Base.metadata.create_all(db.engine())
        factory = db.session_factory()
        with factory() as api_session:
            client = client_for(system.router, overrides={get_session: lambda: api_session})
            model = FakeModel([TWO_CALLS])

            def arm_on_first_call(name: str, _arguments: object) -> None:
                if name == ACCOUNT.name:
                    response = client.post(
                        "/api/v1/system/agent-control",
                        json={"active": True, "reason": "halt"},
                    )
                    assert response.status_code == 200

            mcp = FakeMcp(results={ACCOUNT.name: ACCOUNT_RESULT}, on_call=arm_on_first_call)
            model_spec, toolbox_spec = provide(model, mcp)
            code = cli.main(
                [
                    "--prompt",
                    "go",
                    "--model",
                    model_spec,
                    "--toolbox",
                    toolbox_spec,
                    "--control-plane",
                    "ezchain_api.services.agent_control:session_kill_switch",
                ]
            )

        assert code == ExitCode.STOPPED
        assert [name for name, _ in mcp.calls] == [ACCOUNT.name]
        assert len(model.requests) == 1
        assert "end KILL_SWITCH_ARMED state=stopped" in capsys.readouterr().out
    finally:
        db.engine().dispose()
        db.engine.cache_clear()
        db.session_factory.cache_clear()
        get_settings.cache_clear()


def test_a_concurrent_release_cannot_leave_the_store_armed_without_attribution(
    tmp_path,
) -> None:
    """Reproduce the interleaving key-by-key writes allowed: a release inside an arm.

    The arm's commit pauses right after the payload that names the operator, and a
    release from its own session runs while it waits. An atomic write ends released (the
    release lands after the whole arm); key-by-key writes would set ``armed`` again
    afterwards and leave it armed with no attribution.
    """
    engine = create_engine(
        f"sqlite+pysqlite:///{tmp_path / 'race.db'}",
        connect_args={"check_same_thread": False},
    )
    db.Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    attribution_written = threading.Event()
    release_done = threading.Event()

    class PausingStore(ControlPlaneFlagStore):
        def _pause_after(self, payload: dict[str, object]) -> None:
            if ARMED_BY_KEY in payload and not attribution_written.is_set():
                attribution_written.set()
                assert release_done.wait(timeout=5)

        def _write(self, payload: dict[str, object]) -> None:  # the key-by-key path
            super()._write(payload)
            self._pause_after(payload)

        def replace(self, payload: dict[str, object]) -> None:  # the atomic path
            super().replace(payload)
            self._pause_after(payload)

    def release_from_another_session() -> None:
        try:
            assert attribution_written.wait(timeout=5)
            with factory() as session:
                ControlPlane(ControlPlaneFlagStore(session)).release(Operator("bob"))
        finally:
            release_done.set()

    racer = threading.Thread(target=release_from_another_session)
    racer.start()
    with factory() as session:
        ControlPlane(PausingStore(session)).arm(Operator("alice"), "halt")
    racer.join(timeout=5)

    with factory() as session:
        state = ControlPlane(ControlPlaneFlagStore(session))
        assert not state.armed or state.armed_by == "alice"
    engine.dispose()
