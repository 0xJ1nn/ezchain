// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for the live book, the signer's public state and a live order. The server
// prices, sizes, signs and books; this module only carries what a person confirmed.

import { serverAuthorizationHeader } from "./api-auth";
import type { PaperMarkStatus, PaperPosition } from "./paper-api";
import { webMode } from "./runtime";

export type Book = "paper" | "live";

export interface LivePosition extends Omit<PaperPosition, "mode"> {
	mode: "live";
	mark_status: PaperMarkStatus;
}

export interface LiveAccount {
	mode: "live";
	/** False until live execution first runs. Every amount is then null, never zero. */
	opened: boolean;
	as_of: string;
	cash_usd: string | null;
	equity_usd: string | null;
	realized_usd: string | null;
	unrealized_usd: string | null;
	complete: boolean;
	positions: LivePosition[];
}

export interface SignerScope {
	owner: string;
	chain: string;
	token_allowlist: string[];
	max_per_trade_usd: string;
	max_per_day_usd: string;
	expires_at: string;
}

export interface SignerState {
	configured: boolean;
	reachable: boolean;
	unlocked: boolean;
	handle_id: string | null;
	address: string | null;
	fingerprint: string | null;
	scopes: SignerScope[];
	reason: string | null;
}

export interface LiveTrade {
	chain: string;
	token_address: string;
	side: "buy" | "sell";
	/** A buy names dollars. A sell names nothing and closes the position. */
	amount_usd?: string;
}

export interface LiveQuote {
	side: "buy" | "sell";
	amount_in: string;
	amount_out: string;
	min_amount_out: string;
	price_usd: string;
	network_fee_usd: string | null;
	max_priority_fee_lamports: number;
	confirm_token: string;
	expires_at: string;
	/** What holding the button accepts. The server refuses anything not listed. */
	warnings?: { code: string; message: string }[];
}

export interface LiveExecution {
	order_id: string;
	mode: "live";
	status: "filled" | "pending" | "refused" | "failed" | "unknown";
	transaction_hash: string | null;
	reason: string | null;
}

export type LiveRead<T> =
	| { ok: true; data: T }
	| { ok: false; error: { code: string; message: string } };

export class LiveOrderError extends Error {
	constructor(
		readonly code: string,
		message: string,
		/** The HTTP status, or 0 when no answer arrived. */
		readonly status = 0,
	) {
		super(message);
		this.name = "LiveOrderError";
	}
}

/**
 * Whether a failed order request proves that nothing was sent. Only the API's own typed
 * refusal does. No answer, a proxy error or a server fault leaves the order's fate open,
 * and so does an order that is already running under the same key.
 */
export function provesNothingSent(error: unknown): boolean {
	if (!(error instanceof LiveOrderError)) return false;
	if (error.code === "IDEMPOTENCY_CONFLICT") return false;
	return (error.status >= 400 && error.status < 500) || error.code === "GATE_NOT_MET";
}

export function readBook(value: string | string[] | undefined): Book {
	return value === "live" ? "live" : "paper";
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

async function read<T>(path: string, what: string): Promise<LiveRead<T>> {
	if (webMode() === "fixture") {
		return {
			ok: false,
			error: { code: "WEB_FIXTURE", message: `Sample data mode has no ${what}.` },
		};
	}
	try {
		const response = await fetch(`${apiBase()}${path}`, {
			cache: "no-store",
			headers: { accept: "application/json", ...serverAuthorizationHeader() },
		});
		if (!response.ok) {
			const failure = await detail(response);
			return { ok: false, error: { code: failure.code, message: failure.message } };
		}
		return { ok: true, data: (await response.json()) as T };
	} catch {
		return {
			ok: false,
			error: { code: "API_UNREACHABLE", message: `The ${what} could not be read.` },
		};
	}
}

async function detail(response: Response): Promise<LiveOrderError> {
	let body: { code?: unknown; message?: unknown } = {};
	try {
		body = (await response.json()).detail ?? {};
	} catch {
		body = {};
	}
	return new LiveOrderError(
		typeof body.code === "string" ? body.code : `HTTP_${response.status}`,
		typeof body.message === "string"
			? body.message
			: `The API answered with status ${response.status}.`,
		response.status,
	);
}

export const getLiveAccount = () => read<LiveAccount>("/api/v1/live/account", "live account");
export const getSignerState = () => read<SignerState>("/api/v1/vault/signer", "signer state");

// The browser only talks to the Next proxy, which adds the deployment token.
async function post<T>(path: string, body: unknown, pin?: string): Promise<T> {
	const response = await fetch(path, {
		method: "POST",
		cache: "no-store",
		headers: {
			"content-type": "application/json",
			accept: "application/json",
			...(pin ? { "x-ezchain-pin": pin } : {}),
		},
		body: JSON.stringify(body),
	});
	if (!response.ok) throw await detail(response);
	return (await response.json()) as T;
}

export const requestLiveQuote = (trade: LiveTrade) => post<LiveQuote>("/api/v1/live/quote", trade);

export const placeLiveOrder = (
	trade: LiveTrade,
	confirmToken: string,
	idempotencyKey: string,
	pin?: string,
) =>
	post<LiveExecution>(
		"/api/v1/live/orders",
		{ ...trade, confirm_token: confirmToken, idempotency_key: idempotencyKey },
		pin,
	);

export async function readLiveExecution(orderId: string): Promise<LiveExecution> {
	const response = await fetch(`/api/v1/live/executions/${encodeURIComponent(orderId)}`, {
		cache: "no-store",
	});
	if (!response.ok) throw await detail(response);
	return (await response.json()) as LiveExecution;
}
