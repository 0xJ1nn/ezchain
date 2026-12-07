# SPDX-License-Identifier: AGPL-3.0-or-later
"""The team cap is one parent budget the child sessions draw from.

The daily ledger stays the day's spend for one agent; the team budget is the run's parent
cap. It is owned by the run that created it, not a process-global, so two teams in one
process cannot spend each other's cap, and a child that reaches it stops with a typed
reason instead of continuing.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from agent_helpers import ACCOUNT, ACCOUNT_RESULT, FakeMcp, FakeModel, FixedClock, make_limits

from ezchain_agent_runtime import (
    AgentLoop,
    Answer,
    ModelTurn,
    ModelUsage,
    SessionState,
    StopReason,
    TeamBudget,
    TeamLimits,
)


def _loop(
    limits: dict[str, Any],
    model: FakeModel,
    *,
    team: TeamBudget,
    clock: FixedClock | None = None,
) -> AgentLoop:
    return AgentLoop(
        model=model,
        toolbox=FakeMcp(results={ACCOUNT.name: ACCOUNT_RESULT}),
        limits=make_limits(**limits),
        team=team,
        clock=clock or FixedClock(),
    )


def _cost_model(cost: Decimal) -> FakeModel:
    return FakeModel(
        [ModelTurn(answer=Answer(summary="nothing to report"), usage=ModelUsage(cost_usd=cost))]
    )


def test_a_child_that_crosses_the_team_cap_stops_with_a_typed_reason() -> None:
    team = TeamBudget(TeamLimits(turns=10, tokens=1_000, cost_usd=Decimal("0.25")))
    first = _loop({}, _cost_model(Decimal("0.20")), team=team).run("hello")
    assert first.state is SessionState.DONE

    second = _loop({}, _cost_model(Decimal("0.10")), team=team).run("hello")

    assert second.state is SessionState.STOPPED
    assert second.reason is StopReason.TEAM_COST_EXHAUSTED
    assert second.answer is None
    assert team.used.cost_usd == Decimal("0.30")


def test_a_spent_team_cap_refuses_before_the_next_model_call() -> None:
    team = TeamBudget(TeamLimits(turns=1, tokens=1_000, cost_usd=Decimal("10")))
    _loop({}, _cost_model(Decimal("0.01")), team=team).run("hello")

    model = _cost_model(Decimal("0.01"))
    refused = _loop({}, model, team=team).run("hello again")

    assert refused.state is SessionState.STOPPED
    assert refused.reason is StopReason.TEAM_TURNS_EXHAUSTED
    assert model.requests == []


def test_the_team_cap_is_owned_by_the_run_not_a_process_global() -> None:
    first = TeamBudget(TeamLimits(turns=10, tokens=100, cost_usd=Decimal("1")))
    second = TeamBudget(TeamLimits(turns=10, tokens=100, cost_usd=Decimal("1")))

    first.consume(turns=1, cost_usd=Decimal("0.50"))

    assert second.used.turns == 0
    assert second.used.cost_usd == Decimal("0")


def test_a_negative_team_limit_is_refused() -> None:
    with pytest.raises(ValueError):
        TeamLimits(turns=-1, tokens=10, cost_usd=Decimal("1"))
    with pytest.raises(TypeError):
        TeamLimits(turns=1, tokens=10, cost_usd=1)  # type: ignore[arg-type]
