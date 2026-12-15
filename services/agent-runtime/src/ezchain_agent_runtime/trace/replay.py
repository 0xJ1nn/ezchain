# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reading a session back out of its own events: verification, anchoring and replay.

:func:`replay` rebuilds a :class:`SessionSummary` from the events alone; :func:`summarize` builds
the same summary from the live ``SessionOutcome``, and the two are equal for every recording
because turns, tool calls, spend and the terminal verdict all come from the events.
:func:`replay_tool_calls` goes one step further: it re-issues each recorded tool call with the
recorded arguments and requires the recorded result, so a trace is checkable against a server
and not only readable.

Completeness is ``replay``'s job and not ``verify_events``': a prefix of a real trace verifies
clean, so replay is what refuses one that stops before its terminal outcome.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from ..mcp import McpToolbox
from ..session import SessionState, StopReason
from .codec import TraceIncomplete, TraceReplayMismatch, digest_json
from .events import (
    TraceAnchor,
    TraceEvent,
    TraceEventKind,
    verify_events,
)
from .redaction import redact

if TYPE_CHECKING:
    from ..loop import SessionOutcome


@dataclass(frozen=True)
class SessionSummary:
    """What a session did, reconstructed from its trace or read off the live outcome.

    ``tool_calls`` counts the calls that produced a tool result the model was shown (status
    ``ok`` or ``error``), which is what ``SessionOutcome.observations`` holds. A call the runtime
    refused before the server saw it, and one whose transport failed, appear in the trace with
    their own status and no observation — the summary counts what the session learned, the trace
    keeps everything it attempted.
    """

    session_id: str
    state: SessionState
    reason: StopReason
    detail: str | None
    turns: int
    tool_calls: int
    tool_errors: int
    tokens: int
    cost_usd: Decimal
    numbers: int


def _field(event: TraceEvent, name: str) -> Any:
    try:
        return event.fields[name]
    except KeyError:
        raise TraceIncomplete(f"event {event.sequence} ({event.kind}) has no {name!r}") from None


def _verdict(outcome: TraceEvent) -> tuple[SessionState, StopReason, str | None]:
    try:
        state = SessionState(_field(outcome, "state"))
    except ValueError as exc:
        raise TraceIncomplete(f"the recorded state is not a session state: {exc}") from exc
    if state is SessionState.RUNNING or state is SessionState.IDLE:
        raise TraceIncomplete(f"the recorded outcome has no verdict: {state.value}")
    reason = StopReason(_field(outcome, "reason"))
    detail = _field(outcome, "detail")
    if detail is not None and not isinstance(detail, str):
        raise TraceIncomplete("the recorded detail is not text")
    return state, reason, detail


def _spend(events: Iterable[TraceEvent]) -> tuple[int, int, Decimal, int, int]:
    turns = 0
    tokens = 0
    cost = Decimal(0)
    calls = 0
    errors = 0
    for event in events:
        if event.kind is TraceEventKind.TURN:
            turns += 1
            tokens += int(_field(event, "tokens"))
            cost += Decimal(str(_field(event, "cost_usd")))
        elif event.kind is TraceEventKind.TOOL_CALL:
            status = _field(event, "status")
            if status == "ok":
                calls += 1
            elif status == "error":
                calls += 1
                errors += 1
            elif status not in {"failed", "refused"}:
                raise TraceIncomplete(f"event {event.sequence} has an unknown status {status!r}")
    return turns, tokens, cost, calls, errors


def replay(
    events: Iterable[TraceEvent],
    *,
    key: bytes | None = None,
    anchor: TraceAnchor | None = None,
) -> SessionSummary:
    """Rebuild the session summary from the trace alone, after verifying the chain.

    The events must be a whole session, so a prefix that ends before its terminal outcome raises
    :class:`TraceIncomplete`, and an ``anchor`` catches a truncation that cuts before an outcome
    was ever written.
    """
    ordered = tuple(events)
    verify_events(ordered, key=key, anchor=anchor)
    if not ordered:
        raise TraceIncomplete("the trace has no events")
    outcomes = [i for i, event in enumerate(ordered) if event.kind is TraceEventKind.OUTCOME]
    if not outcomes:
        raise TraceIncomplete("the trace has no recorded outcome")
    if len(outcomes) > 1:
        raise TraceIncomplete("the trace has more than one recorded outcome")
    if outcomes[0] != len(ordered) - 1:
        raise TraceIncomplete("events were recorded after the outcome")

    outcome = ordered[outcomes[0]]
    state, reason, detail = _verdict(outcome)
    turns, tokens, cost, calls, errors = _spend(ordered)
    return SessionSummary(
        session_id=ordered[0].session_id,
        state=state,
        reason=reason,
        detail=detail,
        turns=turns,
        tool_calls=calls,
        tool_errors=errors,
        tokens=tokens,
        cost_usd=cost,
        numbers=int(_field(outcome, "numbers")),
    )


