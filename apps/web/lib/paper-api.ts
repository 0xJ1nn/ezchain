// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for the paper account, positions and strategy endpoints.
//
// EZCHAIN_WEB_MODE=fixture swaps the HTTP calls for the fixture view models so Playwright
// and offline UI work never depend on a running API. Fixture mode is visibly labelled by
// the pages; it is never presented as live data. Unknown money values stay null and the
// pages print an em dash — they never become zero.

import { serverAuthorizationHeader } from "./api-auth";
import { webMode as dataWebMode } from "./api";
import {
	fixtureStrategies,
	fixtureStrategyRuns,
	type Strategy,
	type StrategyKind,
	type StrategyParams,
	type StrategyRun,
	type StrategyStatus,
} from "./strategy-fixtures";

export type PaperApiMode = "fixture" | "live";

export interface Source {
	name: string;
	url?: string | null;
	observed_at: string;
}

export interface PaperPosition {
	chain: string;
	token_address: string;
	symbol: string;
	quantity: string;
	avg_cost_usd: string;
	mark_usd: string | null;
	market_value_usd: string | null;
	unrealized_usd: string | null;
	realized_usd: string;
	source: Source | null;
	/** The server's verdict on this mark's freshness. A client never re-derives it. */
	mark_status: PaperMarkStatus;
	/** Seconds since the observation, null when there is no usable one. */
	mark_age_seconds: number | null;
	mode: "paper";
	/** The snapshot's display name; absent when the read has no snapshot. */
	name?: string | null;
	/** The server's unrealized return against cost basis, percent; null when unpriced. */
	unrealized_pct?: string | null;
}

export interface PaperUnpricedPosition {
	chain: string;
	token_address: string;
	symbol: string;
	quantity: string;
}

export type PaperMarkStatus = "fresh" | "stale" | "unknown" | "future";

/** One chain's server-computed total. Native quantity lives on the asset row. */
export interface PaperChainComposition {
	chain: string;
	assets: number;
	unpriced_assets: number;
	market_value_usd: string | null;
	share_pct: string | null;
	mark_status: PaperMarkStatus;
}

/** One asset's server-computed contribution, including the USD cash settlement row. */
export interface PaperAssetComposition {
	chain: string;
	token_address: string | null;
	symbol: string;
	kind: "position" | "cash";
	quantity: string;
	mark_usd: string | null;
	market_value_usd: string | null;
	share_pct: string | null;
	source: Source | null;
	mark_status: PaperMarkStatus;
}

export interface PaperAccount {
	cash_usd: string;
	/** Null when any open position has no mark: a partial sum is never called equity. */
	equity_usd: string | null;
	realized_usd: string;
	unrealized_usd: string | null;
	complete: boolean;
	marks_unknown: boolean;
	known_market_value_usd: string;
	unpriced_positions: PaperUnpricedPosition[];
	by_chain: PaperChainComposition[];
	by_asset: PaperAssetComposition[];
	/** Optional in fixtures; the API always sends both. Read through the wallet helpers. */
	wallets?: PaperWallet[];
	by_wallet?: PaperWalletComposition[];
	positions: PaperPosition[];
	mode: "paper";
}

/** A paper wallet as /paper/wallets returns it. Paper mode travels with every row. */
export interface PaperWallet {
	id: string | null;
	chain: string;
	asset: string;
	label: string;
	balance_usd: string;
	mode: string;
}

/** One wallet's server-computed equity contribution. A null value stays unknown. */
export interface PaperWalletComposition {
	wallet_id: string | null;
	chain: string;
	asset: string;
	label: string;
	settled_usd: string;
	positions_usd: string | null;
	market_value_usd: string | null;
	share_pct: string | null;
	mark_status: "known" | "unknown";
}

export type PaperResult<T> =
	| { ok: true; mode: PaperApiMode; data: T }
	| { ok: false; mode: PaperApiMode; error: { code: string; message: string } };

/** One order attempt as the API returns it. A rejected row carries its reason codes. */
export interface PaperOrderRecord {
	id: string;
	chain: string;
	token_address: string;
	side: string;
	amount_usd: string;
	status: string;
	reason: string | null;
	quote_kind: string | null;
	created_at: string;
	filled_at: string | null;
}

