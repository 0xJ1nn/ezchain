// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for the risk-limit read model. The API owns the taxonomy and the
// settings; this module renders the verdict. Sample-data mode shows no invented limits.

import { serverAuthorizationHeader } from "@/lib/api-auth";
import { webMode } from "@/lib/runtime";

export interface RiskCheck {
	code: string;
	message: string;
	user_mode: "warn" | "stop";
	agent_mode: "warn" | "stop";
}

export type RiskChecksResult =
	| { ok: true; data: { checks: RiskCheck[] } }
	| { ok: false; error: { code: string; message: string } };

export type RiskMode = "warn" | "stop";

export class RiskApiError extends Error {
	constructor(
		readonly code: string,
		message: string,
	) {
		super(message);
		this.name = "RiskApiError";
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

export async function updateRiskModes(
	modes: Record<string, RiskMode>,
): Promise<{ checks: RiskCheck[] }> {
	if (webMode() === "fixture") {
		throw new RiskApiError(
			"WEB_FIXTURE",
			"Saving a risk limit is a real write; sample mode cannot perform it.",
		);
	}
	// The browser only talks to the Next proxy, which injects the deployment token. No
	// token and no agent mode is ever sent from the browser (CONTRACT: keys stay server-side).
	const response = await fetch("/api/v1/risk/checks", {
		method: "PUT",
		cache: "no-store",
		headers: { "content-type": "application/json", accept: "application/json" },
		body: JSON.stringify({ modes }),
	});
	if (!response.ok) {
		let detail: { code?: unknown; message?: unknown } = {};
		try {
			detail = (await response.json()).detail ?? {};
		} catch {
			detail = {};
		}
		throw new RiskApiError(
			typeof detail.code === "string" ? detail.code : `HTTP_${response.status}`,
			typeof detail.message === "string"
				? detail.message
				: `risk-limit request failed with status ${response.status}`,
		);
	}
	return (await response.json()) as { checks: RiskCheck[] };
}

export async function getRiskChecks(): Promise<RiskChecksResult> {
	if (webMode() === "fixture") {
		return {
			ok: false,
			error: {
				code: "WEB_FIXTURE",
				message:
					"Sample data mode has no risk settings. Open the API build to see the limits this deployment enforces.",
			},
		};
	}
	try {
		const response = await fetch(`${apiBase()}/api/v1/risk/checks`, {
			cache: "no-store",
			headers: {
				"content-type": "application/json",
				...serverAuthorizationHeader(),
			},
		});
		if (!response.ok) throw new Error(`the API returned HTTP ${response.status}`);
		return { ok: true, data: (await response.json()) as { checks: RiskCheck[] } };
	} catch (error) {
		return {
			ok: false,
			error: {
				code: "API_UNREACHABLE",
				message:
					error instanceof Error ? error.message : "the risk-check endpoint could not be reached",
			},
		};
	}
}
