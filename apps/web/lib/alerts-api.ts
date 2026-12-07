// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for the alert-rule API, called from the browser through the
// Next proxy at /api/[...path]. The proxy injects the deployment token; the
// browser never holds it. A rule's threshold is a decimal string: the API
// validates and compares it, the UI never does.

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

export class AlertApiError extends Error {
	readonly code: string;
	readonly status: number;

	constructor(code: string, message: string, status = 0) {
		super(message);
		this.name = "AlertApiError";
		this.code = code;
		this.status = status;
	}
}

interface ErrorEnvelope {
	code?: string;
	message?: string;
	detail?: { code?: string; message?: string } | string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
	const response = await fetch(`/api/v1/alerts${path}`, {
		...init,
		cache: "no-store",
		headers: {
			"content-type": "application/json",
			accept: "application/json",
			...(init?.headers ?? {}),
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
		throw new AlertApiError(
			(typeof detail === "object" && detail?.code) || body.code || `HTTP_${response.status}`,
			(typeof detail === "object" && detail?.message) ||
				(typeof detail === "string" ? detail : undefined) ||
				body.message ||
				`request failed with status ${response.status}`,
			response.status,
		);
	}
	return (await response.json()) as T;
}

export function listAlertRules(): Promise<AlertRule[]> {
	return request<AlertRule[]>("/rules");
}

export function listAlertHistory(ruleId?: string): Promise<AlertEvent[]> {
	const query = ruleId ? `?rule_id=${encodeURIComponent(ruleId)}` : "";
	return request<AlertEvent[]>(`/history${query}`);
}

export function createAlertRule(input: AlertRuleInput): Promise<AlertRule> {
	return request<AlertRule>("/rules", { method: "POST", body: JSON.stringify(input) });
}

export function updateAlertRule(id: string, input: Partial<AlertRuleInput>): Promise<AlertRule> {
	return request<AlertRule>(`/rules/${encodeURIComponent(id)}`, {
		method: "PATCH",
		body: JSON.stringify(input),
	});
}

export function deleteAlertRule(id: string): Promise<{ deleted: boolean }> {
	return request<{ deleted: boolean }>(`/rules/${encodeURIComponent(id)}`, { method: "DELETE" });
}

/** The windows the API can evaluate a percent-change rule over. */
export const PERCENT_WINDOWS: Array<{ seconds: number; label: string }> = [
	{ seconds: 300, label: "5 minutes" },
	{ seconds: 3600, label: "1 hour" },
	{ seconds: 21600, label: "6 hours" },
	{ seconds: 86400, label: "24 hours" },
];

export const METRIC_LABELS: Record<AlertMetric, string> = {
	price_usd: "price",
	price_change_pct: "change",
	volume_usd: "24h volume",
};
