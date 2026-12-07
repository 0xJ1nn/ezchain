// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for the agent permission-mode and PIN routes. The API owns the
// mode lifecycle, the PIN hash and every reason code; this module only sends
// what a person chose and hands the answer back. The PIN is write-only: no
// function here reads it back, stores it or puts it in a URL.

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

export class AgentApiError extends Error {
	constructor(
		readonly code: string,
		message: string,
	) {
		super(message);
		this.name = "AgentApiError";
	}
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
