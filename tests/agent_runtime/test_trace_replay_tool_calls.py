# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tool-call replay: the trace alone re-issues what the session called.

The summary replay answers "what did this session do"; this one answers "can I run its
calls again and get the recorded results". Every case records a real session first, so the
events are the ones the loop writes, then replays them against a fake MCP server.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from agent_helpers import ACCOUNT, ACCOUNT_RESULT, FakeMcp, FakeModel, FixedClock, make_limits

from ezchain_agent_runtime import (
    AgentLoop,
    Answer,
    ModelTurn,
    ToolCall,
    ToolResult,
    TraceEvent,
    TraceEventKind,
    TraceIncomplete,
    TraceReplayMismatch,
    replay_tool_calls,
)
from ezchain_agent_runtime.trace import GENESIS, FileTraceLog

AT = datetime(2026, 11, 14, 9, 0, 30, tzinfo=UTC)


def _record(
    tmp_path: Path,
    model: FakeModel,
    *,
    results: dict[str, ToolResult] | None = None,
) -> list[TraceEvent]:
    loop = AgentLoop(
        model=model,
        toolbox=FakeMcp(results=results or {ACCOUNT.name: ACCOUNT_RESULT}),
        limits=make_limits(),
        clock=FixedClock(),
        trace=FileTraceLog(tmp_path),
    )
    outcome = loop.run("equity?")
    return list(FileTraceLog(tmp_path).read(outcome.session_id))


def test_replay_reissues_each_recorded_call_with_its_recorded_arguments(
    tmp_path: Path,
) -> None:
    arguments = {"account": "main"}
    events = _record(
        tmp_path,
        FakeModel(
            [
                ModelTurn(tool_calls=(ToolCall(id="c1", name=ACCOUNT.name, arguments=arguments),)),
                ModelTurn(answer=Answer(summary="Done.")),
            ]
        ),
    )
    toolbox = FakeMcp(results={ACCOUNT.name: ACCOUNT_RESULT})

    calls = replay_tool_calls(events, toolbox)

    assert toolbox.calls == [(ACCOUNT.name, arguments)]
    assert len(calls) == 1
    assert calls[0].tool == ACCOUNT.name
    assert calls[0].arguments == arguments
    assert calls[0].matches is True


def test_replay_refuses_a_result_that_no_longer_matches(tmp_path: Path) -> None:
    events = _record(
        tmp_path,
        FakeModel(
            [
                ModelTurn(tool_calls=(ToolCall(id="c1", name=ACCOUNT.name, arguments={}),)),
                ModelTurn(answer=Answer(summary="Done.")),
            ]
        ),
    )
    changed = ToolResult(tool=ACCOUNT.name, data={"equity": "999.00"})

    with pytest.raises(TraceReplayMismatch, match="does not match"):
        replay_tool_calls(events, FakeMcp(results={ACCOUNT.name: changed}))


def test_replay_does_not_reissue_a_call_the_runtime_refused(tmp_path: Path) -> None:
    events = _record(
        tmp_path,
        FakeModel(
            [ModelTurn(tool_calls=(ToolCall(id="c1", name="shell", arguments={"cmd": "ls"}),))]
        ),
    )
    toolbox = FakeMcp()

    calls = replay_tool_calls(events, toolbox)

    assert toolbox.calls == []
    assert len(calls) == 1
    assert calls[0].status == "refused"
    assert calls[0].matches is None


def test_replay_refuses_a_trace_that_predates_recorded_arguments() -> None:
    rows = (
        (TraceEventKind.SESSION_START, {"prompt_hash": "p", "model_id": "m"}),
        (
            TraceEventKind.TOOL_CALL,
            {
                "call_id": "c1",
                "tool": ACCOUNT.name,
                "arguments_digest": "d",
                "status": "ok",
                "code": None,
                "result_digest": "r",
                "latency_ms": 0,
            },
        ),
        (
            TraceEventKind.OUTCOME,
            {
                "state": "done",
                "reason": "COMPLETED",
                "detail": None,
                "turns": 1,
                "tokens": 0,
                "cost_usd": "0",
                "numbers": 0,
                "approval_id": None,
            },
        ),
    )
    events: list[TraceEvent] = []
    head = GENESIS
    for sequence, (kind, fields) in enumerate(rows):
        event = TraceEvent.create(
            session_id="s1",
            sequence=sequence,
            kind=kind,
            at=AT,
            fields=fields,
            previous_hash=head,
        )
        events.append(event)
        head = event.digest

    with pytest.raises(TraceIncomplete, match="arguments"):
        replay_tool_calls(events, FakeMcp())
