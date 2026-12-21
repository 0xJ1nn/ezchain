// SPDX-License-Identifier: AGPL-3.0-or-later
// Typed client for the ezCHAIN API (v1).
//
// Two data modes, chosen by the explicit `EZCHAIN_WEB_MODE` switch:
//   fixture — deterministic local data for tests and offline UI work. The pages say
//             FIXTURE on screen; nothing pretends to be a live feed.
//   live    — fetch the API and throw `ApiError`. There is no silent fallback: a failed
//             live request renders a reason code, never fixture rows.
// An unset switch means `live` (the product default). Tests set `fixture` explicitly.
// Any other value is an error.
//
// Reads are mode-switched. Writes (`postPaperOrder`) always reach the API so a fixture
// build can never fabricate a fill.
//
// The UI formats only. Numbers arrive as decimal strings from the API; this module never
// does PnL or quote arithmetic (CONTRACT I3/I10/I12).

import { serverAuthorizationHeader } from "./api-auth";

export type WebMode = "fixture" | "live";

/**
 * Whether this build was compiled with the fixture boundary.
 *
 * `next.config.ts` inlines it from `EZCHAIN_WEB_FIXTURES` at build time. A live build is
 * "0": fixture modules may still sit in the source tree, but no runtime switch can select
 * them. The Playwright gate builds with the flag set; a deployment never does.
 *
 * It is a function so the Playwright runner (which is not the built bundle) can give the
 * test process the same boundary the web build has without changing what ships.
 */
export function fixturesCompiled(): boolean {
	return process.env.EZCHAIN_FIXTURES_COMPILED === "1";
}

/**
 * The one mode decision, pure so the boundary is testable without a second server.
 *
 * An unset switch means live (the product default). `fixture` is accepted only in a build
 * compiled with the boundary; any other value is an error rather than a silent fallback.
 */
export function resolveWebMode(value: string | undefined, compiled: boolean): WebMode {
	if (value === "fixture") {
		if (!compiled) {
			throw new ApiError({
				code: "WEB_MODE_INVALID",
				message:
					'EZCHAIN_WEB_MODE=fixture is refused: this build has no fixture boundary. Set EZCHAIN_WEB_FIXTURES=1 when building to compile it in.',
			});
		}
		return "fixture";
	}
	if (value === undefined || value === "" || value === "live") return "live";
	throw new ApiError({
		code: "WEB_MODE_INVALID",
		message: `EZCHAIN_WEB_MODE must be "fixture" or "live", got "${value}"`,
	});
}
export type MarketSort = "trending" | "liquidity" | "new" | "change_h24" | "pair_age";
export type MarketSortSemantics = "global_sort" | "per_chain_sort" | "per_chain_round_robin";
export type Side = "buy" | "sell";

export interface Source {
	name: string;
	url: string | null;
	observed_at: string;
}

export interface MarketRow {
	chain: string;
	pair_address: string;
	dex: string;
	base_token: string;
	quote_token: string;
	symbol: string;
	name: string;
	price_usd: string;
	liquidity_usd: string | null;
	volume_24h_usd: string | null;
	price_change_m5: string | null;
	price_change_h1: string | null;
	price_change_h6: string | null;
	price_change_h24: string | null;
	pair_created_at: string | null;
	url: string | null;
	source: Source;
}

export interface DiscoveryMetric {
	value: string | null;
	known: boolean;
	unit: string;
	source: Source;
	age_seconds: number | null;
}

export interface DiscoverySafetyCheck {
	name: string;
	status: "verified" | "flagged" | "unknown";
	reason: string;
	observed: string | null;
}

export interface DiscoverySafety {
	status: "verified" | "flagged" | "unknown";
	reason: string;
	checked_at: string | null;
	source: Source | null;
	checks: DiscoverySafetyCheck[];
}

