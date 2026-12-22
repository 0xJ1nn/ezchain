// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for the custody read model. The API owns the identity list and its
// policy; this module renders it and never invents one.

import { serverAuthorizationHeader } from "@/lib/api-auth";
import { webMode } from "@/lib/runtime";

export interface IdentityPolicy {
	label: string;
	chain: string;
	max_per_trade_usd: string;
	max_per_day_usd: string;
	token_allowlist: string[];
	enabled: boolean;
}

export interface SigningIdentity {
	handle_id: string;
	owner: string;
	custody: string;
	chain: string;
	address: string;
	fingerprint: string;
	policy: IdentityPolicy;
}

export type IdentitiesResult =
	| { ok: true; data: SigningIdentity[] }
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

export async function getSigningIdentities(): Promise<IdentitiesResult> {
	if (webMode() === "fixture") {
		return {
			ok: false,
			error: {
				code: "WEB_FIXTURE",
				message:
					"Sample data mode has no signing identities. Open the API build to see which key signs what.",
			},
		};
	}
	try {
		const response = await fetch(`${apiBase()}/api/v1/vault/identities`, {
			cache: "no-store",
			headers: {
				"content-type": "application/json",
				...serverAuthorizationHeader(),
			},
		});
		if (!response.ok) {
			let detail: { code?: unknown; message?: unknown } = {};
			try {
				detail = (await response.json()).detail ?? {};
			} catch {
				detail = {};
			}
			return {
				ok: false,
				error: {
					code: typeof detail.code === "string" ? detail.code : `HTTP_${response.status}`,
					message:
						typeof detail.message === "string"
							? detail.message
							: `the identity endpoint returned HTTP ${response.status}`,
				},
			};
		}
		return { ok: true, data: (await response.json()) as SigningIdentity[] };
	} catch (error) {
		return {
			ok: false,
			error: {
				code: "API_UNREACHABLE",
				message:
					error instanceof Error ? error.message : "the identity endpoint could not be reached",
			},
		};
	}
}
