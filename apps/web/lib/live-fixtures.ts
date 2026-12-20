// SPDX-License-Identifier: AGPL-3.0-or-later
// API-shaped fixtures for `EZCHAIN_WEB_MODE=fixture`.
//
// These mirror the `/api/v1` response models so the pages exercise the same code path in
// both modes. They are sample data and every source is named `fixture`: the UI labels
// them FIXTURE, never LIVE. Money is a decimal string like the API; the quote fixture is
// generated on the server side of the fixture boundary, not in the page.

import {
	ApiError,
	type Candle,
	type CandlesOut,
	type Chain,
	type DiscoveryFilterPreset,
	type DiscoveryNewPair,
	type EvidenceField,
	type LaunchList,
	type LaunchQuery,
	type MarketFilters,
	type MarketList,
	type MarketOverview,
	type MarketQuery,
	type MarketRow,
	type MarketSort,
	type MarketSortSemantics,
	type MetadataCheck,
	type MetadataMetric,
	type MetadataWindow,
	type NewPairsList,
	type NewPairsQuery,
	type PairInfo,
	type Quote,
	type QuoteQuery,
	type Source,
	type TokenMetadata,
	type TokenSafetyReport,
	type TokenSnapshot,
} from "./api";
import { previewCost } from "./cost-model";

const CHAIN_REGISTRY: Chain[] = [
	{
		id: "solana",
		name: "Solana",
		family: "svm",
		native_asset: "SOL",
		tier: "T1",
		capabilities: {
			browse: true,
			paper_execute: true,
			live_execute: false,
			quote_kind: "jupiter",
			quote_providers: ["jupiter"],
			executable_quotes: true,
			candles: true,
		},
		venues: ["jupiter"],
		notes: "Jupiter Lite paper quotes.",
	},
	{
		id: "ethereum",
		name: "Ethereum",
		family: "evm",
		native_asset: "ETH",
		tier: "T2",
		capabilities: {
			browse: true,
			paper_execute: true,
			live_execute: false,
			quote_kind: "paper_mark",
			quote_providers: ["paper_mark"],
			executable_quotes: false,
			candles: true,
		},
		venues: [],
		notes: "Paper marks only.",
	},
	{
		id: "base",
		name: "Base",
		family: "evm",
		native_asset: "ETH",
		tier: "T2",
		capabilities: {
			browse: true,
			paper_execute: true,
			live_execute: false,
			quote_kind: "paper_mark",
			quote_providers: ["paper_mark"],
			executable_quotes: false,
			candles: true,
		},
		venues: [],
		notes: "Paper marks only.",
	},
	{
		id: "bsc",
		name: "BNB Chain",
		family: "evm",
		native_asset: "BNB",
		tier: "T2",
		capabilities: {
			browse: true,
			paper_execute: true,
			live_execute: false,
			quote_kind: "paper_mark",
			quote_providers: ["paper_mark"],
			executable_quotes: false,
			candles: true,
		},
		venues: [],
		notes: "Paper marks only.",
	},
	{
		id: "arbitrum",
		name: "Arbitrum One",
		family: "evm",
		native_asset: "ETH",
		tier: "T2",
		capabilities: {
			browse: true,
			paper_execute: true,
			live_execute: false,
			quote_kind: "paper_mark",
			quote_providers: ["paper_mark"],
			executable_quotes: false,
			candles: true,
		},
		venues: [],
		notes: "Paper marks only.",
	},
	{
		id: "polygon",
		name: "Polygon PoS",
		family: "evm",
		native_asset: "POL",
		tier: "T2",
		capabilities: {
			browse: true,
			paper_execute: true,
			live_execute: false,
			quote_kind: "paper_mark",
			quote_providers: ["paper_mark"],
			executable_quotes: false,
			candles: true,
		},
		venues: [],
		notes: "Paper marks only.",
	},
	{
		id: "optimism",
		name: "Optimism",
		family: "evm",
		native_asset: "ETH",
		tier: "T2",
		capabilities: {
			browse: true,
			paper_execute: true,
			live_execute: false,
			quote_kind: "paper_mark",
			quote_providers: ["paper_mark"],
			executable_quotes: false,
			candles: true,
		},
		venues: [],
		notes: "Paper marks only.",
	},
	{
		id: "avalanche",
		name: "Avalanche C",
		family: "evm",
		native_asset: "AVAX",
		tier: "T2",
		capabilities: {
			browse: true,
			paper_execute: true,
			live_execute: false,
			quote_kind: "paper_mark",
			quote_providers: ["paper_mark"],
			executable_quotes: false,
			candles: true,
		},
		venues: [],
		notes: "Paper marks only.",
	},
];

const CHAIN_IDS = new Set(CHAIN_REGISTRY.map((chain) => chain.id));

interface Seed {
	chain: string;
	base_token: string;
	quote_token: string;
	pair_address: string;
	dex: string;
	symbol: string;
	name: string;
	price: string;
	liquidity: string | null;
	volume: string | null;
	m5: string | null;
	h1: string | null;
	h6: string | null;
	h24: string | null;
	created_minutes_ago: number | null;
	url: string | null;
}

const MINUTE = 60_000;

