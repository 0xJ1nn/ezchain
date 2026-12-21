// SPDX-License-Identifier: AGPL-3.0-or-later
// The agent surface's one API client, in two halves.
//
// Server-side reads (`getAgent*`) run in server components: EZCHAIN_WEB_MODE=
// fixture swaps the HTTP calls for the fixture view models so Playwright and
// offline UI work never depend on a running API, and the mode comes from
// `webMode()` in `./runtime`, the one reader the shell shares. Fixture mode is
// visibly labelled by the shell; it is never presented as live data. A failed
// live read returns a typed error and the caller paints the unavailable
// state - it never falls back to fixture rows.
//
// Browser writes and reads (`getPermissionMode`, `setPermissionMode`, the PIN
// routes) only send what a person chose through the server-side proxy and hand
// the answer back. The PIN is write-only: no function here reads it back,
// stores it or puts it in a URL.

import { serverAuthorizationHeader } from "./api-auth";
import {
	fixtureAgentApprovals,
	fixtureAgentAutomation,
	fixtureAgentBuckets,
	fixtureAgentCapabilities,
	fixtureAgentKeys,
	fixtureAgentModels,
	fixtureAgentPermission,
	fixtureAgentState,
	fixtureProviderKeys,
} from "./agent-fixtures";
import { webMode } from "./runtime";
import type {
	AgentApproval,
	AgentAutomation,
	AgentBuckets,
	AgentCapabilities,
	AgentKey,
	AgentModel,
	AgentModels,
	AgentPermission,
	AgentStateDoc,
	ProviderKey,
} from "./agent-types";

export type AgentResult<T> =
	| { ok: true; mode: "fixture" | "live"; data: T }
	| { ok: false; mode: "fixture" | "live"; error: { code: string; message: string } };

export class AgentApiError extends Error {
	readonly code: string;
	readonly status: number;

	constructor(code: string, message: string, status = 0) {
		super(message);
		this.name = "AgentApiError";
		this.code = code;
		this.status = status;
	}
}

export function agentWebMode(): "fixture" | "live" {
	return webMode();
}