export interface DiscoveryBonding {
	progress_pct: string | null;
	progress_known: boolean;
	migration_state: "unknown" | "bonding" | "migrated";
	source: Source | null;
	observed_at: string | null;
}

/** One new pair as `/v1/discovery/new-pairs` returns it: numbers with source and age,
 * plus the safety evidence behind `tradeable`. */
export interface DiscoveryNewPair {
	chain: string;
	token_address: string;
	pair_address: string;
	dex: string;
	symbol: string;
	name: string;
	url: string | null;
	pair_created_at: string | null;
	pair_age_seconds: number | null;
	price_usd: DiscoveryMetric;
	liquidity_usd: DiscoveryMetric;
	volume_24h_usd: DiscoveryMetric;
	price_change_h24_pct: DiscoveryMetric;
	source: Source;
	observed_at: string;
	age_seconds: number | null;
	stale: boolean;
	safety: DiscoverySafety;
	tradeable: boolean;
	not_tradeable_reason: string | null;
	bonding: DiscoveryBonding;
	trade_warning: string | null;
}

/** One number on a new-pair row: its value, its source and how old that answer is. */
export interface DiscoveryMetric {
	value: string | null;
	known: boolean;
	unit: string;
	source: Source;
	age_seconds: number | null;
}

export interface DiscoverySafetyCheck {
	name: string;
	status: "verified" | "flagged" | "unknown";
	reason: string;
	observed: string | null;
}

export interface DiscoverySafety {
	status: "verified" | "flagged" | "unknown";
	reason: string;
	checked_at: string | null;
	source: Source | null;
	checks: DiscoverySafetyCheck[];
}

/** Bonding/migration state when the source provides it; unknown is never zero. */
export interface DiscoveryBonding {
	progress_pct: string | null;
	progress_known: boolean;
	migration_state: "unknown" | "bonding" | "migrated";
	source: Source | null;
	observed_at: string | null;
}

export interface DiscoveryNewPair {
	chain: string;
	token_address: string;
	pair_address: string;
	dex: string;
	symbol: string;
	name: string;
	url: string | null;
	pair_created_at: string | null;
	pair_age_seconds: number | null;
	price_usd: DiscoveryMetric;
	liquidity_usd: DiscoveryMetric;
	volume_24h_usd: DiscoveryMetric;
	price_change_h24_pct: DiscoveryMetric;
	source: Source;
	observed_at: string;
	age_seconds: number | null;
	stale: boolean;
	safety: DiscoverySafety;
	tradeable: boolean;
	not_tradeable_reason: string | null;
	bonding: DiscoveryBonding;
	trade_warning: string | null;
}

export interface DiscoveryAppliedFilters {
	min_age_seconds: number | null;
	max_age_seconds: number | null;
	min_liquidity_usd: string | null;
	min_volume_usd: string | null;
	min_change_pct: string | null;
	max_change_pct: string | null;
	source: string | null;
	safety_status: string | null;
}

export interface DiscoveryApplied {
	chain: string;
	min_pair_age_seconds: number;
	max_pair_age_seconds: number;
	min_liquidity_usd: string;
	max_mark_age_seconds: number;
	safety_probe_usd: string;
	candidate_rows: number;
	candidate_sort: string;
	limit: number;
	filters: DiscoveryAppliedFilters;
}

export interface DiscoveryCoverage {
	candidates: number;
	deduped: number;
	dropped: Record<string, number>;
	truncated: boolean;
	chains: MarketCoverage[] | null;
}

export interface NewPairsList {
	chain: string;
	as_of: string;
	rows: DiscoveryNewPair[];
	total: number;
	limit: number;
	truncated: boolean;
	reason: string | null;
	tradeable_on_page: number;
	coverage: DiscoveryCoverage;
	applied: DiscoveryApplied;
	source: Source;
	stale: boolean;
	safety_policy: "fail_closed";
}