const SEEDS: Seed[] = [
	{
		chain: "solana",
		base_token: "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
		quote_token: "So11111111111111111111111111111111111111112",
		pair_address: "8sLbNZoA1cfnvMJLPfp98ZLAnFSYCFApfJKMbiXNLwxj",
		dex: "raydium",
		symbol: "BONK",
		name: "Bonk",
		price: "0.00003142",
		liquidity: "4200000",
		volume: "412800000",
		m5: "0.8",
		h1: "6.2",
		h6: "1.4",
		h24: "-3.4",
		created_minutes_ago: 4 * 365 * 24 * 60,
		url: "https://dexscreener.com/solana/8sLbNZoA1cfnvMJLPfp98ZLAnFSYCFApfJKMbiXNLwxj",
	},
	{
		chain: "solana",
		base_token: "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm",
		quote_token: "So11111111111111111111111111111111111111112",
		pair_address: "2mTp7r1WkA4YhQ3YQ1q8mBoN5wJ8hU4zqY9cR7sV6nLd",
		dex: "raydium",
		symbol: "WIF",
		name: "dogwifhat",
		price: "1.842",
		liquidity: "21600000",
		volume: "188400000",
		m5: "-0.2",
		h1: "1.4",
		h6: "4.8",
		h24: "9.8",
		created_minutes_ago: 380 * 24 * 60,
		url: null,
	},
	{
		chain: "solana",
		base_token: "JUPyiwrYJFskUPiHa7hkeR8VUtAeFoSYbKedZNsDvCN",
		quote_token: "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
		pair_address: "9kLm3vQa7pR4cT8nW2xY6dF1hJ5sB9uE3gK7mN4qP8z",
		dex: "orca",
		symbol: "JUP",
		name: "Jupiter",
		price: "0.8420",
		liquidity: "18200000",
		volume: "96200000",
		m5: "0.1",
		h1: "-0.8",
		h6: "1.2",
		h24: "2.1",
		created_minutes_ago: 300 * 24 * 60,
		url: null,
	},
	{
		chain: "solana",
		base_token: "MochiLpY8mNw1c7uZ4xQhR2sT6vK9pD3fG5jH8kL2nP",
		quote_token: "So11111111111111111111111111111111111111112",
		pair_address: "4xQd8vT2nWm5YhJ7kL1pR3sB6cF9uE2gK4mN8qP5zW",
		dex: "meteora",
		symbol: "MOCHI",
		name: "Mochi",
		price: "0.004218",
		liquidity: "612000",
		volume: "2800000",
		m5: "1.1",
		h1: "3.1",
		h6: "6.4",
		h24: "12.4",
		created_minutes_ago: 4,
		url: null,
	},
	{
		chain: "solana",
		base_token: "Scam1111111111111111111111111111111111111111",
		quote_token: "So11111111111111111111111111111111111111112",
		pair_address: "ScamPair1111111111111111111111111111111111",
		dex: "raydium",
		symbol: "SCAM",
		name: "Scamcoin",
		price: "0.00000041",
		liquidity: "212",
		volume: "84200",
		m5: "-12.0",
		h1: "-78.4",
		h6: "-90.1",
		h24: "-96.2",
		created_minutes_ago: 27,
		url: null,
	},
	{
		chain: "base",
		base_token: "0x940181a94A35A4569E4529A3CDfB74e38FD98631",
		quote_token: "0x4200000000000000000000000000000000000006",
		pair_address: "0x8f7a9b2c4d6e8f0a1b3c5d7e9f1a2b4c6d8e0f1a",
		dex: "aerodrome",
		symbol: "AERO",
		name: "Aerodrome",
		price: "1.284",
		liquidity: "38400000",
		volume: "74200000",
		m5: "-0.4",
		h1: "-2.4",
		h6: "-3.2",
		h24: "-6.1",
		created_minutes_ago: 210 * 24 * 60,
		url: null,
	},
	{
		chain: "base",
		base_token: "0xac1bd2486aaf3b5c0fc3fd868558b082a531b2b4",
		quote_token: "0x4200000000000000000000000000000000000006",
		pair_address: "0x1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d",
		dex: "uniswap",
		symbol: "TOSHI",
		name: "Toshi",
		price: "0.0001842",
		liquidity: "3400000",
		volume: "12600000",
		m5: "0.2",
		h1: "0.6",
		h6: "2.0",
		h24: "4.2",
		created_minutes_ago: 420 * 24 * 60,
		url: null,
	},
	{
		chain: "base",
		base_token: "0x4ed4e862860bed51a9570b96d89af5e1b0efefed",
		quote_token: "0x4200000000000000000000000000000000000006",
		pair_address: "0x9f8e7d6c5b4a39281706f5e4d3c2b1a098765432",
		dex: "aerodrome",
		symbol: "DEGEN",
		name: "Degen",
		price: "0.007412",
		liquidity: "9800000",
		volume: "48200000",
		m5: "0.5",
		h1: "-1.2",
		h6: "5.1",
		h24: "18.6",
		created_minutes_ago: 300 * 24 * 60,
		url: null,
	},
	{
		chain: "base",
		base_token: "0x532f27101965dd16442e59d40670faf5ebb142e4",
		quote_token: "0x4200000000000000000000000000000000000006",
		pair_address: "0x2c4e6a8b0d2f4a6c8e0b2d4f6a8c0e2b4d6f8a0c",
		dex: "uniswap",
		symbol: "BRETT",
		name: "Brett",
		price: "0.0842",
		liquidity: "14200000",
		volume: "62400000",
		m5: "0.3",
		h1: "2.8",
		h6: "3.6",
		h24: "7.4",
		created_minutes_ago: 200 * 24 * 60,
		url: null,
	},
	{
		chain: "ethereum",
		base_token: "0x1f9840a85d5af5bf1d1762f925bdaddc4201f984",
		quote_token: "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",
		pair_address: "0xa1b2c3d4e5f60718293a4b5c6d7e8f901a2b3c4d",
		dex: "uniswap",
		symbol: "UNI",
		name: "Uniswap",
		price: "7.284",
		liquidity: "42800000",
		volume: "188200000",
		m5: "-0.1",
		h1: "-0.4",
		h6: "0.3",
		h24: "1.2",
		created_minutes_ago: 5 * 365 * 24 * 60,
		url: null,
	},
	{
		chain: "ethereum",
		base_token: "0x6982508145454ce325ddbe47a25d4ec3d2311933",
		quote_token: "0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2",
		pair_address: "0xf1e2d3c4b5a69788796a5b4c3d2e1f0091827364",
		dex: "uniswap",
		symbol: "PEPE",
		name: "Pepe",
		price: "0.00000942",
		liquidity: "28400000",
		volume: "214600000",
		m5: "1.2",
		h1: "4.2",
		h6: "-0.4",
		h24: "-2.8",
		created_minutes_ago: 2 * 365 * 24 * 60,
		url: null,
	},
	{
		chain: "bsc",
		base_token: "0x0e09fabb73bd3ade0a17ecc321fd13a19e81ce82",
		quote_token: "0xbb4CdB9CBd36B01bD1cBaEBF2De08d9173bc095c",
		pair_address: "0x5a6b7c8d9e0f1a2b3c4d5e6f708192a3b4c5d6e7",
		dex: "pancakeswap",
		symbol: "CAKE",
		name: "PancakeSwap",
		price: "2.412",
		liquidity: "18600000",
		volume: "42800000",
		m5: "0.2",
		h1: "1.1",
		h6: "2.4",
		h24: "5.6",
		created_minutes_ago: 3 * 24 * 60,
		url: null,
	},
	// Two rows with every sort key unknown. They make null handling observable: neither
	// may be treated as zero, and the pair-address tie-breaker must order them.
	{
		chain: "optimism",
		base_token: "0x9560e827af36c94d2ac33a39bce1fe78631088db",
		quote_token: "0x4200000000000000000000000000000000000006",
		pair_address: "0xb2c3d4e5f60718293a4b5c6d7e8f901a2b3c4d5e",
		dex: "velodrome",
		symbol: "VELO",
		name: "Velodrome",
		price: "0.0842",
		liquidity: null,
		volume: null,
		m5: null,
		h1: null,
		h6: null,
		h24: null,
		created_minutes_ago: null,
		url: null,
	},
	{
		chain: "optimism",
		base_token: "0x4200000000000000000000000000000000000042",
		quote_token: "0x4200000000000000000000000000000000000006",
		pair_address: "0xa1b2c3d4e5f60718293a4b5c6d7e8f901a2b3c4d",
		dex: "uniswap",
		symbol: "OP",
		name: "Optimism",
		price: "1.842",
		liquidity: null,
		volume: null,
		m5: null,
		h1: null,
		h6: null,
		h24: null,
		created_minutes_ago: null,
		url: null,
	},
];

