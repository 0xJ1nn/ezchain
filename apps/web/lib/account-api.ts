// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed read-only client for the paper account read models.
//
// These endpoints are server projections: the UI formats them and never recomputes PnL,
// cost basis or equity. In fixture mode there is no fake substitute for a live read; the
// caller sees `FIXTURE_UNAVAILABLE` and renders an honest empty state.

import { serverAuthorizationHeader } from "./api-auth";
import { webMode } from "./paper-api";

export interface AccountSource {
	name: string;
	url?: string | null;
	observed_at: string;
}

export interface PaperLimits {
	mode: "paper";
	max_order_usd: string;
	max_position_usd: string;
	max_open_positions: number;
	max_daily_loss_usd: string;
	min_pair_age_minutes: number;
	min_liquidity_usd: string;
	paper_mark_max_order_usd: string;
	paper_fee_bps: number;
	max_quote_age_seconds: number;
	kill_switch: { active: boolean; reason?: string | null; updated_at?: string | null };
}

export interface PaperAlert {
	id: string;
	code: string;
	severity: "critical" | "warning" | "info";
	title: string;
	detail: string;
	created_at: string | null;
	resource: string | null;
}

export interface PaperAlerts {
	as_of: string;
	alerts: PaperAlert[];
}

export interface PerformanceToken {
	chain: string;
	token_address: string;
	symbol: string;
	realized_usd: string;
	unrealized_usd: string | null;
	fees_usd: string;
	trades: number;
	quantity: string;
	avg_cost_usd: string | null;
	mark_usd: string | null;
	market_value_usd: string | null;
}

export interface AttributionRow extends PerformanceToken {
	share_pct: string | null;
}

export interface PaperPerformance {
	mode: "paper";
	as_of: string;
	cash_usd: string;
	equity_usd: string | null;
	realized_usd: string;
	complete?: boolean;
	unrealized_usd: string | null;
	fees_usd: string;
	trades: number;
	wins: number;
	losses: number;
	win_rate_pct: string | null;
	open_positions: number;
	by_token: PerformanceToken[];
	daily_realized: { date: string; realized_usd: string; fees_usd: string }[];
	daily_pnl?: DailyPnl[];
	window?: string;
	chain?: string | null;
	source?: string;
	reason?: string | null;
	/** The book's change over 24h; absent when the API has no baseline. Never zero-filled. */
	change_24h_usd?: string | null;
	change_24h_pct?: string | null;
	/** The book's change over seven days; absent when the API has no baseline. Never zero-filled. */
	change_7d_usd?: string | null;
	change_7d_pct?: string | null;
	equity_series?: { t: string; timestamp?: string; value?: string | null; equity_usd?: string | null }[];
	realized_pnl_series?: { t: string; timestamp?: string; value?: string | null; realized_pnl_usd?: string | null }[];
	drawdown_series?: { t: string; timestamp?: string; value?: string | null; drawdown_pct?: string | null }[];
	series?: {
		equity?: { t: string; value?: string | null }[];
		realized_pnl?: { t: string; value?: string | null }[];
		drawdown?: { t: string; value?: string | null }[];
	};
	stats?: PerformanceStats | null;
}

/** One UTC day of net P&L, the API's calendar-heatmap rows. */
export interface DailyPnl {
	date: string;
	pnl_usd: string;
	fees_usd: string;
}

/**
 * Ledger-derived stats. A value is `insufficient_data` (the literal) when the ledger
 * does not hold enough evidence to define it; it is never a guessed number.
 */
export interface PerformanceStats {
	profit_factor: string;
	expectancy_usd: string;
	max_drawdown_pct: string;
	return_pct: string;
	best_trade_usd: string;
	worst_trade_usd: string;
	avg_win_usd: string;
	avg_loss_usd: string;
	avg_hold_time_seconds: string;
	sharpe_ratio: string;
	closed_trades: number;
	decided_trades: number;
	win_rate_pct: string | null;
}

export interface LedgerEntry {
	id: string;
	group_id: string;
	account: string;
	asset: string;
	amount: string;
	usd_value: string;
	kind: string;
	created_at: string;
}

export interface PaperOrder {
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

export interface PaperFill {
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

export interface MarketOverview {
	as_of: string;
	chains: {
		id: string;
		name: string;
		status: "ok" | "stale" | "no_data" | "error" | "scanning";
		rows: number;
		age_seconds: number | null;
		last_error: string | null;
	}[];
	totals: {
		chains: number;
		covered: number;
		stale: number;
		no_data: number;
		error: number;
		snapshots: number;
	};
}

export type ReadResult<T> =
	| { ok: true; data: T }
	| { ok: false; code: string; message: string };

const API_URL = process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000";

function apiBase(): string {
	return typeof window === "undefined" ? API_URL : "";
}

async function read<T>(path: string): Promise<ReadResult<T>> {
	if (webMode() === "fixture") {
		return {
			ok: false,
			code: "FIXTURE_UNAVAILABLE",
			message: "This read is not part of the labelled fixture set.",
		};
	}
	try {
		const response = await fetch(`${apiBase()}/api/v1${path}`, {
			cache: "no-store",
			headers: { accept: "application/json", ...serverAuthorizationHeader() },
		});
		if (!response.ok) {
			const payload = (await response.json().catch(() => null)) as
				| { detail?: { code?: string; message?: string } | string }
				| null;
			const detail = payload?.detail;
			return {
				ok: false,
				code:
					(typeof detail === "object" && detail?.code) ||
					`HTTP_${response.status}`,
				message:
					(typeof detail === "object" && detail?.message) ||
					(typeof detail === "string" ? detail : `API returned ${response.status}`),
			};
		}
		return { ok: true, data: (await response.json()) as T };
	} catch (error) {
		return {
			ok: false,
			code: "UPSTREAM_UNREACHABLE",
			message: error instanceof Error ? error.message : String(error),
		};
	}
}

export function getPaperLimits(): Promise<ReadResult<PaperLimits>> {
	return read("/paper/limits");
}

export function getPaperAlerts(): Promise<ReadResult<PaperAlerts>> {
	return read("/paper/alerts");
}

export function getPaperPerformance(
	window?: string,
	chain?: string,
): Promise<ReadResult<PaperPerformance>> {
	const query = new URLSearchParams();
	if (window) query.set("window", window);
	if (chain) query.set("chain", chain);
	const suffix = query.toString() ? `?${query.toString()}` : "";
	return read(`/paper/performance${suffix}`);
}

export function getPaperAttribution(): Promise<ReadResult<AttributionRow[]>> {
	return read("/paper/attribution");
}

export function getPaperLedger(limit = 200): Promise<ReadResult<LedgerEntry[]>> {
	return read(`/paper/ledger?limit=${limit}`);
}

export function getPaperOrders(limit = 10): Promise<ReadResult<PaperOrder[]>> {
	return read(`/paper/orders?limit=${limit}`);
}

export function getPaperFills(limit = 10): Promise<ReadResult<PaperFill[]>> {
	return read(`/paper/fills?limit=${limit}`);
}

export function getMarketOverview(): Promise<ReadResult<MarketOverview>> {
	return read("/markets/overview");
}