export interface DiscoveryFilterPreset {
	id: string;
	name: string;
	chain: string;
	min_age_seconds: number | null;
	max_age_seconds: number | null;
	min_liquidity_usd: string | null;
	min_volume_usd: string | null;
	min_change_pct: string | null;
	max_change_pct: string | null;
	source: string | null;
	safety_status: string | null;
	created_at: string | null;
	updated_at: string | null;
}

export type DiscoveryFilterPresetInput = Omit<
	DiscoveryFilterPreset,
	"id" | "created_at" | "updated_at"
>;

export interface MarketCoverage {
	chain: string;
	requested: number;
	returned: number;
	reason: "pairs" | "no_pairs" | "no_seeds" | "timeout" | "error";
}

export interface MarketFilters {
	chain: string;
	q: string | null;
	dex: string | null;
	min_liquidity_usd: string | null;
	min_volume_24h_usd: string | null;
	min_change_h24: string | null;
	max_change_h24: string | null;
	min_pair_age_minutes: number | null;
	max_pair_age_minutes: number | null;
	unknown_excluded: Record<string, number>;
}

export interface MarketPopulation {
	chains_scanned: number | null;
	addresses_requested: number | null;
	rows_discovered: number;
	rows_after_filters: number;
	rows_returned: number;
	truncated: boolean;
	sort: MarketSort;
	sort_semantics: MarketSortSemantics;
}

export interface MarketList {
	rows: MarketRow[];
	source: Source;
	stale: boolean;
	coverage: MarketCoverage[] | null;
	ordered_by: "chain_round_robin" | "per_chain_sort" | "global_sort";
	sort: MarketSort;
	sort_semantics: MarketSortSemantics;
	offset: number;
	limit: number;
	total: number;
	has_more: boolean;
	next_offset: number | null;
	next_cursor?: string | null;
	truncated?: boolean;
	applied_filters: MarketFilters;
	population: MarketPopulation;
}

export interface ChainCapabilities {
	browse: boolean;
	paper_execute: boolean;
	live_execute: boolean;
	quote_kind: string;
	quote_providers?: string[];
	executable_quotes?: boolean;
	candles?: boolean;
}

export interface Chain {
	id: string;
	name: string;
	family: string;
	native_asset: string;
	tier: string;
	capabilities: ChainCapabilities;
	venues: string[];
	notes: string;
}

export interface PairInfo {
	pair_address: string;
	dex: string;
	quote_token: string;
	price_usd: string;
	liquidity_usd: string | null;
	volume_24h_usd: string | null;
	url: string | null;
}

/**
 * One informatics value with its provenance. `known: false` means the source did not
 * answer: `value` is null then, never a zero, and `source` still names who was asked.
 */
export interface EvidenceField {
	value: string | null;
	known: boolean;
	status: "known" | "unknown" | "stale";
	source: Source | null;
	observed_at: string | null;
	age_seconds: number | null;
}

export interface TokenSocials {
	website: EvidenceField;
	twitter: EvidenceField;
	telegram: EvidenceField;
}

/** The token endpoint's safety/informatics evidence (#694), one field per check. */
export interface TokenSafetyReport {
	mint_authority: EvidenceField;
	freeze_authority: EvidenceField;
	lp_burned_or_locked: EvidenceField;
	buy_tax_pct: EvidenceField;
	sell_tax_pct: EvidenceField;
	top10_holder_share_pct: EvidenceField;
	dev_holding_pct: EvidenceField;
	dev_sold: EvidenceField;
	bundlers_pct: EvidenceField;
	snipers_pct: EvidenceField;
	insiders_pct: EvidenceField;
	holder_count: EvidenceField;
	holder_trend: EvidenceField;
	token_age_seconds: EvidenceField;
	socials: TokenSocials;
}

export interface TokenSnapshot {
	chain: string;
	address: string;
	symbol: string;
	name: string;
	price_usd: string | null;
	liquidity_usd: string | null;
	volume_24h_usd: string | null;
	price_change_m5: string | null;
	price_change_h1: string | null;
	price_change_h6: string | null;
	price_change_h24: string | null;
	pairs: PairInfo[];
	safety: Record<string, unknown>;
	safety_report: TokenSafetyReport;
	source: Source | null;
	stale: boolean;
}

