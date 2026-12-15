// SPDX-License-Identifier: AGPL-3.0-or-later
// The agent surface's one state table.
//
// Every frame the panel can show is a row here: the seven product states, the
// trace event that moves the panel into each of them, and the sentence it
// prints. The table is self-contained (no imports) so the browser bundle and a
// plain Node test read the same rows.
//
// The browser only reads what the server recorded. A number in a trace field is
// printed as it arrived; nothing here adds, divides or re-derives one.

export type AgentViewState =
	| "idle"
	| "streaming"
	| "approval"
	| "error"
	| "budget"
	| "unavailable"
	| "blocked";

export const AGENT_VIEW_STATES: readonly AgentViewState[] = [
	"idle",
	"streaming",
	"approval",
	"error",
	"budget",
	"unavailable",
	"blocked",
];

/** One envelope of the append-only trace, as the streaming gateway sends it. */
export interface TraceEnvelope {
	id: string;
	session_id: string;
	sequence: number;
	kind: string;
	at: string;
	fields: Record<string, unknown>;
}

/** The facts a panel paints from. Counts are already counted by the server. */
export interface AgentStateInput {
	pendingApprovals: number;
	killSwitchArmed: boolean;
	apiReachable: boolean;
	streamError: boolean;
	lastEvent: TraceEnvelope | null;
}

const TERMINAL_BUDGET = /_EXHAUSTED$/;
const KILL_REASONS = new Set(["KILL_SWITCH_ARMED", "KILL_SWITCH_ACTIVE"]);

function text(value: unknown): string | null {
	return typeof value === "string" && value.length > 0 ? value : null;
}

/**
 * The state one trace event moves the panel into, or null when the event
 * carries no state change (a budget debit mid-session, for example).
 *
 * A kill-switch event wins over everything: armed means blocked, released
 * means back to idle. An outcome's reason is the server's own vocabulary, so
 * the exhausted and kill-switch families are matched by suffix, never guessed
 * from a cost the browser would have to compare.
 */
export function stateFromEvent(event: TraceEnvelope): AgentViewState | null {
	const fields = event.fields ?? {};
	switch (event.kind) {
		case "session_start":
			return "streaming";
		case "turn":
			return "streaming";
		case "tool_call": {
			const code = text(fields.code);
			if (code === "TOOL_OUT_OF_SCOPE") return "blocked";
			const status = text(fields.status);
			if (status === "error" || status === "refused" || status === "failed") return "error";
			return "streaming";
		}
		case "budget_debit":
			return null;
		case "kill_switch":
			return fields.armed === true ? "blocked" : "idle";
		case "outcome": {
			const reason = text(fields.reason) ?? "";
			if (KILL_REASONS.has(reason)) return "blocked";
			if (TERMINAL_BUDGET.test(reason)) return "budget";
			if (reason === "MODEL_FAILED") return "error";
			if (reason === "MCP_UNREACHABLE") return "unavailable";
			if (reason === "AWAITING_APPROVAL") return "approval";
			const state = text(fields.state);
			if (state === "failed") return "error";
			if (state === "stopped") return "blocked";
			return "idle";
		}
		default:
			return null;
	}
}

/**
 * The panel's painted state, in priority order: an unreachable API is
 * unavailable; an armed kill switch is blocked; a pending approval is
 * approval; then the last trace event decides. Unknown is never idle by
 * accident: with no event the panel is idle only when the API answered.
 */
export function panelState(input: AgentStateInput): AgentViewState {
	if (!input.apiReachable) return "unavailable";
	if (input.killSwitchArmed) return "blocked";
	if (input.pendingApprovals > 0) return "approval";
	const fromEvent = input.lastEvent ? stateFromEvent(input.lastEvent) : null;
	if (fromEvent) return fromEvent;
	if (input.streamError) return "unavailable";
	return "idle";
}

/** The orb frame for a view state. The orb's own states are the board's twelve. */
export function orbStateFor(
	state: AgentViewState,
	killSwitchArmed = false,
): "idle" | "working" | "approval" | "error" | "budget" | "unavailable" | "killed" | "stopped" {
	switch (state) {
		case "streaming":
			return "working";
		case "approval":
			return "approval";
		case "error":
			return "error";
		case "budget":
			return "budget";
		case "unavailable":
			return "unavailable";
		case "blocked":
			return killSwitchArmed ? "killed" : "stopped";
		default:
			return "idle";
	}
}

/** The one-line status under the panel title. Static words, never a computed number. */
export function stateLabel(state: AgentViewState): string {
	switch (state) {
		case "streaming":
			return "Working";
		case "approval":
			return "Waiting for you";
		case "error":
			return "Failed";
		case "budget":
			return "Budget reached";
		case "unavailable":
			return "Model offline";
		case "blocked":
			return "Stopped";
		default:
			return "Idle";
	}
}

export interface TraceRow {
	label: string;
	detail: string;
	status: "ok" | "wait" | "err";
}

/**
 * One trace event as a readable row. Every value is copied from the recorded
 * fields; units are appended as text, and nothing is summed.
 */
export function traceRow(event: TraceEnvelope): TraceRow {
	const fields = event.fields ?? {};
	switch (event.kind) {
		case "session_start": {
			const model = text(fields.model_id);
			return {
				label: "session",
				detail: model ? `started · ${model}` : "started",
				status: "ok",
			};
		}
		case "turn": {
			const index = fields.index;
			const model = text(fields.model_id);
			const cost = text(fields.cost_usd);
			const latency = fields.latency_ms;
			return {
				label: typeof index === "number" ? `turn ${index}` : "turn",
				detail: [model, cost ? `${cost} USD` : null, typeof latency === "number" ? `${latency} ms` : null]
					.filter(Boolean)
					.join(" · "),
				status: "ok",
			};
		}
		case "tool_call": {
			const tool = text(fields.tool) ?? "tool";
			const status = text(fields.status) ?? "";
			const code = text(fields.code);
			const latency = fields.latency_ms;
			return {
				label: tool,
				detail: [status, code, typeof latency === "number" ? `${latency} ms` : null]
					.filter(Boolean)
					.join(" · "),
				status: status === "ok" || status === "done" ? "ok" : status === "" ? "wait" : "err",
			};
		}
		case "budget_debit": {
			const cost = text(fields.cost_usd);
			return { label: "budget", detail: cost ? `${cost} USD` : "debited", status: "ok" };
		}
		case "kill_switch": {
			const reason = text(fields.reason);
			return {
				label: "kill switch",
				detail: [fields.armed === true ? "armed" : "released", reason].filter(Boolean).join(" · "),
				status: fields.armed === true ? "err" : "ok",
			};
		}
		case "outcome": {
			const state = text(fields.state) ?? "outcome";
			const reason = text(fields.reason);
			return { label: "outcome", detail: [state, reason].filter(Boolean).join(" · "), status: state === "failed" ? "err" : "ok" };
		}
		default:
			return { label: event.kind, detail: "", status: "ok" };
	}
}

export function shortId(id: string, keep = 8): string {
	return id.length <= keep ? id : id.slice(0, keep);
}

/**
 * The execution mode as the panel header shows it. A read that failed arrives
 * as an empty string or "unknown" and is shown as UNKNOWN: an unknown mode is
 * never presented as paper.
 */
export function executionModeLabel(mode: string | null | undefined): string {
	const shown = mode?.trim().toUpperCase();
	return shown && shown !== "UNKNOWN" ? shown : "UNKNOWN";
}