@dataclass(frozen=True)
class ReplayedCall:
    """One recorded tool call, re-issued. ``matches`` is None when there was no result.

    A call the runtime refused before the server saw it, and one whose transport failed,
    are recorded with their own status and no result: they are returned but not re-issued.
    """

    call_id: str
    tool: str
    arguments: Mapping[str, Any]
    status: str
    matches: bool | None


def _arguments(event: TraceEvent) -> Mapping[str, Any]:
    stored = _field(event, "arguments")
    if not isinstance(stored, str):
        raise TraceIncomplete(f"event {event.sequence} has no recorded arguments")
    try:
        arguments = json.loads(stored)
    except ValueError as exc:
        raise TraceIncomplete(f"event {event.sequence} has unreadable arguments: {exc}") from exc
    if not isinstance(arguments, dict):
        raise TraceIncomplete(f"event {event.sequence} did not record an arguments object")
    if event.fields.get("arguments_digest") != digest_json(arguments):
        # Redaction on write can hide a credential inside the arguments; an edited
        # arguments body is refused by the chain before this point.
        raise TraceReplayMismatch(
            f"event {event.sequence}: the stored arguments no longer match their digest, "
            "so they were redacted and cannot be re-issued faithfully"
        )
    return arguments


def replay_tool_calls(
    events: Iterable[TraceEvent],
    toolbox: McpToolbox,
    *,
    key: bytes | None = None,
    anchor: TraceAnchor | None = None,
) -> tuple[ReplayedCall, ...]:
    """Re-issue every recorded tool call and require each replayed result to match the trace.

    The events must be a whole, verified session (the same checks as :func:`replay`). Each
    call recorded with a result is sent to ``toolbox`` with its recorded arguments, and a
    different result digest or error flag raises :class:`TraceReplayMismatch`. Calls with no
    result (refused or transport-failed) are returned with ``matches`` None and never sent.
    """
    ordered = tuple(events)
    replay(ordered, key=key, anchor=anchor)
    replayed: list[ReplayedCall] = []
    for event in ordered:
        if event.kind is not TraceEventKind.TOOL_CALL:
            continue
        call_id = str(_field(event, "call_id"))
        tool = str(_field(event, "tool"))
        status = str(_field(event, "status"))
        arguments = _arguments(event)
        if status in {"refused", "failed"}:
            replayed.append(ReplayedCall(call_id, tool, arguments, status, matches=None))
            continue
        result = toolbox.call_tool(tool, arguments)
        actual = digest_json(result.data)
        recorded = _field(event, "result_digest")
        if actual != recorded or result.is_error != (status == "error"):
            raise TraceReplayMismatch(
                f"tool call {call_id} ({tool}) does not match the recorded result: "
                f"recorded {recorded}, replayed {actual}"
            )
        replayed.append(ReplayedCall(call_id, tool, arguments, status, matches=True))
    return tuple(replayed)


def summarize(outcome: SessionOutcome) -> SessionSummary:
    """The live summary replay must reproduce, built from one finished session."""
    detail = None if outcome.detail is None else str(redact(outcome.detail))
    return SessionSummary(
        session_id=outcome.session_id,
        state=outcome.state,
        reason=outcome.reason,
        detail=detail,
        turns=outcome.usage.turns,
        tool_calls=len(outcome.observations),
        tool_errors=sum(1 for observation in outcome.observations if observation.is_error),
        tokens=outcome.usage.tokens,
        cost_usd=outcome.usage.cost_usd,
        numbers=0 if outcome.answer is None else len(outcome.answer.numbers),
    )


__all__ = [
    "ReplayedCall",
    "SessionSummary",
    "replay",
    "replay_tool_calls",
    "summarize",
    "verify_events",
]