/** One closed OHLCV bar. Prices and volumes are decimal strings; unknown volume is null. */
export interface Candle {
	open_time: string;
	close_time: string;
	timeframe_seconds: number;
	open: string;
	high: string;
	low: string;
	close: string;
	volume: string | null;
}

/**
 * One served metadata value. `known` is false when the source answered without the
 * field; `value` is then null and the UI prints an em dash with a reason, never zero.
 * `source` and `observed_at` name the provider that was asked.
 */
export interface MetadataMetric {
	value: string | boolean | null;
	known: boolean;
	unit: string;
	source: Source | null;
	observed_at: string | null;
}

/** A safety verdict. `unknown` is a first-class status, never a false pass. */
export interface MetadataCheck {
	status: "pass" | "fail" | "unknown";
	value: string | boolean | null;
	reason: string | null;
	source: Source | null;
	observed_at: string | null;
}

/** One activity window: 5m, 1h, 6h or 24h. */
export interface MetadataWindow {
	price_change_pct: MetadataMetric;
	buys: MetadataMetric;
	sells: MetadataMetric;
	buy_volume_usd: MetadataMetric;
	sell_volume_usd: MetadataMetric;
	buying_makers: MetadataMetric;
	selling_makers: MetadataMetric;
	bsr: MetadataMetric;
}

/** `/tokens/{chain}/{address}/metadata`: one read per token, provenance on every value. */
export interface TokenMetadata {
	chain: string;
	address: string;
	symbol: MetadataMetric;
	name: MetadataMetric;
	market: {
		price_usd: MetadataMetric;
		market_cap_usd: MetadataMetric;
		fdv_usd: MetadataMetric;
		liquidity_usd: MetadataMetric;
		liquidity_change_pct: MetadataMetric;
	};
	liquidity: {
		state: MetadataMetric;
		lp_burned_pct: MetadataMetric;
		lp_locked_pct: MetadataMetric;
		lp_lock_duration_seconds: MetadataMetric;
	};
	holders: {
		count: MetadataMetric;
		change_h1_pct: MetadataMetric;
		top_10_pct: MetadataMetric;
		dev_holdings_pct: MetadataMetric;
	};
	pair_age_seconds: MetadataMetric;
	windows: Record<string, MetadataWindow>;
	safety: {
		checks: Record<string, MetadataCheck>;
		buy_tax_pct: MetadataMetric;
		sell_tax_pct: MetadataMetric;
	};
	profile: {
		tags: {
			chain: string | null;
			type: string | null;
			age: string | null;
			liquidity: string | null;
			risk: string | null;
		};
		default_exit_profile: string;
		warnings: string[];
	};
	/** Reason codes for anything the sources could not answer; never silently dropped. */
	degraded: string[];
}

export interface MetadataAlertRule {
	id: string;
	chain: string;
	token_address: string;
	field: string;
	direction: "up" | "down";
	threshold_pct: string;
	window: string;
	action: "notify" | "exit";
	created_at: string | null;
	last_triggered_at: string | null;
}

export interface MetadataAlertInput {
	field: string;
	direction: "up" | "down";
	threshold_pct: string;
	window: string;
	action?: "notify" | "exit";
}

/**
 * Closed candle history, oldest bar first. An empty `candles` list with a `reason`
 * (NO_POOL, CANDLES_EMPTY) is an honest no-series answer, never a fabricated chart.
 */
export interface CandlesOut {
	chain: string;
	token_address: string;
	timeframe: string;
	pool_address: string | null;
	candles: Candle[];
	source: Source;
	stale: boolean;
	reason: string | null;
}

export type CandleTimeframe = "1m" | "5m" | "15m" | "1h" | "4h" | "1d";