export interface PaperFillRecord {
	id: string;
	order_id: string;
	chain: string;
	token_address: string;
	side: string;
	quantity: string;
	price_usd: string;
	notional_usd: string;
	fee_usd: string;
	quote_kind: string;
	created_at: string;
}

export interface ReconciliationCheck {
	id: string;
	ok: boolean;
	detail: string;
}

export interface ReconciliationTotals {
	genesis_usd: string;
	cash_usd: string;
	fills_cash_usd: string;
	open_positions: number;
	fills: number;
	filled_orders: number;
	orphan_fills: number;
	filled_orders_without_single_fill: number;
	negative_cash: number;
	negative_positions: number;
	quote_kinds: Record<string, number>;
}

export interface Reconciliation {
	ok: boolean;
	checks: ReconciliationCheck[];
	as_of: string;
	totals: ReconciliationTotals;
}

export interface KillSwitchState {
	active: boolean;
	reason: string | null;
	updated_at: string | null;
	/** The widest level the one persisted flag governs. */
	scope: "global";
	/** Both levels the flag applies at: global (every caller) and strategy (engine). */
	scopes: Array<"global" | "strategy">;
}

export interface StrategyInput {
	name: string;
	chain: string;
	token_address: string;
	token_symbol: string;
	kind: StrategyKind;
	params: StrategyParams;
	plugin_id?: string;
	plugin_version?: string;
	status?: StrategyStatus;
}

export interface StrategyPatch {
	name?: string;
	params?: StrategyParams;
	status?: StrategyStatus;
}

export class PaperApiError extends Error {
	readonly code: string;
	readonly status: number;

	constructor(code: string, message: string, status = 0) {
		super(message);
		this.name = "PaperApiError";
		this.code = code;
		this.status = status;
	}
}

export function webMode(): PaperApiMode {
	return dataWebMode();
}

