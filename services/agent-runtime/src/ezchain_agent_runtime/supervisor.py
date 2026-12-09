# SPDX-License-Identifier: AGPL-3.0-or-later
"""A bounded supervisor over the runtime's fixed team of agent roles.

The team is fixed: research, strategy, backtest, risk-review and setup, and nothing else.
Each child runs the ordinary :class:`~.loop.AgentLoop` with its own tool allowlist, its own
budget and its own trace, over the one MCP egress the supervisor was handed. The allowlist
is intersected with the server's own ``tools/list`` at session start, so a role can never
reach a tool the server did not offer for this key, and a child permission is one call:
a standing permission is refused when it is declared.

No child can approve an order or change a mode. That capability is filtered from every
child surface by action name even if a role's allowlist names it, because the child is an
untrusted worker: the person's approval and the mode switch stay outside the team.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import uuid4

from .budget import BudgetLimits, Clock, DailyLedger, TeamBudget, Usage, utcnow
from .killswitch import InMemoryKillSwitch, KillSwitch
from .loop import AgentLoop, RuntimeConfig, SessionOutcome
from .mcp import McpTool, McpToolbox, ToolOutOfScope, ToolResult
from .model import ModelClient
from .session import Session, SessionEvent, SessionState, StopReason
from .trace import TraceEvent, TraceRecorder, TraceSink

FIXED_ROLES: tuple[str, ...] = ("research", "strategy", "backtest", "risk-review", "setup")

# One record per role, called before that role runs: ``(role, model_id)``. The harness's
# ``BillingLedger.record`` has this shape, so the supervisor records which identifier is
# billed per role without importing the provider registry it lives in.
BillingSink = Callable[[str, str], object]

# A child never approves an order, changes a mode, or arms the kill switch. The list is
# matched on the tool name's action, not its domain: ``ezchain_get_mode`` and
# ``ezchain_list_approvals`` are reads and stay reachable, ``ezchain_set_mode`` and
# ``ezchain_approve_order`` are not.
FORBIDDEN_ACTIONS: tuple[str, ...] = (
    "_approve",
    "_set_mode",
    "_arm",
    "_release",
    "_reload",
    "_place_order",
    "_cancel_order",
    "_submit_order",
)


def _is_forbidden(name: str) -> bool:
    return any(name.endswith(action) or f"{action}_" in name for action in FORBIDDEN_ACTIONS)


def _default_limits() -> BudgetLimits:
    return BudgetLimits(
        session_turns=8,
        session_tokens=10_000,
        session_cost_usd=Decimal("1"),
        daily_turns=50,
        daily_tokens=100_000,
        daily_cost_usd=Decimal("10"),
    )


class PermissionRefused(RuntimeError):
    """A child asked for a capability it was not granted."""


class StandingPermissionRefused(PermissionRefused):
    """A permission that would outlive one call was declared."""


@dataclass(frozen=True)
class OneShotPermission:
    """One extra tool call a role may make. Anything but exactly one call is standing."""

    tool: str
    uses: int = 1

    def __post_init__(self) -> None:
        if self.uses != 1:
            raise StandingPermissionRefused(
                f"{self.tool}: a child permission is one call, not {self.uses}"
            )


@dataclass(frozen=True)
class RoleSpec:
    name: str
    allowlist: frozenset[str]
    limits: BudgetLimits = field(default_factory=_default_limits)
    permissions: tuple[OneShotPermission, ...] = ()


ROLE_SPECS: tuple[RoleSpec, ...] = (
    RoleSpec(
        name="research",
        allowlist=frozenset(
            {
                "ezchain_list_markets",
                "ezchain_get_token",
                "ezchain_get_candles",
                "ezchain_market_trend",
                "ezchain_chart_spec",
                "ezchain_list_approvals",
            }
        ),
    ),
    RoleSpec(
        name="strategy",
        allowlist=frozenset(
            {
                "ezchain_list_markets",
                "ezchain_get_token",
                "ezchain_get_candles",
                "ezchain_market_trend",
                "ezchain_list_strategies",
                "ezchain_list_protection_profiles",
            }
        ),
    ),
    RoleSpec(
        name="backtest",
        allowlist=frozenset(
            {
                "ezchain_get_candles",
                "ezchain_market_trend",
                "ezchain_chart_spec",
                "ezchain_list_strategies",
            }
        ),
    ),
    RoleSpec(
        name="risk-review",
        allowlist=frozenset(
            {
                "ezchain_get_account",
                "ezchain_list_positions",
                "ezchain_get_state",
                "ezchain_list_approvals",
                "ezchain_list_protection_profiles",
            }
        ),
    ),
    RoleSpec(
        name="setup",
        allowlist=frozenset(
            {
                "ezchain_get_mode",
                "ezchain_get_agent_state",
                "ezchain_list_protection_profiles",
            }
        ),
    ),
)


class RoleToolbox:
    """One child's view of the shared egress: its allowlist, minus forbidden actions.

    The view is taken at session start from the server's own list. A tool outside the
    allowlist is refused; a one-shot permission admits exactly one call and is then spent.
    """

    def __init__(
        self,
        toolbox: McpToolbox,
        *,
        allowlist: frozenset[str],
        permissions: Sequence[OneShotPermission] = (),
    ) -> None:
        self._toolbox = toolbox
        self._allowlist = frozenset(allowlist)
        self._permissions = {
            permission.tool: permission for permission in permissions if permission.uses == 1
        }
        self._spent: set[str] = set()

    def list_tools(self) -> tuple[McpTool, ...]:
        offered: list[McpTool] = []
        for tool in self._toolbox.list_tools():
            if _is_forbidden(tool.name):
                continue
            if tool.name in self._allowlist or tool.name in self._permissions:
                offered.append(tool)
        return tuple(offered)

    def call_tool(self, name: str, arguments: Mapping[str, Any]) -> ToolResult:
        if name not in self._allowlist:
            if name in self._permissions and name not in self._spent:
                self._spent.add(name)
            else:
                raise ToolOutOfScope(name, tuple(tool.name for tool in self.list_tools()))
        return self._toolbox.call_tool(name, arguments)


@dataclass(frozen=True)
class ChildRun:
    role: str
    outcome: SessionOutcome
    trace: tuple[TraceEvent, ...]


@dataclass(frozen=True)
class SupervisorOutcome:
    parent_session_id: str
    state: SessionState
    reason: StopReason
    children: tuple[ChildRun, ...]
    trace: tuple[TraceEvent, ...]


class _CapturingSink:
    """The trace the supervisor reports, teeing to a caller-supplied sink when there is one."""

    def __init__(self, sink: TraceSink | None = None) -> None:
        self._sink = sink
        self._events: list[TraceEvent] = []

    @property
    def key(self) -> bytes | None:
        return None if self._sink is None else self._sink.key

    @property
    def events(self) -> tuple[TraceEvent, ...]:
        return tuple(self._events)

    def append(self, event: TraceEvent) -> None:
        if self._sink is not None:
            self._sink.append(event)
        self._events.append(event)


def _check_roles(roles: Sequence[RoleSpec]) -> tuple[RoleSpec, ...]:
    names = tuple(role.name for role in roles)
    if sorted(names) != sorted(FIXED_ROLES):
        raise ValueError(f"the supervisor runs exactly {FIXED_ROLES}, not {names}")
    return tuple(roles)


def _parent_result(children: Sequence[ChildRun]) -> tuple[SessionState, StopReason]:
    if all(child.outcome.state is SessionState.DONE for child in children):
        return SessionState.DONE, StopReason.COMPLETED
    failed = [child for child in children if child.outcome.state is SessionState.FAILED]
    if failed:
        return SessionState.FAILED, failed[0].outcome.reason
    stopped = [child for child in children if child.outcome.state is not SessionState.DONE]
    return SessionState.STOPPED, stopped[0].outcome.reason


class Supervisor:
    """Runs the fixed team once, one child per role, and traces the parent and each child."""

    def __init__(
        self,
        *,
        model_factory: Callable[[str], ModelClient],
        toolbox: McpToolbox,
        roles: Sequence[RoleSpec] = ROLE_SPECS,
        agent: str = "supervisor",
        clock: Clock = utcnow,
        trace: TraceSink | None = None,
        kill_switch: KillSwitch | None = None,
        session_id_factory: Callable[[], str] | None = None,
        team: TeamBudget | None = None,
        billing: BillingSink | None = None,
        model_ids: Mapping[str, str] | None = None,
    ) -> None:
        self._model_factory = model_factory
        self._toolbox = toolbox
        self._roles = _check_roles(roles)
        self._agent = agent
        self._clock = clock
        self._trace = trace
        self._kill_switch = kill_switch or InMemoryKillSwitch()
        self._session_id_factory = session_id_factory or (lambda: uuid4().hex)
        # One run-owned cap every role draws from, and one billing record per role.
        self._team = team
        self._billing = billing
        self._model_ids = dict(model_ids or {})
        if (billing is None) != (model_ids is None):
            raise ValueError("billing and model_ids are set together: one model id per role")
        if billing is not None and set(self._model_ids) != {role.name for role in self._roles}:
            raise ValueError(f"billing needs exactly one model id per role: {FIXED_ROLES}")

    def run(self, prompt: str) -> SupervisorOutcome:
        parent_id = self._session_id_factory()
        parent_session = Session(parent_id)
        parent_sink = _CapturingSink(self._trace)
        parent_recorder = TraceRecorder(session_id=parent_id, sink=parent_sink, clock=self._clock)
        parent_recorder.session_start(prompt=prompt)
        parent_session.fire(SessionEvent.START)

        children: list[ChildRun] = []
        totals = Usage()
        for role in self._roles:
            child_sink = _CapturingSink()
            model_id = self._model_ids.get(role.name, "unknown")
            if self._billing is not None:
                self._billing(role.name, model_id)
            loop = AgentLoop(
                model=self._model_factory(role.name),
                toolbox=RoleToolbox(
                    self._toolbox,
                    allowlist=role.allowlist,
                    permissions=role.permissions,
                ),
                limits=role.limits,
                daily=DailyLedger(agent=f"{self._agent}:{role.name}", clock=self._clock),
                team=self._team,
                kill_switch=self._kill_switch,
                clock=self._clock,
                config=RuntimeConfig(model_id=model_id),
                trace=child_sink,
            )
            outcome = loop.run(prompt)
            totals.add(
                turns=outcome.usage.turns,
                tokens=outcome.usage.tokens,
                cost_usd=outcome.usage.cost_usd,
            )
            children.append(ChildRun(role=role.name, outcome=outcome, trace=child_sink.events))

        state, reason = _parent_result(children)
        if state is SessionState.DONE:
            parent_session.fire(SessionEvent.FINISH)
        elif state is SessionState.FAILED:
            parent_session.fire(SessionEvent.FAIL)
        else:
            parent_session.fire(SessionEvent.STOP)
        parent_recorder.outcome(
            state=state,
            reason=reason,
            detail=f"roles: {', '.join(child.role for child in children)}",
            turns=totals.turns,
            tokens=totals.tokens,
            cost_usd=totals.cost_usd,
            numbers=0,
        )
        return SupervisorOutcome(
            parent_session_id=parent_id,
            state=state,
            reason=reason,
            children=tuple(children),
            trace=parent_sink.events,
        )


__all__ = [
    "FIXED_ROLES",
    "FORBIDDEN_ACTIONS",
    "ROLE_SPECS",
    "ChildRun",
    "OneShotPermission",
    "PermissionRefused",
    "RoleSpec",
    "RoleToolbox",
    "StandingPermissionRefused",
    "Supervisor",
    "SupervisorOutcome",
]