function apiBase(): string {
	// Next needs an absolute URL on the server. In the browser a read goes through this
	// app's proxy with a relative path, where the bearer is added; the API address is
	// not known there and the browser must never call it directly.
	if (typeof window !== "undefined") return "";
	return (process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
}

interface ErrorEnvelope {
	code?: string;
	message?: string;
	detail?: { code?: string; message?: string } | string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
	const response = await fetch(`${apiBase()}/api/v1${path}`, {
		...init,
		cache: "no-store",
		headers: {
			"content-type": "application/json",
			...(init?.headers ?? {}),
			...serverAuthorizationHeader(),
		},
	});
	if (!response.ok) {
		let body: ErrorEnvelope = {};
		try {
			body = (await response.json()) as ErrorEnvelope;
		} catch {
			// A non-JSON error body still fails closed with the HTTP status.
		}
		const detail = body.detail;
		const code =
			(typeof detail === "object" && detail?.code) || body.code || `HTTP_${response.status}`;
		const message =
			(typeof detail === "object" && detail?.message) ||
			(typeof detail === "string" ? detail : undefined) ||
			body.message ||
			`request failed with status ${response.status}`;
		throw new AgentApiError(code, message, response.status);
	}
	if (response.status === 204) return undefined as T;
	return (await response.json()) as T;
}

async function capture<T>(work: () => Promise<T>, fixture: () => T): Promise<AgentResult<T>> {
	const mode = agentWebMode();
	if (mode === "fixture") return { ok: true, mode, data: fixture() };
	try {
		return { ok: true, mode, data: await work() };
	} catch (error) {
		const apiError = error instanceof AgentApiError ? error : null;
		return {
			ok: false,
			mode,
			error: {
				code: apiError?.code ?? "API_UNREACHABLE",
				message:
					apiError?.message ??
					(error instanceof Error ? error.message : "the API could not be reached"),
			},
		};
	}
}

/** Mode, kill switch and risk limits in one bounded read. */
export function getAgentState(): Promise<AgentResult<AgentStateDoc>> {
	return capture(() => request<AgentStateDoc>("/agent/state"), fixtureAgentState);
}

/** The approval queue, newest first. An agent key may read it; only a person decides. */
export function getAgentApprovals(): Promise<AgentResult<AgentApproval[]>> {
	return capture(() => request<AgentApproval[]>("/paper/approvals"), fixtureAgentApprovals);
}

/** The person's ask/auto/read-only mode and the limit auto is measured against. */
export function getAgentPermission(): Promise<AgentResult<AgentPermission>> {
	return capture(() => request<AgentPermission>("/agent/permission-mode"), fixtureAgentPermission);
}

export function getAgentModels(): Promise<AgentResult<AgentModels>> {
	return capture(() => request<AgentModels>("/agent/models"), fixtureAgentModels);
}

/** A model this workspace can open a chat on right now. */
export function usableModel(model: AgentModel): boolean {
	return model.available === true && (model.keyless === true || model.has_key === true);
}

/**
 * True only when the catalogue was read and nothing in it is usable. An unread
 * catalogue is unknown, and unknown is never shown as a setup problem.
 */
export function needsModelSetup(catalog: AgentModels | null): boolean {
	return catalog !== null && catalog.models.length > 0 && !catalog.models.some(usableModel);
}

export function getAgentKeys(): Promise<AgentResult<AgentKey[]>> {
	return capture(() => request<AgentKey[]>("/agent/keys"), fixtureAgentKeys);
}

export function getAgentBuckets(): Promise<AgentResult<AgentBuckets>> {
	return capture(() => request<AgentBuckets>("/agent/buckets"), fixtureAgentBuckets);
}

export function getAgentAutomation(): Promise<AgentResult<AgentAutomation>> {
	return capture(() => request<AgentAutomation>("/paper/automation"), fixtureAgentAutomation);
}

export function getAgentCapabilities(): Promise<AgentResult<AgentCapabilities>> {
	return capture(
		() => request<AgentCapabilities>("/agent/capabilities"),
		fixtureAgentCapabilities,
	);
}

export function getProviderKeys(): Promise<AgentResult<ProviderKey[]>> {
	return capture(() => request<ProviderKey[]>("/provider-keys"), fixtureProviderKeys);
}

// -- Browser client: the permission mode and PIN routes (#359). The API owns
// the mode lifecycle, the PIN hash and every reason code; this only sends.

export type AgentMode = "ask" | "auto" | "bypass" | "read_only";

export interface AgentModeState {
	user_id: string;
	mode: AgentMode;
	max_order_usd?: string;
	modes?: AgentMode[];
	actions?: Record<string, string>;
	as_of?: string;
	/** Present once the PIN routes ship; a missing field means "read /pin instead". */
	pin_set?: boolean;
}

export interface PinStatus {
	user_id: string;
	set: boolean;
	code?: string;
}

export interface AgentReason {
	code: string;
	message: string;
}

/** The typed reason for a failed call; a network failure is not a server code. */
export function agentReason(error: unknown): AgentReason {
	if (error instanceof AgentApiError) return { code: error.code, message: error.message };
	return {
		code: "API_UNREACHABLE",
		message: error instanceof Error ? error.message : "the agent API could not be reached",
	};
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
	const response = await fetch(path, {
		cache: "no-store",
		...init,
		headers: {
			accept: "application/json",
			...(init?.body ? { "content-type": "application/json" } : {}),
		},
	});
	if (!response.ok) {
		let detail: { code?: unknown; message?: unknown } = {};
		try {
			detail = ((await response.json()) as { detail?: typeof detail }).detail ?? {};
		} catch {
			detail = {};
		}
		throw new AgentApiError(
			typeof detail.code === "string" ? detail.code : `HTTP_${response.status}`,
			typeof detail.message === "string"
				? detail.message
				: `the agent request failed with status ${response.status}`,
			response.status,
		);
	}
	return (await response.json()) as T;
}

export function getPermissionMode(): Promise<AgentModeState> {
	return call<AgentModeState>("/api/v1/agent/permission-mode");
}

export function getPinStatus(): Promise<PinStatus> {
	return call<PinStatus>("/api/v1/agent/pin");
}

/** The hard risk rails the Bypass dialog names. Every value is the server's
    string or null; a failed read is unknown, never a zero. */
export interface RiskRails {
	maxOrderUsd: string | null;
	maxDailyLossUsd: string | null;
	maxPositionUsd: string | null;
}

function rail(value: unknown): string | null {
	if (typeof value !== "string") return null;
	const number = Number(value);
	return value.trim() !== "" && Number.isFinite(number) && number > 0 ? value : null;
}

export async function getRiskRails(): Promise<RiskRails> {
	const unknown: RiskRails = { maxOrderUsd: null, maxDailyLossUsd: null, maxPositionUsd: null };
	try {
		const response = await fetch("/api/v1/paper/limits", {
			cache: "no-store",
			headers: { accept: "application/json" },
		});
		if (!response.ok) return unknown;
		const body = (await response.json()) as Record<string, unknown>;
		return {
			maxOrderUsd: rail(body.max_order_usd),
			maxDailyLossUsd: rail(body.max_daily_loss_usd),
			maxPositionUsd: rail(body.max_position_usd),
		};
	} catch {
		return unknown;
	}
}

/** A person's own mode change; the PIN is only sent for Bypass. */
export function setPermissionMode(mode: AgentMode, pin?: string): Promise<AgentModeState> {
	return call<AgentModeState>("/api/v1/agent/permission-mode", {
		method: "PUT",
		body: JSON.stringify(pin ? { mode, pin } : { mode }),
	});
}

export function setPin(pin: string): Promise<PinStatus> {
	return call<PinStatus>("/api/v1/agent/pin", {
		method: "PUT",
		body: JSON.stringify({ pin }),
	});
}

export function clearPin(pin: string): Promise<PinStatus> {
	return call<PinStatus>("/api/v1/agent/pin", {
		method: "DELETE",
		body: JSON.stringify({ pin }),
	});
}