function apiBase() {
	// On the server Next needs an absolute URL. In the browser the server-side proxy at
	// /api/[...path] forwards to the API and injects the bearer token, so a relative path
	// keeps working on any origin without exposing the token. Read the env per call so a
	// server runtime that swaps configuration (tests, sidecar reload) is observed.
	if (typeof window !== "undefined") return "";
	return (process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
}

interface ErrorEnvelope {
	code?: string;
	message?: string;
	detail?: { code?: string; message?: string } | string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
	const response = await fetch(`${apiBase()}/api/v1${path}`, {
		...init,
		cache: "no-store",
		headers: {
			"content-type": "application/json",
			...(init?.headers ?? {}),
			...serverAuthorizationHeader(),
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
		const code =
			(typeof detail === "object" && detail?.code) ||
			body.code ||
			`HTTP_${response.status}`;
		const message =
			(typeof detail === "object" && detail?.message) ||
			(typeof detail === "string" ? detail : undefined) ||
			body.message ||
			`request failed with status ${response.status}`;
		throw new PaperApiError(code, message, response.status);
	}

	if (response.status === 204) {
		return undefined as T;
	}
	return (await response.json()) as T;
}

async function capture<T>(work: () => Promise<T>): Promise<PaperResult<T>> {
	const mode = webMode();
	try {
		return { ok: true, mode, data: await work() };
	} catch (error) {
		const apiError = error instanceof PaperApiError ? error : null;
		return {
			ok: false,
			mode,
			error: {
				code: apiError?.code ?? "API_UNREACHABLE",
				message:
					apiError?.message ??
					(error instanceof Error ? error.message : "the API could not be reached"),
			},
		};
	}
}

function observed(secondsAgo: number) {
	return new Date(Date.now() - secondsAgo * 1000).toISOString();
}

const BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const AERO = "0x940181a94A35A4569E4529A3CDfB74e38FD98631";
const MOCHI = "7atgF8KQo4wJrD5ATGX7t1V2zVvykPJbFfNeVf1icFv1";
const SCAM = "5z3EqYQo9HiCEs3R84RCDMu2n7anpDMxR3T7dRntZ0bV";

// Fixture snapshot of the server view model. Numbers are already computed here, exactly
// as the API returns them. MOCHI has no mark, so the fixture account is incomplete:
// equity and unrealized are null, every share is null, and the known market value is
// labelled separately. Nothing here is summed by a page.
export const fixturePaperAccount: PaperAccount = {
	cash_usd: "9709.36",
	equity_usd: null,
	realized_usd: "12.10",
	unrealized_usd: null,
	complete: false,
	marks_unknown: true,
	known_market_value_usd: "136.44",
	unpriced_positions: [
		{
			chain: "solana",
			token_address: MOCHI,
			symbol: "MOCHI",
			quantity: "5927.00",
		},
	],
	by_chain: [
		{
			chain: "base",
			assets: 1,
			unpriced_assets: 0,
			market_value_usd: "67.90",
			share_pct: null,
			mark_status: "fresh",
		},
		{
			chain: "solana",
			assets: 3,
			unpriced_assets: 1,
			market_value_usd: null,
			share_pct: null,
			mark_status: "unknown",
		},
		{
			chain: "settlement",
			assets: 1,
			unpriced_assets: 0,
			market_value_usd: "9709.36",
			share_pct: null,
			mark_status: "fresh",
		},
	],
	by_asset: [
		{
			chain: "base",
			token_address: AERO,
			symbol: "AERO",
			kind: "position",
			quantity: "52.88",
			mark_usd: "1.2840",
			market_value_usd: "67.90",
			share_pct: null,
			source: { name: "dexscreener", observed_at: observed(3) },
			mark_status: "fresh",
		},
		{
			chain: "solana",
			token_address: BONK,
			symbol: "BONK",
			kind: "position",
			quantity: "2000000",
			mark_usd: "0.00003142",
			market_value_usd: "62.84",
			share_pct: null,
			source: { name: "jupiter", observed_at: observed(2) },
			mark_status: "fresh",
		},
		{
			chain: "solana",
			token_address: MOCHI,
			symbol: "MOCHI",
			kind: "position",
			quantity: "5927.00",
			mark_usd: null,
			market_value_usd: null,
			share_pct: null,
			source: null,
			mark_status: "unknown",
		},
		{
			chain: "solana",
			token_address: SCAM,
			symbol: "SCAM",
			kind: "position",
			quantity: "13703703",
			mark_usd: "0.00000041",
			market_value_usd: "5.70",
			share_pct: null,
			source: { name: "dexscreener", observed_at: observed(125) },
			mark_status: "stale",
		},
		{
			chain: "settlement",
			token_address: null,
			symbol: "USD",
			kind: "cash",
			quantity: "9709.36",
			mark_usd: "1",
			market_value_usd: "9709.36",
			share_pct: null,
			source: null,
			mark_status: "fresh",
		},
	],
	positions: fixturePositions(),
	mode: "paper",
};

/**
 * The complete shape of the same sample portfolio with MOCHI removed. Shares are the
 * server's precomputed percentages of $9,845.80; they sum to 100.00.
 */
export const fixturePaperAccountComplete: PaperAccount = {
	cash_usd: "9709.36",
	equity_usd: "9845.80",
	realized_usd: "12.10",
	unrealized_usd: "-129.20",
	complete: true,
	marks_unknown: false,
	known_market_value_usd: "136.44",
	unpriced_positions: [],
	by_chain: [
		{
			chain: "base",
			assets: 1,
			unpriced_assets: 0,
			market_value_usd: "67.90",
			share_pct: "0.69",
			mark_status: "fresh",
		},
		{
			chain: "solana",
			assets: 2,
			unpriced_assets: 0,
			market_value_usd: "68.54",
			share_pct: "0.70",
			mark_status: "stale",
		},
		{
			chain: "settlement",
			assets: 1,
			unpriced_assets: 0,
			market_value_usd: "9709.36",
			share_pct: "98.61",
			mark_status: "fresh",
		},
	],
	by_asset: [
		{
			chain: "base",
			token_address: AERO,
			symbol: "AERO",
			kind: "position",
			quantity: "52.88",
			mark_usd: "1.2840",
			market_value_usd: "67.90",
			share_pct: "0.69",
			source: { name: "dexscreener", observed_at: observed(3) },
			mark_status: "fresh",
		},
		{
			chain: "solana",
			token_address: BONK,
			symbol: "BONK",
			kind: "position",
			quantity: "2000000",
			mark_usd: "0.00003142",
			market_value_usd: "62.84",
			share_pct: "0.64",
			source: { name: "jupiter", observed_at: observed(2) },
			mark_status: "fresh",
		},
		{
			chain: "solana",
			token_address: SCAM,
			symbol: "SCAM",
			kind: "position",
			quantity: "13703703",
			mark_usd: "0.00000041",
			market_value_usd: "5.70",
			share_pct: "0.06",
			source: { name: "dexscreener", observed_at: observed(125) },
			mark_status: "stale",
		},
		{
			chain: "settlement",
			token_address: null,
			symbol: "USD",
			kind: "cash",
			quantity: "9709.36",
			mark_usd: "1",
			market_value_usd: "9709.36",
			share_pct: "98.61",
			source: null,
			mark_status: "fresh",
		},
	],
	positions: fixturePositions().filter((position) => position.mark_usd !== null),
	mode: "paper",
};

/** A flat, fully priced account: composition is settlement cash only. */
export const fixturePaperAccountFlat: PaperAccount = {
	cash_usd: "10000.00",
	equity_usd: "10000.00",
	realized_usd: "0.00",
	unrealized_usd: "0.00",
	complete: true,
	marks_unknown: false,
	known_market_value_usd: "0",
	unpriced_positions: [],
	by_chain: [
		{
			chain: "settlement",
			assets: 1,
			unpriced_assets: 0,
			market_value_usd: "10000.00",
			share_pct: "100.00",
			mark_status: "fresh",
		},
	],
	by_asset: [
		{
			chain: "settlement",
			token_address: null,
			symbol: "USD",
			kind: "cash",
			quantity: "10000.00",
			mark_usd: "1",
			market_value_usd: "10000.00",
			share_pct: "100.00",
			source: null,
			mark_status: "fresh",
		},
	],
	positions: [],
	mode: "paper",
};

function manyPosition(chain: string, token: string, symbol: string, secondsAgo: number): PaperPosition {
	return {
		chain,
		token_address: token,
		symbol,
		quantity: "10",
		avg_cost_usd: "10.00",
		mark_usd: "10.00",
		market_value_usd: "100.00",
		unrealized_usd: "0.00",
		realized_usd: "0.00",
		source: { name: "dexscreener", observed_at: observed(secondsAgo) },
		mark_status: "fresh",
		mark_age_seconds: secondsAgo,
		mode: "paper",
	};
}

/** Eleven priced positions across three chains plus settlement cash. */
export const fixturePaperAccountMany: PaperAccount = (() => {
	const positions = [
		["base", "0x000000000000000000000000000000000000b001", "ABT"],
		["solana", "So11111111111111111111111111111111111111101", "SOLA"],
		["ethereum", "0x000000000000000000000000000000000000c001", "ETHA"],
		["base", "0x000000000000000000000000000000000000b002", "BCP"],
		["solana", "So11111111111111111111111111111111111111102", "JUP"],
		["ethereum", "0x000000000000000000000000000000000000c002", "UNI"],
		["base", "0x000000000000000000000000000000000000b003", "DEG"],
		["solana", "So11111111111111111111111111111111111111103", "PYT"],
		["ethereum", "0x000000000000000000000000000000000000c003", "MKR"],
		["base", "0x000000000000000000000000000000000000b004", "TOS"],
		["solana", "So11111111111111111111111111111111111111104", "ORC"],
	].map(([chain, token, symbol], index) => manyPosition(chain, token, symbol, index + 1));
	const cash: PaperAssetComposition = {
		chain: "settlement",
		token_address: null,
		symbol: "USD",
		kind: "cash",
		quantity: "8900.00",
		mark_usd: "1",
		market_value_usd: "8900.00",
		share_pct: "89.00",
		source: null,
		mark_status: "fresh",
	};
	return {
		cash_usd: "8900.00",
		equity_usd: "10000.00",
		realized_usd: "0.00",
		unrealized_usd: "0.00",
		complete: true,
		marks_unknown: false,
		known_market_value_usd: "1100.00",
		unpriced_positions: [],
		by_chain: [
			{
				chain: "base",
				assets: 4,
				unpriced_assets: 0,
				market_value_usd: "400.00",
				share_pct: "4.00",
				mark_status: "fresh",
			},
			{
				chain: "solana",
				assets: 4,
				unpriced_assets: 0,
				market_value_usd: "400.00",
				share_pct: "4.00",
				mark_status: "fresh",
			},
			{
				chain: "ethereum",
				assets: 3,
				unpriced_assets: 0,
				market_value_usd: "300.00",
				share_pct: "3.00",
				mark_status: "fresh",
			},
			{
				chain: "settlement",
				assets: 1,
				unpriced_assets: 0,
				market_value_usd: "8900.00",
				share_pct: "89.00",
				mark_status: "fresh",
			},
		],
		by_asset: [
			...positions.map(
				(position): PaperAssetComposition => ({
					chain: position.chain,
					token_address: position.token_address,
					symbol: position.symbol,
					kind: "position",
					quantity: position.quantity,
					mark_usd: position.mark_usd,
					market_value_usd: position.market_value_usd,
					share_pct: "1.00",
					source: position.source,
					mark_status: "fresh",
				}),
			),
			cash,
		],
		positions,
		mode: "paper",
	};
})();

/** One priced position plus settlement cash: the smallest non-flat composition. */
export const fixturePaperAccountSingle: PaperAccount = {
	cash_usd: "9990.00",
	equity_usd: "10005.00",
	realized_usd: "0.00",
	unrealized_usd: "5.00",
	complete: true,
	marks_unknown: false,
	known_market_value_usd: "15.00",
	unpriced_positions: [],
	by_chain: [
		{
			chain: "base",
			assets: 1,
			unpriced_assets: 0,
			market_value_usd: "15.00",
			share_pct: "0.15",
			mark_status: "fresh",
		},
		{
			chain: "settlement",
			assets: 1,
			unpriced_assets: 0,
			market_value_usd: "9990.00",
			share_pct: "99.85",
			mark_status: "fresh",
		},
	],
	by_asset: [
		{
			chain: "base",
			token_address: AERO,
			symbol: "AERO",
			kind: "position",
			quantity: "10",
			mark_usd: "1.50",
			market_value_usd: "15.00",
			share_pct: "0.15",
			source: { name: "dexscreener", observed_at: observed(2) },
			mark_status: "fresh",
		},
		{
			chain: "settlement",
			token_address: null,
			symbol: "USD",
			kind: "cash",
			quantity: "9990.00",
			mark_usd: "1",
			market_value_usd: "9990.00",
			share_pct: "99.85",
			source: null,
			mark_status: "fresh",
		},
	],
	positions: [
		{
			chain: "base",
			token_address: AERO,
			symbol: "AERO",
			quantity: "10",
			avg_cost_usd: "1.00",
			mark_usd: "1.50",
			market_value_usd: "15.00",
			unrealized_usd: "5.00",
			realized_usd: "0.00",
			source: { name: "dexscreener", observed_at: observed(2) },
			mark_status: "fresh",
			mark_age_seconds: 2,
			mode: "paper",
		},
	],
	mode: "paper",
};

/**
 * A legacy-shaped payload whose unmarked row still carries a source. The server now
 * strips it; this fixture proves the dashboard refuses to present an age as a mark.
 */
export const fixturePaperAccountUnpricedSource: PaperAccount = {
	...fixturePaperAccount,
	by_asset: fixturePaperAccount.by_asset.map((row) =>
		row.mark_status === "unknown"
			? { ...row, source: { name: "dexscreener", observed_at: observed(4) } }
			: row,
	),
};

function fixturePositions(): PaperPosition[] {
	return [
		{
			chain: "solana",
			token_address: BONK,
			symbol: "BONK",
			quantity: "2000000",
			avg_cost_usd: "0.00002181",
			mark_usd: "0.00003142",
			market_value_usd: "62.84",
			unrealized_usd: "19.22",
			name: "Bonk",
			unrealized_pct: "44.06235671710224667583677212",
			realized_usd: "18.90",
			source: { name: "jupiter", observed_at: observed(2) },
			mark_status: "fresh",
			mark_age_seconds: 2,
			mode: "paper",
		},
		{
			chain: "base",
			token_address: AERO,
			symbol: "AERO",
			quantity: "52.88",
			avg_cost_usd: "1.4000",
			mark_usd: "1.2840",
			market_value_usd: "67.90",
			unrealized_usd: "-6.12",
			realized_usd: "0.00",
			source: { name: "dexscreener", observed_at: observed(3) },
			mark_status: "fresh",
			mark_age_seconds: 3,
			mode: "paper",
		},
		{
			chain: "solana",
			token_address: MOCHI,
			symbol: "MOCHI",
			quantity: "5927.00",
			avg_cost_usd: "0.004218",
			mark_usd: null,
			market_value_usd: null,
			unrealized_usd: null,
			realized_usd: "0.00",
			source: null,
			mark_status: "unknown",
			mark_age_seconds: null,
			mode: "paper",
		},
		{
			chain: "solana",
			token_address: SCAM,
			symbol: "SCAM",
			quantity: "13703703",
			avg_cost_usd: "0.00001080",
			mark_usd: "0.00000041",
			market_value_usd: "5.70",
			unrealized_usd: "-142.30",
			realized_usd: "0.00",
			// 45s old but stale: the deployment's mark budget is shorter than the old
			// client-side 60s, and only the server's verdict may label this row.
			source: { name: "dexscreener", observed_at: observed(45) },
			mark_status: "stale",
			mark_age_seconds: 45,
			mode: "paper",
		},
	];
}

export const fixturePaperPositions: PaperPosition[] = fixturePositions();

/**
 * The same positions with an observation source leaked onto the unmarked MOCHI row. A
 * source belongs to a mark; the API nulls it when ``price_usd`` is null, so this fixture
 * proves the page does not present a stale server leak as a mark age.
 */
export const fixturePaperPositionsUnpricedSource: PaperPosition[] = fixturePositions().map(
	(position) =>
		position.mark_usd === null && position.source === null
			? { ...position, source: { name: "dexscreener", observed_at: observed(4) } }
			: position,
);

function clonePositions(positions: PaperPosition[]) {
	return positions.map((position) => ({
		...position,
		source: position.source ? { ...position.source } : null,
	}));
}

export async function getPaperAccount(): Promise<PaperResult<PaperAccount>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			return {
				...fixturePaperAccount,
				positions: clonePositions(fixturePaperAccount.positions),
			};
		}
		return request<PaperAccount>("/paper/account");
	});
}

