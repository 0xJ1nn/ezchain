// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Node-native unit tests for the agent state table.
 *
 * Run with `node --test --experimental-strip-types e2e/agent-state.nodetest.ts`.
 * The module under test is deliberately self-contained, so this opens no
 * browser and needs no running API.
 */

import test from "node:test";
import assert from "node:assert/strict";

const state = await import("../lib/agent-state.ts");

type Envelope = {
	id: string;
	session_id: string;
	sequence: number;
	kind: string;
	at: string;
	fields: Record<string, unknown>;
};

function event(kind: string, fields: Record<string, unknown> = {}): Envelope {
	return { id: "1", session_id: "ses_test", sequence: 1, kind, at: "2026-12-07T09:41:00+00:00", fields };
}

test("the seven product states are the whole table", () => {
	assert.deepEqual(state.AGENT_VIEW_STATES, [
		"idle",
		"streaming",
		"approval",
		"error",
		"budget",
		"unavailable",
		"blocked",
	]);
});

test("every trace kind maps to a state or an explicit no-change", () => {
	const rows: Array<[Envelope, string | null]> = [
		[event("session_start", { model_id: "m" }), "streaming"],
		[event("turn", { index: 0 }), "streaming"],
		[event("tool_call", { tool: "get_mode", status: "ok" }), "streaming"],
		[event("tool_call", { tool: "place_paper_order", status: "refused", code: "TOOL_OUT_OF_SCOPE" }), "blocked"],
		[event("tool_call", { tool: "risk.check", status: "error" }), "error"],
		[event("budget_debit", { cost_usd: "0.04" }), null],
		[event("kill_switch", { armed: true }), "blocked"],
		[event("kill_switch", { armed: false }), "idle"],
		[event("outcome", { state: "done", reason: "COMPLETED" }), "idle"],
		[event("outcome", { state: "stopped", reason: "KILL_SWITCH_ACTIVE" }), "blocked"],
		[event("outcome", { state: "stopped", reason: "SESSION_COST_EXHAUSTED" }), "budget"],
		[event("outcome", { state: "stopped", reason: "DAILY_TURNS_EXHAUSTED" }), "budget"],
		[event("outcome", { state: "failed", reason: "MODEL_FAILED" }), "error"],
		[event("outcome", { state: "failed", reason: "MCP_UNREACHABLE" }), "unavailable"],
		[event("outcome", { state: "stopped", reason: "AWAITING_APPROVAL" }), "approval"],
		[event("outcome", { state: "failed", reason: "UNKNOWN_REASON" }), "error"],
	];
	for (const [envelope, expected] of rows) {
		assert.equal(state.stateFromEvent(envelope), expected, `${envelope.kind} ${JSON.stringify(envelope.fields)}`);
	}
});

test("priority: unreachable API, then kill switch, then approvals, then the trace", () => {
	const base = {
		pendingApprovals: 0,
		killSwitchArmed: false,
		apiReachable: true,
		streamError: false,
		lastEvent: null as Envelope | null,
	};
	assert.equal(state.panelState(base), "idle");
	assert.equal(state.panelState({ ...base, apiReachable: false }), "unavailable");
	assert.equal(state.panelState({ ...base, apiReachable: false, killSwitchArmed: true }), "unavailable");
	assert.equal(state.panelState({ ...base, killSwitchArmed: true }), "blocked");
	assert.equal(state.panelState({ ...base, killSwitchArmed: true, pendingApprovals: 1 }), "blocked");
	assert.equal(state.panelState({ ...base, pendingApprovals: 1 }), "approval");
	assert.equal(
		state.panelState({ ...base, lastEvent: event("turn", { index: 1 }) }),
		"streaming",
	);
	assert.equal(state.panelState({ ...base, streamError: true }), "unavailable");
});

test("the orb frame follows the state and the kill switch", () => {
	assert.equal(state.orbStateFor("streaming"), "working");
	assert.equal(state.orbStateFor("approval"), "approval");
	assert.equal(state.orbStateFor("blocked", true), "killed");
	assert.equal(state.orbStateFor("blocked", false), "stopped");
	assert.equal(state.orbStateFor("unavailable"), "unavailable");
});

test("an unknown execution mode is shown as UNKNOWN, never as paper", () => {
	assert.equal(state.executionModeLabel("paper"), "PAPER");
	assert.equal(state.executionModeLabel("live"), "LIVE");
	assert.equal(state.executionModeLabel("unknown"), "UNKNOWN");
	assert.equal(state.executionModeLabel(""), "UNKNOWN");
	assert.equal(state.executionModeLabel(null), "UNKNOWN");
	assert.equal(state.executionModeLabel(undefined), "UNKNOWN");
});

test("a trace row copies the server's values and adds only text", () => {
	const turn = state.traceRow(
		event("turn", { index: 2, model_id: "m1", cost_usd: "0.04", latency_ms: 1200 }),
	);
	assert.equal(turn.label, "turn 2");
	assert.equal(turn.detail, "m1 · 0.04 USD · 1200 ms");
	const tool = state.traceRow(event("tool_call", { tool: "risk.check", status: "ok", latency_ms: 41 }));
	assert.equal(tool.label, "risk.check");
	assert.equal(tool.detail, "ok · 41 ms");
	assert.equal(tool.status, "ok");
	const outcome = state.traceRow(event("outcome", { state: "failed", reason: "MODEL_FAILED" }));
	assert.equal(outcome.detail, "failed · MODEL_FAILED");
	assert.equal(outcome.status, "err");
});