/** Extra pools shown on a token page; the market row only carries the best pair. */
const EXTRA_PAIRS: Record<string, PairInfo[]> = {
	"solana:DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263": [
		{
			pair_address: "9WzDXw2fLpQhR6sT1vK8mN3xY5cB4jD7fG2hJ9kL6nP",
			dex: "orca",
			quote_token: "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
			price_usd: "0.00003139",
			liquidity_usd: "1180000",
			volume_24h_usd: "102200000",
			url: null,
		},
		{
			pair_address: "5Q544f9mTzR2sW7xK1vN8cB4jD6hF3gL9pQ2wE5rT8y",
			dex: "meteora",
			quote_token: "So11111111111111111111111111111111111111112",
			price_usd: "0.00003145",
			liquidity_usd: "610000",
			volume_24h_usd: "42200000",
			url: null,
		},
	],
};

function fixtureSource(now: number, ageSeconds: number): Source {
	return {
		name: "fixture",
		url: null,
		observed_at: new Date(now - ageSeconds * 1000).toISOString(),
	};
}

function fail(code: string, message: string, status = 502, retryable = false): never {
	throw new ApiError({ code, message, status, retryable });
}

function checkChain(chain: string) {
	if (chain !== "all" && !CHAIN_IDS.has(chain)) {
		fail("CHAIN_NOT_FOUND", `unknown chain ${chain}`, 404);
	}
}

function rowFromSeed(seed: Seed, source: Source): MarketRow {
	return {
		chain: seed.chain,
		pair_address: seed.pair_address,
		dex: seed.dex,
		base_token: seed.base_token,
		quote_token: seed.quote_token,
		symbol: seed.symbol,
		name: seed.name,
		price_usd: seed.price,
		liquidity_usd: seed.liquidity,
		volume_24h_usd: seed.volume,
		price_change_m5: seed.m5,
		price_change_h1: seed.h1,
		price_change_h6: seed.h6,
		price_change_h24: seed.h24,
		pair_created_at:
			seed.created_minutes_ago === null
				? null
				: new Date(Date.now() - seed.created_minutes_ago * MINUTE).toISOString(),
		url: seed.url,
		source,
	};
}

// Curve-progress fixture values for the births feed. Only tokens whose launchpad curve
// is modelled in the fixture sample carry a value; the rest stay null and the surface
// prints an em dash rather than inventing a graduation percentage.
const CURVE_PROGRESS_PCT: Record<string, number> = {
	MOCHI: 57,
	SCAM: 12,
	CAKE: 31,
	BRETT: 42,
	AERO: 18,
};

export function fixtureLaunches(query: LaunchQuery = {}): LaunchList {
	const chain = query.chain ?? "all";
	checkChain(chain);
	const limit = Math.min(100, Math.max(1, query.limit ?? 5));
	const maxAge = query.maxPairAgeMinutes ?? null;
	const now = Date.now();
	const source = fixtureSource(now, 4);
	// The window filter mirrors `/v1/markets`: a pair whose birth is unknown cannot be
	// proven to be inside it, so it is excluded rather than treated as newborn.
	const rows = SEEDS.filter((seed) => chain === "all" || seed.chain === chain)
		.filter((seed) => {
			if (maxAge === null) return true;
			return seed.created_minutes_ago !== null && seed.created_minutes_ago <= maxAge;
		})
		.map((seed) => ({
			seed,
			created: seed.created_minutes_ago,
		}))
		.sort((a, b) => {
			if (a.created === null) return 1;
			if (b.created === null) return -1;
			return a.created - b.created;
		})
		.slice(0, limit)
		.map(({ seed }) => ({
			chain: seed.chain,
			base_token: seed.base_token,
			symbol: seed.symbol,
			name: seed.name,
			pair_created_at:
				seed.created_minutes_ago === null
					? null
					: new Date(Date.now() - seed.created_minutes_ago * MINUTE).toISOString(),
			curve_progress_pct: CURVE_PROGRESS_PCT[seed.symbol] ?? null,
			source,
		}));
	return { rows, source, stale: false };
}

export function fixtureChains(): Chain[] {
	return CHAIN_REGISTRY.map((chain) => ({ ...chain, capabilities: { ...chain.capabilities } }));
}

/** A deterministic number for one fixture key, so a row is stable across runs. */
function fixtureHash(key: string, min: number, max: number): number {
	let hash = 0;
	for (const char of key) hash = (Math.imul(hash, 31) + char.charCodeAt(0)) >>> 0;
	return min + (hash % (max - min + 1));
}

/**
 * The discovery feed for fixture mode: one row per seed, every number sourced to the
 * fixture, safety and bonding assigned deterministically so the page can exercise every
 * state without pretending a real check ran. Filters use the API's rule that an unknown
 * value does not satisfy a minimum.
 */