export async function getPaperPositions(): Promise<PaperResult<PaperPosition[]>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			return clonePositions(fixturePaperPositions);
		}
		return request<PaperPosition[]>("/paper/positions");
	});
}

/**
 * Fixture paper wallets mirror the server's declared wallets: one settlement wallet and
 * one per chain the paper account holds. They are paper rows, never custody wallets, and
 * carry no address or key material.
 */
export const fixturePaperWallets: PaperWallet[] = [
	{
		id: "wallet_solana",
		chain: "solana",
		asset: "SOL",
		label: "Solana paper wallet",
		balance_usd: "10.00",
		mode: "paper",
	},
	{
		id: "wallet_base",
		chain: "base",
		asset: "ETH",
		label: "Base paper wallet",
		balance_usd: "0.00",
		mode: "paper",
	},
	{
		id: "wallet_ethereum",
		chain: "ethereum",
		asset: "ETH",
		label: "Ethereum paper wallet",
		balance_usd: "0.00",
		mode: "paper",
	},
	{
		id: null,
		chain: "unallocated",
		asset: "USD",
		label: "Unallocated",
		balance_usd: "0.00",
		mode: "paper",
	},
];

/** Fixture composition: settled cash is known; a chain with an unpriced mark stays null. */
export const fixturePaperWalletCompositions: PaperWalletComposition[] = [
	{
		wallet_id: "wallet_solana",
		chain: "solana",
		asset: "SOL",
		label: "Solana paper wallet",
		settled_usd: "10.00",
		positions_usd: "0.00",
		market_value_usd: "10.00",
		share_pct: "0.10",
		mark_status: "known",
	},
	{
		wallet_id: "wallet_base",
		chain: "base",
		asset: "ETH",
		label: "Base paper wallet",
		settled_usd: "0.00",
		positions_usd: null,
		market_value_usd: null,
		share_pct: null,
		mark_status: "unknown",
	},
	{
		wallet_id: "wallet_ethereum",
		chain: "ethereum",
		asset: "ETH",
		label: "Ethereum paper wallet",
		settled_usd: "0.00",
		positions_usd: null,
		market_value_usd: null,
		share_pct: null,
		mark_status: "unknown",
	},
	{
		wallet_id: null,
		chain: "unallocated",
		asset: "USD",
		label: "Unallocated",
		settled_usd: "0.00",
		positions_usd: null,
		market_value_usd: null,
		share_pct: null,
		mark_status: "unknown",
	},
];

