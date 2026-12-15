# SPDX-License-Identifier: AGPL-3.0-or-later
"""The operator's control-plane switch: one signal, read at the same two points.

Arming mid-session stops the next call, the trace names the operator that armed it, and
no agent credential can arm or release it.
"""

from __future__ import annotations

import pytest
from agent_helpers import (
    ACCOUNT,
    ACCOUNT_RESULT,
    APPROVALS,
    FakeMcp,
    FakeModel,
    FixedClock,
    make_limits,
)

from ezchain_agent_runtime import (
    AgentCredential,
    AgentLoop,
    ControlPlane,
    ControlPlaneRefused,
    MemoryTraceLog,
    ModelTurn,
    Operator,
    SessionState,
    StopReason,
    ToolCall,
    ToolResult,
    TraceEventKind,
)

TWO_CALLS = ModelTurn(
    tool_calls=(
        ToolCall(id="c1", name=ACCOUNT.name, arguments={}),
        ToolCall(id="c2", name=APPROVALS.name, arguments={}),
    )
)


def _loop(
    model: FakeModel, mcp: FakeMcp, control: ControlPlane, trace: MemoryTraceLog
) -> AgentLoop:
    return AgentLoop(
        model=model,
        toolbox=mcp,
        limits=make_limits(),
        kill_switch=control.reader(),
        clock=FixedClock(),
        trace=trace,
    )


def _mcp(control: ControlPlane, operator: Operator) -> FakeMcp:
    def on_call(name: str, _arguments: object) -> None:
        if name == ACCOUNT.name:
            control.arm(operator, "operator stopped the desk")

    return FakeMcp(
        results={
            ACCOUNT.name: ACCOUNT_RESULT,
            APPROVALS.name: ToolResult(tool=APPROVALS.name, data=[]),
        },
        on_call=on_call,
    )


def test_arming_mid_session_stops_before_the_next_call() -> None:
    control = ControlPlane()
    operator = Operator("alice")
    mcp = _mcp(control, operator)

    outcome = _loop(FakeModel([TWO_CALLS]), mcp, control, MemoryTraceLog()).run("go")

    assert outcome.state is SessionState.STOPPED
    assert outcome.reason is StopReason.KILL_SWITCH_ARMED
    assert [name for name, _ in mcp.calls] == [ACCOUNT.name]


def test_the_trace_records_who_armed_it() -> None:
    control = ControlPlane()
    operator = Operator("alice")
    trace = MemoryTraceLog()

    outcome = _loop(FakeModel([TWO_CALLS]), _mcp(control, operator), control, trace).run("go")

    events = trace.read(outcome.session_id)
    armed = [
        event
        for event in events
        if event.kind is TraceEventKind.KILL_SWITCH and event.fields["armed"]
    ]
    assert armed
    assert armed[-1].fields["armed_by"] == "alice"
    assert armed[-1].fields["reason"] == "operator stopped the desk"


def test_an_agent_credential_cannot_arm_or_release() -> None:
    control = ControlPlane()
    credential = AgentCredential(key_id="agent-key-1")

    with pytest.raises(ControlPlaneRefused):
        control.arm(credential)

    control.arm(Operator("alice"), "halt")
    with pytest.raises(ControlPlaneRefused):
        control.release(credential)
    assert control.armed


def test_the_signal_lives_in_the_store_and_reaches_a_new_reader() -> None:
    store: dict[str, object] = {}
    ControlPlane(store).arm(Operator("alice"), "halt the desk")

    restarted = ControlPlane(store)

    assert restarted.armed
    assert restarted.reason == "halt the desk"
    assert restarted.armed_by == "alice"
    restarted.release(Operator("alice"))
    assert not ControlPlane(store).armed


def test_an_operator_role_cannot_be_forged() -> None:
    with pytest.raises(ControlPlaneRefused):
        Operator("mallory", role="agent")


def test_the_reader_is_a_read_only_view() -> None:
    reader = ControlPlane().reader()

    assert not hasattr(reader, "arm")
    assert not hasattr(reader, "release")


def test_an_atomic_store_receives_the_whole_arm_in_one_write() -> None:
    """A store with ``replace`` commits the arm as one payload, never one key at a time."""
    writes: list[dict[str, object]] = []

    class RecordingStore(dict[str, object]):
        def replace(self, payload: dict[str, object]) -> None:
            writes.append(dict(payload))
            self.clear()
            self.update(payload)

    store = RecordingStore()
    ControlPlane(store).arm(Operator("alice"), "halt")

    assert writes == [{"reason": "halt", "armed_by": "alice", "armed": True}]
    assert store == {"reason": "halt", "armed_by": "alice", "armed": True}


def test_a_release_is_one_payload_too() -> None:
    writes: list[dict[str, object]] = []

    class RecordingStore(dict[str, object]):
        def replace(self, payload: dict[str, object]) -> None:
            writes.append(dict(payload))
            self.clear()
            self.update(payload)

    store = RecordingStore({"reason": "halt", "armed_by": "alice", "armed": True})
    ControlPlane(store).release(Operator("alice"))

    assert writes == [{"armed": False, "reason": ""}]
    assert store == {"armed": False, "reason": ""}