export function fixtureNewPairs(query: NewPairsQuery = {}): NewPairsList {
	const chain = query.chain ?? "all";
	checkChain(chain);
	const now = Date.now();
	const source = fixtureSource(now, 4);
	const metric = (value: string | null) => ({
		value,
		known: value !== null,
		unit: "usd",
		source,
		age_seconds: 4,
	});
	const rows: DiscoveryNewPair[] = SEEDS.filter((seed) => chain === "all" || seed.chain === chain)
		.map((seed) => {
			const safetyRoll = fixtureHash(`${seed.symbol}:safety`, 0, 2);
			const safetyStatus = seed.symbol === "SCAM" ? "flagged" : safetyRoll === 0 ? "verified" : safetyRoll === 1 ? "unknown" : "flagged";
			const bondingRoll = fixtureHash(`${seed.symbol}:bonding`, 0, 5);
			const pairAge = seed.created_minutes_ago === null ? null : seed.created_minutes_ago * 60;
			return {
				chain: seed.chain,
				token_address: seed.base_token,
				pair_address: seed.pair_address,
				dex: seed.dex,
				symbol: seed.symbol,
				name: seed.name,
				url: seed.url,
				pair_created_at:
					pairAge === null ? null : new Date(now - pairAge * 1000).toISOString(),
				pair_age_seconds: pairAge,
				price_usd: metric(seed.price),
				liquidity_usd: metric(seed.liquidity),
				volume_24h_usd: metric(seed.volume),
				price_change_h24_pct: metric(seed.h24),
				source,
				observed_at: source.observed_at,
				age_seconds: 4,
				stale: false,
				safety: {
					status: safetyStatus,
					reason: safetyStatus === "verified" ? "SAFETY_VERIFIED" : safetyStatus === "flagged" ? "SAFETY_FLAGGED" : "SAFETY_UNKNOWN",
					checked_at: source.observed_at,
					source,
					// The seven named checks the safety report carries, rolled per
					// check so verified, flagged and unknown all render. SCAM
					// never verifies.
					checks: [
						"mint_authority",
						"freeze_authority",
						"lp_custody",
						"top10_concentration",
						"transfer_tax",
						"sell_simulation",
						"honeypot",
					].map((name) => {
						const scam = seed.symbol === "SCAM";
						const roll = fixtureHash(`${seed.symbol}:${name}`, 0, 9);
						const status = scam
							? roll < 5
								? ("flagged" as const)
								: ("unknown" as const)
							: roll < 6
								? ("verified" as const)
								: roll < 8
									? ("unknown" as const)
									: ("flagged" as const);
						return {
							name,
							status,
							reason:
								status === "verified"
									? `${name}_verified`
									: status === "flagged"
										? `${name}_flagged`
										: "not_checked",
							observed: status === "unknown" ? null : "yes",
						};
					}),
				},
				tradeable: safetyStatus === "verified",
				not_tradeable_reason: safetyStatus === "verified" ? null : "SAFETY_UNKNOWN",
				bonding:
					bondingRoll === 0
						? {
								progress_pct: "42.5",
								progress_known: true,
								migration_state: "bonding" as const,
								source,
								observed_at: source.observed_at,
							}
						: bondingRoll === 1
							? {
									progress_pct: "100",
									progress_known: true,
									migration_state: "migrated" as const,
									source,
									observed_at: source.observed_at,
								}
							: {
									progress_pct: null,
									progress_known: false,
									migration_state: "unknown" as const,
									source: null,
									observed_at: null,
								},
				trade_warning: safetyStatus === "flagged" ? "SAFETY_FLAGGED" : null,
			};
		});
	// Newest first, unknown age last, like fixtureLaunches: the panel claims
	// "newest first", so the fixture feed must not list a four-year-old pair first.
	rows.sort((a, b) => {
		if (a.pair_age_seconds === null) return 1;
		if (b.pair_age_seconds === null) return -1;
		return a.pair_age_seconds - b.pair_age_seconds;
	});
	const appliedFilters = {
		min_age_seconds: query.minAgeSeconds ?? null,
		max_age_seconds: query.maxAgeSeconds ?? null,
		min_liquidity_usd: query.minLiquidityUsd ?? null,
		min_volume_usd: query.minVolumeUsd ?? null,
		min_change_pct: query.minChangePct ?? null,
		max_change_pct: query.maxChangePct ?? null,
		source: query.source ?? null,
		safety_status: query.safetyStatus ?? null,
	};
	// The API's rule: a minimum filter never matches an unknown value as if it were zero.
	const atLeast = (value: string | null, floor: string | null) =>
		floor === null || floor === "" || (value !== null && Number(value) >= Number(floor));
	const atMost = (value: string | null, ceiling: string | null) =>
		ceiling === null || ceiling === "" || (value !== null && Number(value) <= Number(ceiling));
	const filtered = rows.filter(
		(row) =>
			atLeast(row.pair_age_seconds === null ? null : String(row.pair_age_seconds), appliedFilters.min_age_seconds === null ? null : String(appliedFilters.min_age_seconds)) &&
			atMost(row.pair_age_seconds === null ? null : String(row.pair_age_seconds), appliedFilters.max_age_seconds === null ? null : String(appliedFilters.max_age_seconds)) &&
			atLeast(row.liquidity_usd.value, appliedFilters.min_liquidity_usd) &&
			atLeast(row.volume_24h_usd.value, appliedFilters.min_volume_usd) &&
			atLeast(row.price_change_h24_pct.value, appliedFilters.min_change_pct) &&
			atMost(row.price_change_h24_pct.value, appliedFilters.max_change_pct) &&
			(appliedFilters.source === null || row.source.name === appliedFilters.source) &&
			(appliedFilters.safety_status === null || row.safety.status === appliedFilters.safety_status),
	);
	const page = filtered.slice(0, query.limit ?? 20);
	return {
		chain,
		as_of: new Date(now).toISOString(),
		rows: page,
		total: filtered.length,
		limit: query.limit ?? 20,
		truncated: filtered.length > page.length,
		reason: page.length === 0 ? "NO_QUALIFIED_MOVERS" : null,
		tradeable_on_page: page.filter((row) => row.tradeable).length,
		coverage: {
			candidates: rows.length,
			deduped: rows.length,
			dropped: {},
			truncated: false,
			chains: null,
		},
		applied: {
			chain,
			min_pair_age_seconds: 60,
			max_pair_age_seconds: 7 * 24 * 60 * 60,
			min_liquidity_usd: "1000",
			max_mark_age_seconds: 300,
			safety_probe_usd: "10",
			candidate_rows: 200,
			candidate_sort: "new",
			limit: query.limit ?? 20,
			filters: appliedFilters,
		},
		source,
		stale: false,
		safety_policy: "fail_closed",
	};
}

