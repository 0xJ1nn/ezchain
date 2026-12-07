// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for the agent approval queue. The server owns every field: the
// stored intent, the risk decision with its reason codes, the expiry and the
// lifecycle status. Nothing here can send an order; approve and reject take an
// approval id and, for a reject, the person's reason.

import { serverAuthorizationHeader } from "./api-auth";

export interface ApprovalReason {
	code: string;
	message: string;
	detail?: unknown;
}

export interface ApprovalIntent {
	chain: string;
	token_address: string;
	side: string;
	amount_usd: string;
	idempotency_key: string;
	strategy_id?: string | null;
	quantity?: string | null;
	reduce_only?: boolean;
	risk_profile?: string | null;
}

export interface Approval {
	id: string;
	order_id: string;
	status:
		| "pending"
		| "approved"
		| "rejected"
		| "expired"
		| "superseded"
		| "executed"
		| "failed";
	next_action: "approve_or_reject" | "execute" | "none";
	intent: ApprovalIntent;
	risk_decision: {
		stage?: string | null;
		allowed?: boolean | null;
		reasons: ApprovalReason[];
		warnings: ApprovalReason[];
	};
	execution_reason?: string | null;
	decided_by?: { kind: string; id?: string | null } | null;
	decision_note?: string | null;
	created_at: string;
	expires_at?: string | null;
	decided_at?: string | null;
	executed_at?: string | null;
	mode?: string;
}

export type ApprovalsResult<T> =
	| { ok: true; data: T }
	| { ok: false; error: { code: string; message: string } };

const API_URL = process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000";

/** The shell controller opens the phone approval sheet with this event. */
export const PHONE_APPROVALS_EVENT = "ezchain:phone-approvals";

function apiBase(): string {
	return typeof window === "undefined" ? API_URL : "";
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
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
		let payload: unknown = null;
		try {
			payload = await response.json();
		} catch {
			payload = null;
		}
		const detail = (payload as { detail?: unknown } | null)?.detail;
		const code =
			typeof detail === "object" && detail && "code" in detail
				? String((detail as { code: unknown }).code)
				: `HTTP_${response.status}`;
		const message =
			typeof detail === "object" && detail && "message" in detail
				? String((detail as { message: unknown }).message)
				: `the approval request failed with status ${response.status}`;
		throw Object.assign(new Error(message), { code, status: response.status });
	}
	return (await response.json()) as T;
}

function failed(error: unknown): { ok: false; error: { code: string; message: string } } {
	const code = (error as { code?: unknown })?.code;
	return {
		ok: false,
		error: {
			code: typeof code === "string" ? code : "API_UNREACHABLE",
			message: error instanceof Error ? error.message : "the approval API could not be reached",
		},
	};
}

/** The queue, newest first. A read failure is returned, never shown as an empty queue. */
export async function getPendingApprovals(): Promise<ApprovalsResult<Approval[]>> {
	try {
		return { ok: true, data: await request<Approval[]>("/paper/approvals?status=pending&limit=50") };
	} catch (error) {
		return failed(error);
	}
}

/** Approve the stored order. The body is empty: the server executes what it stored. */
export async function approveApproval(id: string): Promise<ApprovalsResult<Approval>> {
	try {
		return {
			ok: true,
			data: await request<Approval>(`/paper/approvals/${encodeURIComponent(id)}/approve`, {
				method: "POST",
				body: JSON.stringify({}),
			}),
		};
	} catch (error) {
		return failed(error);
	}
}

/** Reject the stored order with the person's own reason (the API requires one). */
export async function rejectApproval(
	id: string,
	note: string,
): Promise<ApprovalsResult<Approval>> {
	try {
		return {
			ok: true,
			data: await request<Approval>(`/paper/approvals/${encodeURIComponent(id)}/reject`, {
				method: "POST",
				body: JSON.stringify({ note }),
			}),
		};
	} catch (error) {
		return failed(error);
	}
}
