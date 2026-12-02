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
