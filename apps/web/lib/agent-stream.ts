// SPDX-License-Identifier: AGPL-3.0-or-later
// The browser's half of the agent surface: the streaming gateway subscription
// and the approval decisions allowed from it. The permission mode is #359's
// client in lib/agent-api.ts.
//
// The stream is the API's Server-Sent Events channel, reached through the
// server-side proxy at /api/[...path], which injects the deployment token. The
// browser never holds a key. Every frame is parsed as a trace envelope and fed
// to the state table in agent-state.ts; nothing is re-derived here.

"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
	panelState,
	stateFromEvent,
	type AgentViewState,
	type TraceEnvelope,
} from "./agent-state";
import type { AgentApproval, AgentBucket, AgentCreatedKey } from "./agent-types";

export const STREAM_PATH = "/api/v1/stream";

const TRACE_KINDS = [
	"session_start",
	"turn",
	"tool_call",
	"budget_debit",
	"kill_switch",
	"outcome",
] as const;

/** The bounded trace the panel keeps in memory; the store owns the full history. */
export const MAX_PANEL_EVENTS = 40;

export interface AgentStreamOptions {
	sessionId: string | null;
	pendingApprovals: number;
	killSwitchArmed: boolean;
	apiReachable?: boolean;
	fixtureEvents?: TraceEnvelope[];
	/** Called once per kill-switch frame so a control can follow the stream. */
	onKillSwitch?: (armed: boolean) => void;
}

export interface AgentStreamView {
	state: AgentViewState;
	events: TraceEnvelope[];
	connection: "idle" | "open" | "error";
	lastEvent: TraceEnvelope | null;
}

function parseEnvelope(data: string): TraceEnvelope | null {
	try {
		const value = JSON.parse(data) as Partial<TraceEnvelope>;
		if (
			typeof value.id !== "string" ||
			typeof value.session_id !== "string" ||
			typeof value.kind !== "string" ||
			typeof value.at !== "string"
		) {
			return null;
		}
		return {
			id: value.id,
			session_id: value.session_id,
			sequence: typeof value.sequence === "number" ? value.sequence : 0,
			kind: value.kind,
			at: value.at,
			fields: (value.fields ?? {}) as Record<string, unknown>,
		};
	} catch {
		return null;
	}
}

/**
 * Tail one agent session. The EventSource retries by itself and replays from
 * the last event id the browser saw, so a dropped connection resumes rather
 * than restarts. With no session the hook is inert and reports the fixture
 * trace it was handed.
 */
export function useAgentStream(options: AgentStreamOptions): AgentStreamView {
	const { sessionId, pendingApprovals, killSwitchArmed, apiReachable = true } = options;
	const [events, setEvents] = useState<TraceEnvelope[]>(options.fixtureEvents ?? []);
	const [lastEvent, setLastEvent] = useState<TraceEnvelope | null>(null);
	const [connection, setConnection] = useState<"idle" | "open" | "error">("idle");
	const killCallback = useRef(options.onKillSwitch);
	killCallback.current = options.onKillSwitch;

	const append = useCallback((event: TraceEnvelope) => {
		setLastEvent(event);
		setEvents((current) => [...current, event].slice(-MAX_PANEL_EVENTS));
		if (event.kind === "kill_switch") killCallback.current?.(event.fields.armed === true);
	}, []);

	useEffect(() => {
		if (!sessionId) return;
		const source = new EventSource(`${STREAM_PATH}/${encodeURIComponent(sessionId)}`);
		const onOpen = () => setConnection("open");
		const onError = () => setConnection("error");
		const onEvent = (message: MessageEvent<string>) => {
			const event = parseEnvelope(message.data);
			if (event) append(event);
		};
		source.addEventListener("open", onOpen);
		source.addEventListener("error", onError);
		for (const kind of TRACE_KINDS) source.addEventListener(kind, onEvent as EventListener);
		source.addEventListener("message", onEvent as EventListener);
		return () => {
			for (const kind of TRACE_KINDS) {
				source.removeEventListener(kind, onEvent as EventListener);
			}
			source.removeEventListener("message", onEvent as EventListener);
			source.removeEventListener("open", onOpen);
			source.removeEventListener("error", onError);
			source.close();
		};
	}, [sessionId, append]);

	const state = panelState({
		pendingApprovals,
		killSwitchArmed,
		apiReachable,
		streamError: connection === "error",
		lastEvent,
	});

	return { state, events, connection, lastEvent };
}