/** Saved presets in fixture mode; saving and deleting still reach the API. */
export function fixtureFilterPresets(): DiscoveryFilterPreset[] {
	const now = Date.now();
	const created = new Date(now - 10 * MINUTE).toISOString();
	return [
		{
			id: "fixture-preset-fresh",
			name: "Fresh and deep",
			chain: "all",
			min_age_seconds: 300,
			max_age_seconds: 3600,
			min_liquidity_usd: "50000",
			min_volume_usd: "10000",
			min_change_pct: null,
			max_change_pct: null,
			source: null,
			safety_status: null,
			created_at: created,
			updated_at: created,
		},
		{
			id: "fixture-preset-safe",
			name: "Safety first",
			chain: "solana",
			min_age_seconds: null,
			max_age_seconds: null,
			min_liquidity_usd: "100000",
			min_volume_usd: null,
			min_change_pct: "5",
			max_change_pct: null,
			source: null,
			safety_status: "verified",
			created_at: created,
			updated_at: created,
		},
	];
}

/**
 * Fixture coverage built from the fixture registry and its sample rows. It exercises the
 * overview renderer without pretending a market scan ran; every source is `fixture` and
 * the page labels the result FIXTURE.
 */
export function fixtureMarketOverview(): MarketOverview {
	const now = Date.now();
	const source = fixtureSource(now, 4);
	const chains = CHAIN_REGISTRY.map((chain) => {
		const rows = SEEDS.filter((seed) => seed.chain === chain.id);
		return {
			id: chain.id,
			name: chain.name,
			family: chain.family,
			quote_kind: chain.capabilities.quote_kind,
			status: rows.length > 0 ? ("ok" as const) : ("no_data" as const),
			rows: rows.length,
			last_observed_at: rows.length > 0 ? source.observed_at : null,
			age_seconds: rows.length > 0 ? 4 : null,
			last_attempt_at: rows.length > 0 ? source.observed_at : null,
			last_error: null,
		};
	});
	return {
		as_of: source.observed_at,
		chains,
		totals: {
			chains: chains.length,
			covered: chains.filter((chain) => chain.status === "ok").length,
			stale: 0,
			no_data: chains.filter((chain) => chain.status === "no_data").length,
			error: 0,
			snapshots: chains.reduce((sum, chain) => sum + chain.rows, 0),
		},
	};
}

export function fixtureMarketList(query: MarketQuery = {}): MarketList {
	const chain = query.chain ?? "all";
	checkChain(chain);
	const sort = query.sort ?? "trending";
	const requestedLimit = Number(query.limit ?? 50);
	const limit = Number.isFinite(requestedLimit)
		? Math.min(100, Math.max(1, Math.trunc(requestedLimit)))
		: 50;
	const requestedOffset = Number(query.offset ?? 0);
	const offset = Number.isFinite(requestedOffset) ? Math.max(0, Math.trunc(requestedOffset)) : 0;
	const search = (query.q ?? "").trim().toLowerCase();
	const minLiquidity = nonNegativeParam(query.minLiquidityUsd);
	const minVolume = nonNegativeParam(query.minVolume24hUsd);
	const minChange = finiteParam(query.minChangeH24);
	const maxChange = finiteParam(query.maxChangeH24);
	const minAge = nonNegativeParam(query.minPairAgeMinutes);
	const maxAge = nonNegativeParam(query.maxPairAgeMinutes);
	const dex = (query.dex ?? "").trim().toLowerCase();

	const now = Date.now();
	const source = fixtureSource(now, 4);
	const chainSeeds = SEEDS.filter((seed) => chain === "all" || seed.chain === chain);
	const discovered = chainSeeds
		.filter((seed) => {
			if (!search) return true;
			return (
				seed.symbol.toLowerCase().includes(search) ||
				seed.name.toLowerCase().includes(search) ||
				seed.base_token.toLowerCase().includes(search)
			);
		})
		.map((seed) => rowFromSeed(seed, source));

	const unknownExcluded: Record<string, number> = {};
	const rows = discovered.filter((row) => {
		const unknown = new Set<string>();
		if (minLiquidity !== null && row.liquidity_usd === null) unknown.add("liquidity_usd");
		if (minVolume !== null && row.volume_24h_usd === null) unknown.add("volume_24h_usd");
		if ((minChange !== null || maxChange !== null) && row.price_change_h24 === null) {
			unknown.add("price_change_h24");
		}
		if ((minAge !== null || maxAge !== null) && row.pair_created_at === null) {
			unknown.add("pair_created_at");
		}
		if (unknown.size > 0) {
			for (const field of unknown) {
				unknownExcluded[field] = (unknownExcluded[field] ?? 0) + 1;
			}
			return false;
		}
		const liquidity = numberValue(row.liquidity_usd);
		if (minLiquidity !== null && liquidity !== null && liquidity < minLiquidity) return false;
		const volume = numberValue(row.volume_24h_usd);
		if (minVolume !== null && volume !== null && volume < minVolume) return false;
		const change = numberValue(row.price_change_h24);
		if (minChange !== null && change !== null && change < minChange) return false;
		if (maxChange !== null && change !== null && change > maxChange) return false;
		if (row.pair_created_at !== null) {
			const ageMinutes = Math.max(0, (now - Date.parse(row.pair_created_at)) / 60_000);
			if (minAge !== null && ageMinutes < minAge) return false;
			if (maxAge !== null && ageMinutes > maxAge) return false;
		}
		if (dex && row.dex.toLowerCase() !== dex) return false;
		return true;
	});

	const semantics: MarketSortSemantics =
		chain === "all"
			? search
				? "global_sort"
				: "per_chain_round_robin"
			: "per_chain_sort";
	const ordered =
		semantics === "per_chain_round_robin"
			? roundRobin(
					CHAIN_REGISTRY.map((item) =>
						sortRows(
							rows.filter((row) => row.chain === item.id),
							sort,
						),
					).filter((group) => group.length > 0),
				)
			: sortRows(rows, sort);
	const total = ordered.length;
	const page = ordered.slice(offset, offset + limit);
	const hasMore = offset + page.length < total;
	const coverage =
		search.length > 0
			? null
			: (chain === "all" ? CHAIN_REGISTRY : CHAIN_REGISTRY.filter((item) => item.id === chain)).map(
					(item) => {
						const returned = discovered.filter((row) => row.chain === item.id).length;
						const requested = SEEDS.filter((seed) => seed.chain === item.id).length;
						return {
							chain: item.id,
							requested,
							returned,
							// A chain with no fixture seeds was never asked: unknown, not empty.
							reason:
								returned > 0
									? ("pairs" as const)
									: requested > 0
										? ("no_pairs" as const)
										: ("no_seeds" as const),
						};
					},
				);

	const minLiquidityText = minLiquidity === null ? null : String(minLiquidity);
	const minVolumeText = minVolume === null ? null : String(minVolume);
	const minChangeText = minChange === null ? null : String(minChange);
	const maxChangeText = maxChange === null ? null : String(maxChange);

	return {
		rows: page,
		source,
		stale: false,
		coverage,
		ordered_by:
			semantics === "per_chain_round_robin" ? "chain_round_robin" : semantics,
		sort,
		sort_semantics: semantics,
		offset,
		limit,
		total,
		has_more: hasMore,
		next_offset: hasMore ? offset + page.length : null,
		next_cursor: hasMore ? btoa(JSON.stringify({ offset: offset + page.length })) : null,
		truncated: false,
		applied_filters: {
			chain,
			q: search || null,
			dex: dex || null,
			min_liquidity_usd: minLiquidityText,
			min_volume_24h_usd: minVolumeText,
			min_change_h24: minChangeText,
			max_change_h24: maxChangeText,
			min_pair_age_minutes: minAge,
			max_pair_age_minutes: maxAge,
			unknown_excluded: unknownExcluded,
		},
		population: {
			// Search is one feed-wide query with no per-chain coverage, matching the API
			// contract rather than pretending the fixture scanned every chain.
			chains_scanned:
				coverage === null
					? null
					: coverage.filter((item) => item.reason !== "no_seeds").length,
			addresses_requested:
				coverage === null
					? null
					: coverage.reduce((sum, item) => sum + item.requested, 0),
			rows_discovered:
				coverage === null
					? discovered.length
					: coverage.reduce((sum, item) => sum + item.returned, 0),
			rows_after_filters: total,
			rows_returned: page.length,
			truncated: false,
			sort,
			sort_semantics: semantics,
		},
	};
}