export async function getPaperWallets(): Promise<PaperResult<PaperWallet[]>> {
	return capture(async () => {
		if (webMode() === "fixture") return [...fixturePaperWallets];
		return request<PaperWallet[]>("/paper/wallets");
	});
}

export async function getPaperWalletCompositions(): Promise<PaperResult<PaperWalletComposition[]>> {
	return capture(async () => {
		if (webMode() === "fixture") return [...fixturePaperWalletCompositions];
		const account = await request<PaperAccount>("/paper/account");
		return account.by_wallet ?? [];
	});
}

export interface PaperSnapshot {
	mode: PaperApiMode;
	account: PaperResult<PaperAccount>;
	positions: PaperResult<PaperPosition[]>;
}

export async function getPaperSnapshot(): Promise<PaperSnapshot> {
	const [account, positions] = await Promise.all([getPaperAccount(), getPaperPositions()]);
	return { mode: webMode(), account, positions };
}

function boundedLimit(limit: number): number {
	return Math.min(200, Math.max(1, Math.floor(limit)));
}

/** The API refuses an offset past 10 000; a client never asks beyond that. */
function boundedOffset(offset: number): number {
	return Math.min(10000, Math.max(0, Math.floor(offset)));
}

export async function getPaperOrders(
	limit = 100,
	offset = 0,
): Promise<PaperResult<PaperOrderRecord[]>> {
	const bounded = boundedLimit(limit);
	const from = boundedOffset(offset);
	return capture(async () => {
		if (webMode() === "fixture") {
			const fixtures = await import("./ops-fixtures");
			return fixtures.fixtureOrders(bounded, from);
		}
		return request<PaperOrderRecord[]>(`/paper/orders?limit=${bounded}&offset=${from}`);
	});
}

