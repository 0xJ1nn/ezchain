// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for the alert-rule API. A rule is a stored condition: the server
// evaluates it against observed market data and appends a history event. This module
// never turns a stored rule into a fired alert; only an evaluated event says what
// happened, with its reason code, source and observation time.

import { serverAuthorizationHeader } from "./api-auth";
import { webMode } from "./paper-api";

export type AlertMetric = "price_usd" | "price_change_pct" | "volume_usd";
export type AlertOperator = "above" | "below";
export type AlertEventStatus = "triggered" | "failed" | "skipped";

export interface AlertRule {
	id: string;
	name: string | null;
	chain: string;
	token_address: string;
	metric: AlertMetric;
	operator: AlertOperator;
	threshold: string;
	window_seconds: number | null;
	enabled: boolean;
	cooldown_seconds: number;
	last_evaluated_at: string | null;
	last_triggered_at: string | null;
	created_at: string | null;
	updated_at: string | null;
}

export interface AlertEvent {
	id: string;
	rule_id: string;
	status: AlertEventStatus;
	reason_code: string | null;
	message: string;
	observed_value: string | null;
	threshold: string | null;
	source: string | null;
	observed_at: string | null;
	created_at: string | null;
}

export interface AlertRuleInput {
	name?: string | null;
	chain: string;
	token_address: string;
	metric: AlertMetric;
	operator: AlertOperator;
	threshold: string;
	window_seconds?: number | null;
	enabled?: boolean;
	cooldown_seconds?: number;
}

export interface AlertEvaluation {
	evaluated: number;
	triggered: number;
	failed: number;
	events: AlertEvent[];
}

export type AlertResult<T> =
	| { ok: true; data: T }
	| { ok: false; code: string; message: string };

function apiBase(): string {
	if (typeof window !== "undefined") return "";
	return (process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
}

async function request<T>(path: string, init?: RequestInit): Promise<AlertResult<T>> {
	if (webMode() === "fixture") {
		return {
			ok: false,
			code: "FIXTURE_UNAVAILABLE",
			message: "Alert rules are not part of the labelled fixture set.",
		};
	}
	try {
		const response = await fetch(`${apiBase()}/api/v1${path}`, {
			...init,
			cache: "no-store",
			headers: {
				"content-type": "application/json",
				accept: "application/json",
				...(init?.headers ?? {}),
				...serverAuthorizationHeader(),
			},
		});
		if (!response.ok) {
			const payload = (await response.json().catch(() => null)) as
				| { detail?: { code?: string; message?: string } | string }
				| null;
			const detail = payload?.detail;
			return {
				ok: false,
				code:
					(typeof detail === "object" && detail?.code) || `HTTP_${response.status}`,
				message:
					(typeof detail === "object" && detail?.message) ||
					(typeof detail === "string" ? detail : `API returned ${response.status}`),
			};
		}
		if (response.status === 204) return { ok: true, data: undefined as T };
		return { ok: true, data: (await response.json()) as T };
	} catch (error) {
		return {
			ok: false,
			code: "UPSTREAM_UNREACHABLE",
			message: error instanceof Error ? error.message : String(error),
		};
	}
}

export function listAlertRules(): Promise<AlertResult<AlertRule[]>> {
	return request("/alerts/rules");
}

export function listAlertEvents(ruleId?: string): Promise<AlertResult<AlertEvent[]>> {
	const query = ruleId ? `?rule_id=${encodeURIComponent(ruleId)}` : "";
	return request(`/alerts/history${query}`);
}

export function createAlertRule(input: AlertRuleInput): Promise<AlertResult<AlertRule>> {
	return request("/alerts/rules", { method: "POST", body: JSON.stringify(input) });
}

export function updateAlertRule(
	id: string,
	patch: Partial<AlertRuleInput>,
): Promise<AlertResult<AlertRule>> {
	return request(`/alerts/rules/${encodeURIComponent(id)}`, {
		method: "PATCH",
		body: JSON.stringify(patch),
	});
}

export function deleteAlertRule(id: string): Promise<AlertResult<{ deleted: boolean }>> {
	return request(`/alerts/rules/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export function evaluateAlertRule(id: string): Promise<AlertResult<AlertEvaluation>> {
	return request(`/alerts/evaluate?rule_id=${encodeURIComponent(id)}`, { method: "POST" });
}

// Labelled sample rows for fixture mode, the same convention the strategy surface uses.
// Every row is shown under a FIXTURE badge and no evaluation is invented.
export const fixtureAlertRules: AlertRule[] = [
	{
		id: "alert-fixture-1",
		name: "SOL range",
		chain: "solana",
		token_address: "So11111111111111111111111111111111111111112",
		metric: "price_usd",
		operator: "below",
		threshold: "150",
		window_seconds: null,
		enabled: true,
		cooldown_seconds: 300,
		last_evaluated_at: "2026-10-22T09:40:00Z",
		last_triggered_at: null,
		created_at: "2026-10-20T08:00:00Z",
		updated_at: "2026-10-22T09:40:00Z",
	},
	{
		id: "alert-fixture-2",
		name: "BONK 1h move",
		chain: "solana",
		token_address: "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
		metric: "price_change_pct",
		operator: "above",
		threshold: "5",
		window_seconds: 3600,
		enabled: false,
		cooldown_seconds: 0,
		last_evaluated_at: null,
		last_triggered_at: null,
		created_at: "2026-10-21T11:00:00Z",
		updated_at: "2026-10-21T11:00:00Z",
	},
];

export const fixtureAlertEvents: AlertEvent[] = [
	{
		id: "alert-event-fixture-1",
		rule_id: "alert-fixture-1",
		status: "skipped",
		reason_code: null,
		message: "condition not met: price 178.42 is above 150",
		observed_value: "178.42",
		threshold: "150",
		source: "dexscreener",
		observed_at: "2026-10-22T09:40:00Z",
		created_at: "2026-10-22T09:40:01Z",
	},
];