function finiteParam(value: string | number | undefined): number | null {
	if (value === undefined || value === "") return null;
	const parsed = Number(value);
	return Number.isFinite(parsed) ? parsed : null;
}

function nonNegativeParam(value: string | number | undefined): number | null {
	const parsed = finiteParam(value);
	return parsed === null || parsed < 0 ? null : parsed;
}

function numberValue(value: string | null): number | null {
	if (value === null || value === "") return null;
	const parsed = Number(value);
	return Number.isFinite(parsed) ? parsed : null;
}

function sortRows(rows: MarketRow[], sort: MarketSort): MarketRow[] {
	const number = (value: string | null): number | null => {
		if (value === null || value === "") return null;
		const parsed = Number(value);
		return Number.isFinite(parsed) ? parsed : null;
	};
	const created = (row: MarketRow): number | null => {
		if (!row.pair_created_at) return null;
		const parsed = Date.parse(row.pair_created_at);
		return Number.isFinite(parsed) ? parsed : null;
	};
	return [...rows].sort((left, right) => {
		const tie = `${left.chain}:${left.pair_address}`.localeCompare(
			`${right.chain}:${right.pair_address}`,
		);
		const compare = (a: number | null, b: number | null, descending: boolean): number => {
			if (a === null && b === null) return tie;
			if (a === null) return 1;
			if (b === null) return -1;
			return (descending ? b - a : a - b) || tie;
		};
		if (sort === "liquidity") {
			return compare(number(left.liquidity_usd), number(right.liquidity_usd), true);
		}
		if (sort === "new") {
			return compare(created(left), created(right), true);
		}
		if (sort === "pair_age") {
			return compare(created(left), created(right), false);
		}
		if (sort === "change_h24") {
			return compare(number(left.price_change_h24), number(right.price_change_h24), true);
		}
		return compare(number(left.volume_24h_usd), number(right.volume_24h_usd), true);
	});
}

function roundRobin(groups: MarketRow[][]): MarketRow[] {
	const merged: MarketRow[] = [];
	let depth = 0;
	while (true) {
		let added = false;
		for (const group of groups) {
			if (depth < group.length) {
				merged.push(group[depth]);
				added = true;
			}
		}
		if (!added) return merged;
		depth += 1;
	}
}

function findSeed(chain: string, address: string): Seed {
	const needle = address.toLowerCase();
	const seed = SEEDS.find(
		(candidate) =>
			candidate.chain === chain &&
			(candidate.base_token.toLowerCase() === needle ||
				candidate.symbol.toLowerCase() === needle ||
				candidate.pair_address.toLowerCase() === needle),
	);
	if (!seed) fail("NOT_FOUND", `no token ${chain}:${address}`, 404);
	return seed;
}

/** A deterministic small number for one seed, so a fixture value is stable across runs. */
function fixtureNumber(key: string, min: number, max: number): number {
	let hash = 0;
	for (const char of key) hash = (Math.imul(hash, 31) + char.charCodeAt(0)) >>> 0;
	return min + (hash % (max - min + 1));
}

/**
 * One evidence field. The fixture source observed this 4 s ago, so a known value carries
 * that age; an unknown value keeps the source and no value, like the API's report.
 */
function fixtureEvidence(source: Source, value: string | null): EvidenceField {
	return {
		value,
		known: value !== null,
		status: value === null ? "unknown" : "known",
		source,
		observed_at: source.observed_at,
		age_seconds: 4,
	};
}

/**
 * The token endpoint's safety report for a fixture token. The SCAM fixture answers
 * nothing, so every field stays unknown: a fixture may show sample values, but it never
 * promotes a missing check to a pass.
 */
function fixtureSafetyReport(seed: Seed, source: Source): TokenSafetyReport {
	const scam = seed.symbol === "SCAM";
	const answer = (value: string | null) =>
		fixtureEvidence(source, scam || value === null || value === "" ? null : value);
	return {
		mint_authority: answer("0"),
		freeze_authority: answer("0"),
		lp_burned_or_locked: answer("locked=100%"),
		buy_tax_pct: answer("0%"),
		sell_tax_pct: answer("0%"),
		top10_holder_share_pct: answer(`${fixtureNumber(`${seed.symbol}:top10`, 8, 28)}%`),
		dev_holding_pct: fixtureEvidence(source, null),
		dev_sold: fixtureEvidence(source, null),
		bundlers_pct: fixtureEvidence(source, null),
		snipers_pct: fixtureEvidence(source, null),
		insiders_pct: fixtureEvidence(source, null),
		holder_count: fixtureEvidence(source, null),
		holder_trend: fixtureEvidence(source, null),
		token_age_seconds: answer(
			seed.created_minutes_ago === null ? null : String(seed.created_minutes_ago * 60),
		),
		socials: {
			website: fixtureEvidence(source, null),
			twitter: fixtureEvidence(source, null),
			telegram: fixtureEvidence(source, null),
		},
	};
}