export async function getPaperFills(
	limit = 100,
	offset = 0,
): Promise<PaperResult<PaperFillRecord[]>> {
	const bounded = boundedLimit(limit);
	const from = boundedOffset(offset);
	return capture(async () => {
		if (webMode() === "fixture") {
			const fixtures = await import("./ops-fixtures");
			return fixtures.fixtureFills(bounded, from);
		}
		return request<PaperFillRecord[]>(`/paper/fills?limit=${bounded}&offset=${from}`);
	});
}

/**
 * Read-only proof that the journal, fills and orders agree. Fixture mode does not invent
 * a reconciliation report: the endpoint runs database checks that a preview cannot prove.
 */
export async function getReconciliation(): Promise<PaperResult<Reconciliation>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			throw new PaperApiError(
				"FIXTURE_NOT_PROBED",
				"Reconciliation is computed from the paper database and is not probed in fixture mode.",
			);
		}
		return request<Reconciliation>("/paper/reconciliation");
	});
}

export async function getKillSwitch(): Promise<PaperResult<KillSwitchState>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			return {
				active: false,
				reason: null,
				updated_at: null,
				scope: "global",
				scopes: ["global", "strategy"],
			};
		}
		return request<KillSwitchState>("/system/kill-switch");
	});
}

/**
 * Arm or release the persisted strategy switch. Like every mutation this always reaches
 * the API, including from a fixture build: a preview must never invent an operator action.
 */
