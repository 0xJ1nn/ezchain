# SPDX-License-Identifier: AGPL-3.0-or-later
"""The supervisor runs only the fixed roles, each inside its own scope, budget and trace.

A run is one parent session and one child session per role. The children share the one
MCP egress the supervisor was handed, but each sees only its own allowlist intersected with
the server's list, and no child can approve an order or change a mode.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from agent_helpers import (
    ACCOUNT,
    ACCOUNT_RESULT,
    APPROVALS,
    FakeMcp,
    FakeModel,
    FixedClock,
    make_limits,
    tool,
)

from ezchain_agent_runtime import (
    FIXED_ROLES,
    ROLE_SPECS,
    Answer,
    BudgetLimits,
    ModelTurn,
    OneShotPermission,
    RoleSpec,
    RoleToolbox,
    SessionState,
    StandingPermissionRefused,
    StopReason,
    Supervisor,
    TeamBudget,
    TeamLimits,
    ToolCall,
    ToolOutOfScope,
    ToolResult,
    TraceEventKind,
)

APPROVE = tool("ezchain_approve_order")
SET_MODE = tool("ezchain_set_mode")
PLACE_ORDER = tool("ezchain_place_order")
LIST_APPROVALS = tool("ezchain_list_approvals")

APPROVALS_RESULT = ToolResult(tool=APPROVALS.name, data=[])


def _answer() -> ModelTurn:
    return ModelTurn(answer=Answer(summary="nothing to report"))


def _roles(
    name: str,
    *,
    allowlist: frozenset[str] | None = None,
    limits: BudgetLimits | None = None,
    permissions: tuple[OneShotPermission, ...] = (),
) -> tuple[RoleSpec, ...]:
    out: list[RoleSpec] = []
    for spec in ROLE_SPECS:
        if spec.name == name:
            out.append(
                RoleSpec(
                    name=name,
                    allowlist=spec.allowlist if allowlist is None else allowlist,
                    limits=spec.limits if limits is None else limits,
                    permissions=permissions,
                )
            )
        else:
            out.append(spec)
    return tuple(out)


def _call(name: str, call_id: str = "c1") -> ModelTurn:
    return ModelTurn(tool_calls=(ToolCall(id=call_id, name=name, arguments={}),))


def test_a_run_produces_one_parent_trace_and_one_child_trace_per_role() -> None:
    models: dict[str, FakeModel] = {}

    def make(role: str) -> FakeModel:
        models[role] = FakeModel([_answer()])
        return models[role]

    outcome = Supervisor(
        model_factory=make,
        toolbox=FakeMcp(),
        clock=FixedClock(),
    ).run("plan the next step")

    assert tuple(child.role for child in outcome.children) == FIXED_ROLES
    assert outcome.state is SessionState.DONE
    assert outcome.trace[0].kind is TraceEventKind.SESSION_START
    assert outcome.trace[-1].kind is TraceEventKind.OUTCOME
    assert all(event.session_id == outcome.parent_session_id for event in outcome.trace)

    child_sessions = {child.outcome.session_id for child in outcome.children}
    assert len(child_sessions) == len(FIXED_ROLES)
    assert outcome.parent_session_id not in child_sessions
    for child in outcome.children:
        assert child.trace[0].kind is TraceEventKind.SESSION_START
        assert child.trace[-1].kind is TraceEventKind.OUTCOME
        assert all(event.session_id == child.outcome.session_id for event in child.trace)
    assert set(models) == set(FIXED_ROLES)


def test_a_child_sees_only_its_allowlist_intersected_with_the_server_list() -> None:
    mcp = FakeMcp(
        tools=(ACCOUNT, APPROVALS),
        results={ACCOUNT.name: ACCOUNT_RESULT, APPROVALS.name: APPROVALS_RESULT},
    )
    research = FakeModel([_call(ACCOUNT.name), _answer()])

    def make(role: str) -> FakeModel:
        return research if role == "research" else FakeModel([_answer()])

    Supervisor(
        model_factory=make,
        toolbox=mcp,
        roles=_roles(
            "research",
            allowlist=frozenset({ACCOUNT.name, "ezchain_not_offered_by_the_server"}),
        ),
        clock=FixedClock(),
    ).run("read what you may")

    offered = {item["name"] for item in research.requests[0].tools}
    assert offered == {ACCOUNT.name}
    # The egress is shared: the one MCP object saw the child's call.
    assert [name for name, _ in mcp.calls] == [ACCOUNT.name]


def test_a_child_cannot_approve_an_order_or_change_a_mode() -> None:
    mcp = FakeMcp(
        tools=(ACCOUNT, APPROVE, SET_MODE, PLACE_ORDER, LIST_APPROVALS),
        results={ACCOUNT.name: ACCOUNT_RESULT},
    )
    roles = _roles(
        "research",
        allowlist=frozenset(
            {ACCOUNT.name, APPROVE.name, SET_MODE.name, PLACE_ORDER.name, LIST_APPROVALS.name}
        ),
    )
    model = FakeModel([_call(APPROVE.name), _answer()])

    def make(role: str) -> FakeModel:
        return model if role == "research" else FakeModel([_answer()])

    outcome = Supervisor(
        model_factory=make,
        toolbox=mcp,
        roles=roles,
        clock=FixedClock(),
    ).run("approve my order")

    offered = {item["name"] for item in model.requests[0].tools}
    assert offered == {ACCOUNT.name, LIST_APPROVALS.name}
    assert APPROVE.name not in offered
    assert SET_MODE.name not in offered
    assert PLACE_ORDER.name not in offered

    research = next(child for child in outcome.children if child.role == "research")
    assert research.outcome.reason is StopReason.TOOL_OUT_OF_SCOPE
    assert mcp.calls == []


def test_a_standing_permission_is_refused() -> None:
    with pytest.raises(StandingPermissionRefused):
        OneShotPermission(tool=ACCOUNT.name, uses=2)
    with pytest.raises(StandingPermissionRefused):
        OneShotPermission(tool=ACCOUNT.name, uses=0)
    assert OneShotPermission(tool=ACCOUNT.name).uses == 1


def test_a_permission_allows_exactly_one_call() -> None:
    mcp = FakeMcp(tools=(ACCOUNT,), results={ACCOUNT.name: ACCOUNT_RESULT})
    box = RoleToolbox(
        mcp,
        allowlist=frozenset(),
        permissions=(OneShotPermission(tool=ACCOUNT.name),),
    )

    assert box.call_tool(ACCOUNT.name, {}) == ACCOUNT_RESULT
    with pytest.raises(ToolOutOfScope):
        box.call_tool(ACCOUNT.name, {})
    assert [name for name, _ in mcp.calls] == [ACCOUNT.name]


def test_each_child_stays_inside_its_own_budget() -> None:
    roles = _roles("research", limits=make_limits(session_turns=1))
    calls = _call(ACCOUNT.name)

    def make(role: str) -> FakeModel:
        if role == "research":
            return FakeModel([calls, calls, _answer()])
        return FakeModel([_answer()])

    outcome = Supervisor(
        model_factory=make,
        toolbox=FakeMcp(results={ACCOUNT.name: ACCOUNT_RESULT}),
        roles=roles,
        clock=FixedClock(),
    ).run("work")

    research = next(child for child in outcome.children if child.role == "research")
    assert research.outcome.state is SessionState.STOPPED
    assert research.outcome.reason is StopReason.SESSION_TURNS_EXHAUSTED
    assert research.outcome.usage.turns == 1
    others = [child for child in outcome.children if child.role != "research"]
    assert all(child.outcome.state is SessionState.DONE for child in others)
    assert outcome.state is SessionState.STOPPED


def test_only_the_fixed_roles_can_run() -> None:
    with pytest.raises(ValueError):
        Supervisor(
            model_factory=lambda role: FakeModel([_answer()]),
            toolbox=FakeMcp(),
            roles=(
                RoleSpec(
                    name="hacker",
                    allowlist=frozenset(),
                    limits=make_limits(),
                ),
            ),
            clock=FixedClock(),
        )


def test_one_team_cap_stops_the_children_that_share_it() -> None:
    team = TeamBudget(TeamLimits(turns=1, tokens=10_000, cost_usd=Decimal("1")))

    outcome = Supervisor(
        model_factory=lambda role: FakeModel([_answer()]),
        toolbox=FakeMcp(),
        team=team,
        clock=FixedClock(),
    ).run("plan")

    assert team.used.turns == 1
    assert outcome.state is SessionState.STOPPED
    assert outcome.reason is StopReason.TEAM_TURNS_EXHAUSTED
    stopped = [child for child in outcome.children if child.outcome.state is SessionState.STOPPED]
    assert [child.role for child in stopped] == list(FIXED_ROLES[1:])
    assert all(child.outcome.reason is StopReason.TEAM_TURNS_EXHAUSTED for child in stopped)


def test_the_billed_identifier_is_recorded_once_per_role() -> None:
    billed: list[tuple[str, str]] = []
    model_ids = {role: "ollama/llama3.2" for role in FIXED_ROLES}

    Supervisor(
        model_factory=lambda role: FakeModel([_answer()]),
        toolbox=FakeMcp(),
        billing=lambda role, model_id: billed.append((role, model_id)),
        model_ids=model_ids,
        clock=FixedClock(),
    ).run("plan")

    assert billed == [(role, "ollama/llama3.2") for role in FIXED_ROLES]


def test_billing_needs_one_model_id_per_role() -> None:
    with pytest.raises(ValueError):
        Supervisor(
            model_factory=lambda role: FakeModel([_answer()]),
            toolbox=FakeMcp(),
            billing=lambda role, model_id: None,
            model_ids={"research": "ollama/llama3.2"},
            clock=FixedClock(),
        )


def test_the_child_trace_names_the_model_it_is_billed_for() -> None:
    model_ids = {role: "ollama/llama3.2" for role in FIXED_ROLES}

    outcome = Supervisor(
        model_factory=lambda role: FakeModel([_answer()]),
        toolbox=FakeMcp(),
        billing=lambda role, model_id: None,
        model_ids=model_ids,
        clock=FixedClock(),
    ).run("plan")

    starts = [child.trace[0] for child in outcome.children]
    assert all(event.kind is TraceEventKind.SESSION_START for event in starts)
    assert all(event.fields["model_id"] == "ollama/llama3.2" for event in starts)