/** Whether an event would move the panel, exported for the trace row marker. */
export function eventMovesPanel(event: TraceEnvelope): boolean {
	return stateFromEvent(event) !== null;
}

export class AgentRequestError extends Error {
	readonly code: string;
	readonly status: number;

	constructor(code: string, message: string, status = 0) {
		super(message);
		this.name = "AgentRequestError";
		this.code = code;
		this.status = status;
	}
}

interface ErrorEnvelope {
	code?: string;
	message?: string;
	detail?: { code?: string; message?: string } | string;
}

async function write<T>(
	path: string,
	method: "GET" | "POST" | "PUT" | "DELETE",
	body?: unknown,
	pin?: string,
): Promise<T> {
	const response = await fetch(path, {
		method,
		headers: {
			"content-type": "application/json",
			...(pin ? { "x-ezchain-pin": pin } : {}),
		},
		body: body === undefined ? undefined : JSON.stringify(body),
	});
	if (!response.ok) {
		let envelope: ErrorEnvelope = {};
		try {
			envelope = (await response.json()) as ErrorEnvelope;
		} catch {
			// The status is the answer when the body is not JSON.
		}
		const detail = envelope.detail;
		const code =
			(typeof detail === "object" && detail?.code) || envelope.code || `HTTP_${response.status}`;
		const message =
			(typeof detail === "object" && detail?.message) ||
			(typeof detail === "string" ? detail : undefined) ||
			envelope.message ||
			`request failed with status ${response.status}`;
		throw new AgentRequestError(code, message, response.status);
	}
	if (response.status === 204) return undefined as T;
	return (await response.json()) as T;
}

/** Approve the stored order. The body carries a note, never an order or a PIN. */
export function approveAgentOrder(
	id: string,
	note?: string,
	pin?: string,
): Promise<AgentApproval> {
	return write<AgentApproval>(
		`/api/v1/paper/approvals/${encodeURIComponent(id)}/approve`,
		"POST",
		note ? { note } : {},
		pin,
	);
}

/** Reject the stored order with the person's own reason, which the API requires. */
export function rejectAgentOrder(id: string, note: string): Promise<AgentApproval> {
	return write<AgentApproval>(
		`/api/v1/paper/approvals/${encodeURIComponent(id)}/reject`,
		"POST",
		{ note },
	);
}

/** The approval queue as the server holds it now; the panel re-reads it while open. */
export function fetchAgentApprovals(): Promise<AgentApproval[]> {
	return write<AgentApproval[]>("/api/v1/paper/approvals", "GET");
}

export function setAgentBucketCap(agentId: string, capUsd: string): Promise<AgentBucket> {
	return write<AgentBucket>(
		`/api/v1/agent/buckets/${encodeURIComponent(agentId)}`,
		"PUT",
		{ cap_usd: capUsd },
	);
}

export interface AgentKeyInput {
	subject: string;
	scopes: Array<"read" | "trade" | "admin">;
	label?: string;
	expires_in_days?: number;
	allowed_resources?: string[];
	max_notional_usd?: string;
	write_rate_limit_per_minute?: number;
}

/** Mint a scoped key. The returned token is the only time it exists in a response. */
export function createAgentKey(input: AgentKeyInput): Promise<AgentCreatedKey> {
	return write<AgentCreatedKey>("/api/v1/agent/keys", "POST", input);
}

export function revokeAgentKey(id: string): Promise<void> {
	return write<void>(`/api/v1/agent/keys/${encodeURIComponent(id)}`, "DELETE");
}