export interface CandleSeries {
	chain: string;
	token_address: string;
	timeframe: CandleTimeframe;
	pool_address: string | null;
	candles: Candle[];
	source: Source;
	stale: boolean;
	reason: string | null;
}

export type CandleFixtureState = "unsupported" | "no_pool" | "empty" | "error" | "stale";

/** One registered chain as the API's market monitor currently sees it. */
export interface MarketChainOverview {
	id: string;
	name: string;
	family: string;
	quote_kind: string;
	status: "ok" | "stale" | "no_data" | "error" | "scanning";
	rows: number;
	last_observed_at: string | null;
	age_seconds: number | null;
	last_attempt_at: string | null;
	last_error: string | null;
}

export interface MarketOverviewTotals {
	chains: number;
	covered: number;
	stale: number;
	no_data: number;
	error: number;
	snapshots: number;
}

export interface MarketOverview {
	as_of: string;
	chains: MarketChainOverview[];
	totals: MarketOverviewTotals;
}

/**
 * The pre-trade cost sheet for one quote, as the journal records it on the intent.
 * Nulls are unknowns ("—" on screen), never zeros. The web formats only.
 */
export interface CostPreview {
	platform_fee_usd: string;
	venue_fee_usd: string;
	network_fee_usd: string | null;
	price_impact_pct: string | null;
	slippage_bps: number | null;
	worst_case_out: string | null;
	fill_fee_usd: string;
	source: Source;
}

export interface Quote {
	chain: string;
	token_in: string;
	token_out: string;
	side: string;
	amount_in: string;
	amount_out: string;
	price: string;
	price_impact_pct: string | null;
	fee_usd: string;
	kind: string;
	route: string | null;
	source: Source;
	cost_preview?: CostPreview | null;
}

export interface PaperOrderInput {
	chain: string;
	token_address: string;
	side: Side;
	/** Decimal string in USD, quantised by the API. */
	amount_usd: string;
	idempotency_key: string;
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

/** Plain, serialisable failure that can cross the server/client boundary. */
export interface Reason {
	code: string;
	message: string;
	retryable: boolean;
}

export class ApiError extends Error {
	readonly code: string;
	readonly status: number;
	readonly retryable: boolean;
	readonly detail: string | null;

	constructor(init: {
		code: string;
		message: string;
		status?: number;
		retryable?: boolean;
		detail?: string | null;
	}) {
		super(init.message);
		this.name = "ApiError";
		this.code = init.code;
		this.status = init.status ?? 0;
		this.retryable = init.retryable ?? false;
		this.detail = init.detail ?? null;
	}

