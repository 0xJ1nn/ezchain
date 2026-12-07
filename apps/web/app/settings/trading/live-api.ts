// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for live readiness and the switch request. The API owns every check and
// every limit; this module renders the verdict and never derives one.

import { serverAuthorizationHeader } from "@/lib/api-auth";
import { webMode } from "@/lib/runtime";

export interface ReadinessCheck {
	id: string;
	label: string;
	ok: boolean;
	detail: string;
	reason_code: string | null;
}

export interface LiveReadiness {
	mode: string;
	ready: boolean;
	failed_check: string | null;
	checks: ReadinessCheck[];
	limits: Record<string, string | string[] | null>;
}

export interface SwitchDecision {
	target: "paper" | "live";
	granted: boolean;
	ready: boolean;
	mode: string;
	switched: boolean;
	failed_check: string | null;
	reason_code: string | null;
	message: string;
	checks: ReadinessCheck[];
	limits: Record<string, string | string[] | null>;
}

export type ReadinessResult =
	| { ok: true; data: LiveReadiness }
	| { ok: false; error: { code: string; message: string } };

export class LiveApiError extends Error {
	constructor(
		readonly code: string,
		message: string,
	) {
		super(message);
		this.name = "LiveApiError";
	}
}

function apiBase(): string {
	const raw = (process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000").trim();
	try {
		const url = new URL(raw);
		if (url.protocol !== "http:" && url.protocol !== "https:") throw new Error("bad protocol");
		return `${url.protocol}//${url.host}`;
	} catch {
		return "http://127.0.0.1:8000";
	}
}

export async function getLiveReadiness(): Promise<ReadinessResult> {
	if (webMode() === "fixture") {
		return {
			ok: false,
			error: {
				code: "WEB_FIXTURE",
				message:
					"Sample data mode has no live readiness. Open the API build to see which check this instance would pass.",
			},
		};
	}
	try {
		const response = await fetch(`${apiBase()}/api/v1/vault/live-readiness`, {
			cache: "no-store",
			headers: { "content-type": "application/json", ...serverAuthorizationHeader() },
		});
		if (!response.ok) {
			return {
				ok: false,
				error: {
					code: `HTTP_${response.status}`,
					message: `the readiness endpoint returned HTTP ${response.status}`,
				},
			};
		}
		return { ok: true, data: (await response.json()) as LiveReadiness };
	} catch (error) {
		return {
			ok: false,
			error: {
				code: "API_UNREACHABLE",
				message:
					error instanceof Error ? error.message : "the readiness endpoint could not be reached",
			},
		};
	}
}

export async function requestLiveSwitch(
	target: "paper" | "live",
	acknowledgeRisk: boolean,
): Promise<SwitchDecision> {
	// The browser only talks to the Next proxy, which injects the deployment token.
	const response = await fetch("/api/v1/vault/live/switch", {
		method: "POST",
		cache: "no-store",
		headers: { "content-type": "application/json", accept: "application/json" },
		body: JSON.stringify({ target, acknowledge_risk: acknowledgeRisk }),
	});
	if (!response.ok) {
		let detail: { code?: unknown; message?: unknown } = {};
		try {
			detail = (await response.json()).detail ?? {};
		} catch {
			detail = {};
		}
		throw new LiveApiError(
			typeof detail.code === "string" ? detail.code : `HTTP_${response.status}`,
			typeof detail.message === "string"
				? detail.message
				: `the switch request failed with status ${response.status}`,
		);
	}
	return (await response.json()) as SwitchDecision;
}