export function fixtureToken(chain: string, address: string): TokenSnapshot {
	checkChain(chain);
	const seed = findSeed(chain, address);
	const now = Date.now();
	const source = fixtureSource(now, 4);
	const row = rowFromSeed(seed, source);
	const extras = EXTRA_PAIRS[`${chain}:${seed.base_token}`] ?? [];
	const pairs: PairInfo[] = [
		{
			pair_address: row.pair_address,
			dex: row.dex,
			quote_token: row.quote_token,
			price_usd: row.price_usd,
			liquidity_usd: row.liquidity_usd,
			volume_24h_usd: row.volume_24h_usd,
			url: row.url,
		},
		...extras,
	];
	return {
		chain,
		address: seed.base_token,
		symbol: seed.symbol,
		name: seed.name,
		price_usd: seed.price,
		liquidity_usd: seed.liquidity,
		volume_24h_usd: seed.volume,
		price_change_m5: seed.m5,
		price_change_h1: seed.h1,
		price_change_h6: seed.h6,
		price_change_h24: seed.h24,
		pairs,
		safety: { status: "unknown", reason: "SAFETY_NOT_IMPLEMENTED" },
		safety_report: fixtureSafetyReport(seed, source),
		source,
		stale: false,
	};
}

function sampleHash(text: string): number {
	let hash = 2166136261;
	for (let index = 0; index < text.length; index += 1) {
		hash = Math.imul(hash ^ text.charCodeAt(index), 16777619);
	}
	return hash >>> 0;
}

/**
 * API-shaped metadata for one fixture token: market, holders, four activity windows,
 * the seven safety checks and a profile. It is sample data for the fixture boundary and
 * every source is named `fixture`; the same token always yields the same numbers. SCAM
 * is the deliberately unsafe sample so pass, fail and unknown all render.
 */
export function fixtureTokenMetadata(chain: string, address: string): TokenMetadata {
	checkChain(chain);
	const seed = findSeed(chain, address);
	const now = Date.now();
	const source = fixtureSource(now, 4);
	const hash = sampleHash(`${seed.chain}:${seed.base_token}`);
	const metric = (
		value: string | number | boolean | null,
		unit: string,
	): MetadataMetric => {
		const text =
			typeof value === "number"
				? Number.isInteger(value)
					? String(value)
					: value.toFixed(2)
				: value;
		return {
			value: text,
			known: text !== null,
			unit,
			source,
			observed_at: source.observed_at,
		};
	};
	const windows: Record<string, MetadataWindow> = {};
	const changes: Record<string, string | null> = {
		"5m": seed.m5,
		"1h": seed.h1,
		"6h": seed.h6,
		"24h": seed.h24,
	};
	const pairAgeSeconds = (seed.created_minutes_ago ?? 0) * 60;
	const windowSeconds: [string, number][] = [
		["5m", 300],
		["1h", 3600],
		["6h", 21600],
		["24h", 86400],
	];
	const degraded: string[] = [];
	windowSeconds.forEach(([window, seconds], index) => {
		// A window longer than the pair's life would show activity from before it existed.
		const suppressed = pairAgeSeconds < seconds;
		if (suppressed) degraded.push(`WINDOW_EXCEEDS_PAIR_AGE:${window}`);
		const value = (number: number) => (suppressed ? null : number);
		const buys = value(120 + ((hash >>> index) % 900));
		const sells = value(90 + ((hash >>> (index + 4)) % 700));
		windows[window] = {
			price_change_pct: metric(suppressed ? null : (changes[window] ?? null), "percent"),
			buys: metric(buys, "count"),
			sells: metric(sells, "count"),
			buy_volume_usd: metric(buys === null ? null : buys * (8 + (hash % 17)), "usd"),
			sell_volume_usd: metric(sells === null ? null : sells * (7 + (hash % 13)), "usd"),
			buying_makers: metric(buys === null ? null : Math.max(1, Math.round(buys / 3)), "count"),
			selling_makers: metric(sells === null ? null : Math.max(1, Math.round(sells / 3)), "count"),
			bsr: metric(buys === null || sells === null ? null : buys / sells, "ratio"),
		};
	});
	const unsafe = seed.symbol === "SCAM";
	const check = (ok: boolean | null, value: string): MetadataCheck => ({
		status: ok === null ? "unknown" : ok ? "pass" : "fail",
		value,
		reason: ok === null ? "The source did not answer this check" : null,
		source,
		observed_at: source.observed_at,
	});
	const checks: Record<string, MetadataCheck> = {
		mint_revoked: check(true, "yes"),
		freeze_revoked: check(unsafe ? null : true, unsafe ? "not checked" : "yes"),
		lp_burned_or_locked: check(!unsafe, unsafe ? "unlocked" : "burned 100%"),
		top_10_under_30: check(!unsafe, unsafe ? "61%" : "18.4%"),
		dev_under_5: check(!unsafe, unsafe ? "22%" : "2.1%"),
		sells_work: check(unsafe ? false : true, unsafe ? "simulated sell reverted" : "simulated sell passed"),
		buy_sell_tax: check(unsafe ? false : true, unsafe ? "5% / 12%" : "0% / 0%"),
	};
	return {
		chain,
		address: seed.base_token,
		symbol: metric(seed.symbol, "text"),
		name: metric(seed.name, "text"),
		market: {
			price_usd: metric(seed.price, "usd"),
			market_cap_usd: metric(120_000 + (hash % 900_000), "usd"),
			fdv_usd: metric(140_000 + (hash % 1_200_000), "usd"),
			liquidity_usd: metric(seed.liquidity, "usd"),
			liquidity_change_pct: metric((hash % 900) / 100 - 2, "percent"),
		},
		liquidity: {
			state: metric(unsafe ? "unlocked" : "burned", "state"),
			lp_burned_pct: metric(unsafe ? 0 : 100, "percent"),
			lp_locked_pct: metric(unsafe ? 0 : 0, "percent"),
			lp_lock_duration_seconds: metric(null, "seconds"),
		},
		holders: {
			count: metric(400 + (hash % 5_000), "count"),
			change_h1_pct: metric((hash % 400) / 10, "percent"),
			top_10_pct: metric(unsafe ? 61 : 18.4, "percent"),
			dev_holdings_pct: metric(unsafe ? 22 : 2.1, "percent"),
		},
		pair_age_seconds: metric((seed.created_minutes_ago ?? 0) * 60, "seconds"),
		windows,
		safety: {
			checks,
			buy_tax_pct: metric(unsafe ? 5 : 0, "percent"),
			sell_tax_pct: metric(unsafe ? 12 : 0, "percent"),
		},
		profile: {
			tags: {
				chain,
				type: "meme",
				age: "established",
				liquidity: unsafe ? "unlocked" : "burned",
				risk: unsafe ? "high" : "low",
			},
			default_exit_profile: "Standard",
			warnings: unsafe ? ["LP_UNLOCKED"] : [],
		},
		degraded,
	};
}