	toReason(): Reason {
		return { code: this.code, message: this.message, retryable: this.retryable };
	}
}

export function asApiError(error: unknown): ApiError {
	if (error instanceof ApiError) return error;
	const message = error instanceof Error ? error.message : String(error);
	return new ApiError({ code: "WEB_ERROR", message, status: 0, retryable: false });
}

export function webMode(): WebMode {
	// In the browser the server does not expose process.env: the mode it rendered with is
	// on <html data-mode> (app/layout.tsx). Reading it keeps a client read in the same mode
	// as the page around it; on the server the environment is the source. Either way the
	// value goes through the one boundary-aware selector: a live build refuses fixture.
	const rendered = typeof document === "undefined" ? undefined : document.documentElement.dataset.mode;
	const value =
		rendered === "fixture" || rendered === "live" ? rendered : process.env.EZCHAIN_WEB_MODE;
	return resolveWebMode(value, fixturesCompiled());
}

export function isLiveMode(): boolean {
	return webMode() === "live";
}

export function isFixtureMode(): boolean {
	return webMode() === "fixture";
}

function apiBase(): string {
	if (typeof window !== "undefined") return "/api";
	const url = (process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000").replace(/\/+$/, "");
	return `${url}/api`;
}

type QueryValue = string | number | boolean | null | undefined;

interface RequestInitLite {
	method?: "GET" | "POST" | "DELETE";
	params?: Record<string, QueryValue>;
	body?: unknown;
}

async function request<T>(path: string, init: RequestInitLite = {}): Promise<T> {
	const query = new URLSearchParams();
	for (const [key, value] of Object.entries(init.params ?? {})) {
		if (value === null || value === undefined || value === "") continue;
		query.set(key, String(value));
	}
	const suffix = query.size > 0 ? `?${query.toString()}` : "";
	const target = `${apiBase()}${path}${suffix}`;
	const headers: Record<string, string> = {
		accept: "application/json",
		...serverAuthorizationHeader(),
	};
	let body: string | undefined;
	if (init.body !== undefined) {
		headers["content-type"] = "application/json";
		body = JSON.stringify(init.body);
	}

	let response: Response;
	try {
		response = await fetch(target, {
			method: init.method ?? "GET",
			headers,
			body,
			cache: "no-store",
		});
	} catch (error) {
		throw new ApiError({
			code: "UPSTREAM_UNREACHABLE",
			message: `API request failed: ${error instanceof Error ? error.message : String(error)}`,
			status: 0,
			retryable: true,
		});
	}

	const text = await response.text();
	let payload: unknown = null;
	if (text) {
		try {
			payload = JSON.parse(text);
		} catch {
			payload = text;
		}
	}

	if (!response.ok) {
		throw errorFromPayload(payload, response.status);
	}
	return payload as T;
}

function errorFromPayload(payload: unknown, status: number): ApiError {
	const body = (payload ?? {}) as Record<string, unknown>;
	const detail = body.detail;
	if (detail && typeof detail === "object" && !Array.isArray(detail)) {
		const env = detail as Record<string, unknown>;
		return new ApiError({
			code: typeof env.code === "string" ? env.code : `HTTP_${status}`,
			message:
				typeof env.message === "string" ? env.message : `API returned ${status}`,
			status,
			retryable: env.retryable === true,
			detail: typeof env.detail === "string" ? env.detail : null,
		});
	}
	if (typeof body.code === "string") {
		return new ApiError({
			code: body.code,
			message: typeof body.message === "string" ? body.message : `API returned ${status}`,
			status,
			retryable: body.retryable === true,
		});
	}
	const message =
		typeof detail === "string"
			? detail
			: typeof body.message === "string"
				? body.message
				: `API returned ${status}`;
	return new ApiError({
		code: status === 429 ? "RATE_LIMITED" : `HTTP_${status}`,
		message,
		status,
		retryable: status === 429 || status >= 500,
	});
}

export interface MarketQuery {
	chain?: string;
	q?: string;
	sort?: MarketSort;
	limit?: number;
	offset?: number;
	cursor?: string;
	minLiquidityUsd?: string | number;
	minVolume24hUsd?: string | number;
	minChangeH24?: string | number;
	maxChangeH24?: string | number;
	minPairAgeMinutes?: string | number;
	maxPairAgeMinutes?: string | number;
	dex?: string;
}

export async function getMarkets(query: MarketQuery = {}): Promise<MarketList> {
	if (webMode() === "fixture") {
		const fixtures = await import("./live-fixtures");
		return fixtures.fixtureMarketList(query);
	}
	return request<MarketList>("/v1/markets", {
		params: {
			chain: query.chain ?? "all",
			q: query.q,
			sort: query.sort ?? "trending",
			limit: query.limit ?? 50,
			offset: query.offset ?? 0,
			cursor: query.cursor,
			min_liquidity_usd: query.minLiquidityUsd,
			min_volume_24h_usd: query.minVolume24hUsd,
			min_change_h24: query.minChangeH24,
			max_change_h24: query.maxChangeH24,
			min_pair_age_minutes: query.minPairAgeMinutes,
			max_pair_age_minutes: query.maxPairAgeMinutes,
			dex: query.dex,
		},
	});
}

/**
 * The dashboard launches panel is a births window, not an "oldest pair" list: it shows
 * only pairs born inside this many minutes. A pair whose birth the source omits cannot be
 * proven to fall inside the window, so the API excludes it instead of assuming one.
 */
export const LAUNCH_WINDOW_MINUTES = 24 * 60;

export interface NewPairsQuery {
	chain?: string;
	limit?: number;
	minAgeSeconds?: number;
	maxAgeSeconds?: number;
	maxPairAgeSeconds?: number;
	minLiquidityUsd?: string;
	minVolumeUsd?: string;
	minChangePct?: string;
	maxChangePct?: string;
	source?: string;
	/** verified | flagged | unknown: the safety evidence filter, applied by the API. */
	safetyStatus?: "verified" | "flagged" | "unknown";
}

/**
 * The new-pairs discovery feed with the API's own filters. Every returned number names
 * its source and age; a filter never matches an unknown value as if it were zero.
 */
export async function getNewPairs(query: NewPairsQuery = {}): Promise<NewPairsList> {
	if (webMode() === "fixture") {
		const fixtures = await import("./live-fixtures");
		return fixtures.fixtureNewPairs(query);
	}
	return request<NewPairsList>("/v1/discovery/new-pairs", {
		params: {
			chain: query.chain ?? "all",
			limit: query.limit ?? 20,
			min_age_seconds: query.minAgeSeconds,
			max_age_seconds: query.maxAgeSeconds ?? query.maxPairAgeSeconds,
			min_liquidity_usd: query.minLiquidityUsd,
			min_volume_usd: query.minVolumeUsd,
			min_change_pct: query.minChangePct,
			max_change_pct: query.maxChangePct,
			source: query.source,
			safety_status: query.safetyStatus,
		},
	});
}

export async function listFilterPresets(): Promise<DiscoveryFilterPreset[]> {
	if (webMode() === "fixture") {
		const fixtures = await import("./live-fixtures");
		return fixtures.fixtureFilterPresets();
	}
	return request<DiscoveryFilterPreset[]>("/v1/discovery/filter-presets");
}

export async function createFilterPreset(
	input: DiscoveryFilterPresetInput,
): Promise<DiscoveryFilterPreset> {
	return request<DiscoveryFilterPreset>("/v1/discovery/filter-presets", {
		method: "POST",
		body: input,
	});
}

export async function deleteFilterPreset(id: string): Promise<{ deleted: boolean }> {
	return request<{ deleted: boolean }>(
		`/v1/discovery/filter-presets/${encodeURIComponent(id)}`,
		{ method: "DELETE" },
	);
}

export async function getChains(): Promise<Chain[]> {
	if (webMode() === "fixture") {
		const fixtures = await import("./live-fixtures");
		return fixtures.fixtureChains();
	}
	return request<Chain[]>("/v1/chains");
}

export async function getMarketsOverview(): Promise<MarketOverview> {
	if (webMode() === "fixture") {
		const fixtures = await import("./live-fixtures");
		return fixtures.fixtureMarketOverview();
	}
	return request<MarketOverview>("/v1/markets/overview");
}

export async function getToken(chain: string, address: string): Promise<TokenSnapshot> {
	if (webMode() === "fixture") {
		const fixtures = await import("./live-fixtures");
		return fixtures.fixtureToken(chain, address);
	}
	return request<TokenSnapshot>(
		`/v1/tokens/${encodeURIComponent(chain)}/${encodeURIComponent(address)}`,
	);
}

/**
 * One token's metadata read: market, liquidity, holders, per-window activity and the
 * seven safety checks, each value with its source and observation time. A failed read
 * throws `ApiError`; the caller prints the reason instead of a guessed value.
 */
export async function getTokenMetadata(
	chain: string,
	address: string,
): Promise<TokenMetadata> {
	if (webMode() === "fixture") {
		const fixtures = await import("./live-fixtures");
		return fixtures.fixtureTokenMetadata(chain, address);
	}
	return request<TokenMetadata>(
		`/tokens/${encodeURIComponent(chain)}/${encodeURIComponent(address)}/metadata`,
	);
}

/** The caller's own alert rules on one token. A read, so fixture mode serves a sample. */
export async function getMetadataAlerts(
	chain: string,
	address: string,
): Promise<MetadataAlertRule[]> {
	if (webMode() === "fixture") {
		const fixtures = await import("./live-fixtures");
		return fixtures.fixtureMetadataAlerts(chain, address);
	}
	return request<MetadataAlertRule[]>(
		`/tokens/${encodeURIComponent(chain)}/${encodeURIComponent(address)}/alerts`,
	);
}

/**
 * Create one alert rule. Not mode-switched: a fixture build must never pretend an alert
 * was stored. Errors surface with the API reason code.
 */
export async function createMetadataAlert(
	chain: string,
	address: string,
	input: MetadataAlertInput,
): Promise<MetadataAlertRule> {
	return request<MetadataAlertRule>(
		`/tokens/${encodeURIComponent(chain)}/${encodeURIComponent(address)}/alerts`,
		{ method: "POST", body: input },
	);
}

/** Remove one of the caller's own rules. Not mode-switched, for the same reason. */
export async function deleteMetadataAlert(
	chain: string,
	address: string,
	ruleId: string,
): Promise<{ removed: boolean }> {
	return request<{ removed: boolean }>(
		`/tokens/${encodeURIComponent(chain)}/${encodeURIComponent(address)}/alerts/${encodeURIComponent(ruleId)}`,
		{ method: "DELETE" },
	);
}

export async function getTokenCandles(
	chain: string,
	address: string,
	timeframe = "5m",
	limit = 120,
): Promise<CandlesOut> {
	if (webMode() === "fixture") {
		const fixtures = await import("./live-fixtures");
		return fixtures.fixtureTokenCandles(chain, address, timeframe, limit);
	}
	return request<CandlesOut>(
		`/v1/tokens/${encodeURIComponent(chain)}/${encodeURIComponent(address)}/candles`,
		{ params: { timeframe, limit } },
	);
}

export interface CandleQuery {
	timeframe?: CandleTimeframe;
	limit?: number;
	fixtureState?: CandleFixtureState;
}

export async function getCandles(
	chain: string,
	address: string,
	query: CandleQuery = {},
): Promise<CandleSeries> {
	const timeframe = query.timeframe ?? "1h";
	const limit = Math.min(1000, Math.max(1, Math.floor(query.limit ?? 200)));
	if (webMode() === "fixture") {
		const fixtures = await import("./candle-fixtures");
		return fixtures.fixtureCandles(chain, address, timeframe, limit, query.fixtureState);
	}
	return request<CandleSeries>(
		`/v1/tokens/${encodeURIComponent(chain)}/${encodeURIComponent(address)}/candles`,
		{ params: { timeframe, limit } },
	);
}

export interface QuoteQuery {
	chain: string;
	token: string;
	side: Side;
	amountUsd: string;
}

export async function getQuote(query: QuoteQuery): Promise<Quote> {
	if (webMode() === "fixture") {
		const fixtures = await import("./live-fixtures");
		return fixtures.fixtureQuote(query);
	}
	return request<Quote>("/v1/quotes", {
		params: {
			chain: query.chain,
			token: query.token,
			side: query.side,
			amount_usd: query.amountUsd,
		},
	});
}

/**
 * Submit a paper order. This is intentionally not mode-switched: a write must reach the
 * API, otherwise a fixture build would invent a fill. Errors surface with the API reason.
 */
export async function postPaperOrder(input: PaperOrderInput): Promise<PaperOrder> {
	return request<PaperOrder>("/v1/paper/orders", { method: "POST", body: input });
}