export async function setKillSwitch(
	active: boolean,
	reason: string | null,
): Promise<KillSwitchState> {
	return request<KillSwitchState>("/system/kill-switch", {
		method: "POST",
		body: JSON.stringify({ active, reason }),
	});
}


export async function getStrategies(): Promise<PaperResult<Strategy[]>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			return fixtureStrategies.map((strategy) => ({
				...strategy,
				params: { ...strategy.params },
			}));
		}
		const rows = await request<Strategy[]>("/strategies");
		return rows.map(normalizeStrategy);
	});
}

/** One strategy's own PAPER performance, never the whole account's. */
export interface StrategyPerformance {
	strategy_id: string;
	label: "PAPER";
	realized_pnl_usd: string;
	unrealized_pnl_usd: string | null;
	fees_usd: string;
	trades: number;
	wins: number;
	losses: number;
	win_rate_pct: string | null;
	open_quantity: string | null;
	avg_cost_usd: string | null;
	mark_usd: string | null;
	market_value_usd: string | null;
	complete: boolean;
	marks_unknown: boolean;
	equity_curve: Record<string, string>[];
	window: string;
	source: string;
	reason: string | null;
}

export async function getStrategyPerformance(
	id: string,
	window?: string,
): Promise<PaperResult<StrategyPerformance>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			throw new PaperApiError(
				"FIXTURE_UNAVAILABLE",
				"This read is not part of the labelled fixture set.",
			);
		}
		const query = window ? `?window=${encodeURIComponent(window)}` : "";
		return request<StrategyPerformance>(`/strategies/${id}/performance${query}`);
	});
}

