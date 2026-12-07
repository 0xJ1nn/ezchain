// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for the agent model catalogue.
//
// The catalogue is metadata only: provider, model id, cost tier and whether this
// workspace already holds a key. The key itself never leaves the API, so the web app
// can say a model needs setting up but can never show or collect the key.

export type AgentModelTier = "free" | "your_key" | "paid";

export interface AgentModel {
	id: string;
	provider: string;
	label: string;
	tier: AgentModelTier;
	available: boolean;
	/** No credential is needed (a local endpoint or a free gateway). */
	keyless: boolean;
	/** This workspace holds an active key for the provider. Never the key itself. */
	has_key: boolean;
}

export interface AgentModelCatalog {
	models: AgentModel[];
}

export type AgentModelsResult =
	| { ok: true; data: AgentModelCatalog }
	| { ok: false; error: { code: string; message: string } };

interface ErrorEnvelope {
	code?: string;
	message?: string;
	detail?: { code?: string; message?: string } | string;
}

function apiBase() {
	// On the server Next needs an absolute URL. In the browser the server-side proxy at
	// /api/[...path] forwards to the API and injects the bearer token, so a relative path
	// keeps working on any origin without exposing the token.
	if (typeof window !== "undefined") return "";
	return (process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
}

async function get(path: string): Promise<unknown> {
	const response = await fetch(`${apiBase()}/api/v1${path}`, {
		cache: "no-store",
		headers: { accept: "application/json" },
	});
	if (!response.ok) {
		let body: ErrorEnvelope = {};
		try {
			body = (await response.json()) as ErrorEnvelope;
		} catch {
			// A non-JSON error body still fails closed with the HTTP status.
		}
		const detail = body.detail;
		const error = new Error(
			(typeof detail === "object" && detail?.message) ||
				(typeof detail === "string" ? detail : undefined) ||
				body.message ||
				`request failed with status ${response.status}`,
		) as Error & { code?: string };
		error.code =
			(typeof detail === "object" && detail?.code) || body.code || `HTTP_${response.status}`;
		throw error;
	}
	return response.json();
}

/** A model this workspace can open a chat on right now. */
export function usableModel(model: AgentModel): boolean {
	return model.available && (model.keyless || model.has_key);
}

/**
 * True only when the catalogue was read and nothing in it is usable. An unread
 * catalogue is unknown, and unknown is never shown as a setup problem.
 */
export function needsModelSetup(catalog: AgentModelCatalog | null): boolean {
	return catalog !== null && catalog.models.length > 0 && !catalog.models.some(usableModel);
}

export async function getAgentModels(): Promise<AgentModelsResult> {
	try {
		const data = (await get("/agent/models")) as AgentModelCatalog;
		return { ok: true, data: { models: data.models ?? [] } };
	} catch (error) {
		const typed = error as Error & { code?: string };
		return {
			ok: false,
			error: {
				code: typed.code ?? "API_UNREACHABLE",
				message: typed.message || "the API could not be reached",
			},
		};
	}
}