const TIMEFRAME_SECONDS: Record<string, number> = {
	"1m": 60,
	"5m": 300,
	"15m": 900,
	"1h": 3600,
	"4h": 14400,
	"1d": 86400,
};

function mulberry32(seed: number): () => number {
	let state = seed >>> 0;
	return () => {
		state = (state + 0x6d2b79f5) >>> 0;
		let t = state;
		t = Math.imul(t ^ (t >>> 15), t | 1);
		t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
		return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
	};
}

const CANDLE_EMPTY_ADDRESSES = new Set([
	"Scam1111111111111111111111111111111111111111",
	"5z3EqYQo9HiCEs3R84RCDMu2n7anpDMxR3T7dRntZ0bV",
]);

/**
 * Deterministic fixture candle series, mirroring the API's fixture mode: same inputs,
 * same bars, no network, source named `fixture`. Bars walk from the token's fixture
 * price so the chart and the page header agree; a reload shows the same history.
 * The SCAM fixture token has no pool, so it returns the honest empty series with
 * reason CANDLES_EMPTY — the page must show its empty state, never a flat line.
 */
export function fixtureTokenCandles(
	chain: string,
	address: string,
	timeframe = "5m",
	limit = 120,
): CandlesOut {
	checkChain(chain);
	const seconds = TIMEFRAME_SECONDS[timeframe] ?? 300;
	const now = Date.now();
	const source = fixtureSource(now, 4);
	if (CANDLE_EMPTY_ADDRESSES.has(address)) {
		return {
			chain,
			token_address: address,
			timeframe,
			pool_address: null,
			candles: [],
			source,
			stale: false,
			reason: "CANDLES_EMPTY",
		};
	}
	const seed = SEEDS.find(
		(candidate) =>
			candidate.chain === chain && candidate.base_token.toLowerCase() === address.toLowerCase(),
	);
	let hash = 0;
	for (const char of `${chain}:${address}:${timeframe}`) {
		hash = (Math.imul(hash, 31) + char.charCodeAt(0)) >>> 0;
	}
	const rand = mulberry32(hash);
	let price = seed ? Number(seed.price) : 1;
	if (!Number.isFinite(price) || price <= 0) price = 1;
	const latestClosed = Math.floor(now / 1000 / seconds) - 1;
	const bars: Candle[] = [];
	for (let index = limit - 1; index >= 0; index--) {
		const openSeconds = (latestClosed - index) * seconds;
		const open = price;
		const change = (rand() - 0.5) * 0.02;
		const close = Math.max(open * (1 + change), 1e-12);
		const high = Math.max(open, close) * (1 + rand() * 0.004);
		const low = Math.min(open, close) * (1 - rand() * 0.004);
		const volume = 1000 + rand() * 99000;
		bars.push({
			open_time: new Date(openSeconds * 1000).toISOString(),
			close_time: new Date((openSeconds + seconds) * 1000).toISOString(),
			timeframe_seconds: seconds,
			open: decimal(open),
			high: decimal(high),
			low: decimal(low),
			close: decimal(close),
			volume: decimal(volume),
		});
		price = close;
	}
	return {
		chain,
		token_address: address,
		timeframe,
		pool_address: null,
		candles: bars,
		source,
		stale: false,
		reason: null,
	};
}

/** Trim fixture float output to a decimal string; display only, never page math. */
function decimal(value: number): string {
	if (!Number.isFinite(value)) return "0";
	return value
		.toFixed(8)
		.replace(/0+$/, "")
		.replace(/\.$/, "");
}

export function fixtureQuote(query: QuoteQuery): Quote {
	checkChain(query.chain);
	const snapshot = fixtureToken(query.chain, query.token);
	const amount = Number(query.amountUsd);
	if (!Number.isFinite(amount) || amount <= 0) {
		fail("INVALID_AMOUNT", "amount_usd must be greater than zero", 422);
	}
	// Parity with the quote service: SCAM has no exit, so neither side can quote.
	if (snapshot.symbol === "SCAM") {
		fail(
			"NO_SELL_ROUTE",
			query.side === "sell" ? "no full-size sell route" : "buy has no full-size sell route",
			502,
		);
	}
	const price = Number(snapshot.price_usd);
	if (!Number.isFinite(price) || price <= 0) {
		fail("NO_SELL_ROUTE", "no executable paper mark", 502);
	}
	const isSolana = query.chain === "solana";
	const now = Date.now();
	const sell = query.side === "sell";
	const kind = isSolana ? "jupiter" : "paper_mark";
	const amountIn = decimal(sell ? amount / price : amount);
	const amountOut = decimal(sell ? amount : amount / price);
	const source = fixtureSource(now, 1);
	const model = previewCost({
		kind,
		// The journal notional: USD paid on a buy, USD proceeds on a sell.
		notional_usd: sell ? amountOut : amountIn,
		venue_fee_usd: "0",
		amount_out: amountOut,
	});
	return {
		chain: query.chain,
		token_in: sell ? snapshot.address : "USDC",
		token_out: sell ? "USDC" : snapshot.address,
		side: sell ? "sell" : "buy",
		// A sell is sized from the USD notional at the observed mark.
		amount_in: amountIn,
		amount_out: amountOut,
		price: snapshot.price_usd ?? "0",
		price_impact_pct: null,
		fee_usd: "0",
		kind,
		route: isSolana ? "Jupiter v6 → Raydium" : null,
		source,
		cost_preview: {
			...model,
			price_impact_pct: null,
			source,
		},
	};
}