export async function getStrategy(id: string): Promise<PaperResult<Strategy>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			const found = fixtureStrategies.find((strategy) => strategy.id === id);
			if (!found) {
				throw new PaperApiError("STRATEGY_NOT_FOUND", "strategy not found", 404);
			}
			return { ...found, params: { ...found.params } };
		}
		return normalizeStrategy(await request<Strategy>(`/strategies/${id}`));
	});
}

export async function getStrategyRuns(id: string): Promise<PaperResult<StrategyRun[]>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			return fixtureStrategyRuns
				.filter((run) => run.strategy_id === id)
				.sort((a, b) => b.created_at.localeCompare(a.created_at))
				.map((run) => ({ ...run, inputs: { ...run.inputs } }));
		}
		return request<StrategyRun[]>(`/strategies/${id}/runs`);
	});
}

export async function getAllStrategyRuns(): Promise<PaperResult<StrategyRun[]>> {
	return capture(async () => {
		if (webMode() === "fixture") {
			return [...fixtureStrategyRuns]
				.sort((a, b) => b.created_at.localeCompare(a.created_at))
				.map((run) => ({ ...run, inputs: { ...run.inputs } }));
		}
		const strategies = await request<Strategy[]>("/strategies");
		const runs = await Promise.all(
			strategies.map((strategy) => request<StrategyRun[]>(`/strategies/${strategy.id}/runs`)),
		);
		return runs.flat().sort((a, b) => b.created_at.localeCompare(a.created_at));
	});
}

// Mutations are browser calls in live mode. Fixture mode keeps a page-local session
// store in the strategy client; the API is never touched.
export async function createStrategy(input: StrategyInput): Promise<Strategy> {
	return normalizeStrategy(
		await request<Strategy>("/strategies", {
			method: "POST",
			body: JSON.stringify(input),
		}),
	);
}

export async function patchStrategy(id: string, patch: StrategyPatch): Promise<Strategy> {
	return normalizeStrategy(
		await request<Strategy>(`/strategies/${id}`, {
			method: "PATCH",
			body: JSON.stringify(patch),
		}),
	);
}

export async function deleteStrategy(id: string): Promise<void> {
	await request<void>(`/strategies/${id}`, { method: "DELETE" });
}

export async function runStrategy(id: string): Promise<StrategyRun> {
	return request<StrategyRun>(`/strategies/${id}/run`, { method: "POST" });
}

function normalizeStrategy(row: Strategy): Strategy {
	return {
		...row,
		kind: row.kind as StrategyKind,
		status: row.status as StrategyStatus,
		params: row.params ?? {},
	};
}
