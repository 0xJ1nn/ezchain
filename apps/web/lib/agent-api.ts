// SPDX-License-Identifier: AGPL-3.0-or-later
// Server-side reads for the agent surface.
//
// EZCHAIN_WEB_MODE=fixture swaps the HTTP calls for the fixture view models so
// Playwright and offline UI work never depend on a running API. Fixture mode is
// visibly labelled by the shell; it is never presented as live data. A failed
// live read returns a typed error and the panel paints the unavailable state -
// it never falls back to fixture rows.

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
import type {
	AgentApproval,
	AgentAutomation,
	AgentBuckets,
	AgentCapabilities,
	AgentKey,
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
	return process.env.EZCHAIN_WEB_MODE === "fixture" ? "fixture" : "live";
}

function apiBase(): string {
	// Next needs an absolute URL on the server. The browser never imports this module:
	// every call here runs in a server component, where the bearer stays.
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

export function getAgentKeys(): Promise<AgentResult<AgentKey[]>> {
	return capture(() => request<AgentKey[]>("/agent/keys"), fixtureAgentKeys);
}

export function getAgentBuckets(): Promise<AgentResult<AgentBuckets>> {
	return capture(() => request<AgentBuckets>("/agent/buckets"), fixtureAgentBuckets);
}

export function getAgentAutomation(): Promise<AgentResult<AgentAutomation>> {
	return capture(() => request<AgentAutomation>("/paper/automation"), fixtureAgentAutomation);
}

/** What the agent may do on this deployment, and every tool it declares. */
export function getAgentCapabilities(): Promise<AgentResult<AgentCapabilities>> {
	return capture(
		() => request<AgentCapabilities>("/agent/capabilities"),
		fixtureAgentCapabilities,
	);
}

/** Provider credential metadata (fingerprints only). A key is never returned. */
export function getProviderKeys(): Promise<AgentResult<ProviderKey[]>> {
	return capture(() => request<ProviderKey[]>("/provider-keys"), fixtureProviderKeys);
}
