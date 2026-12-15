// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import type { ReactNode } from "react";

import { AssetLabel } from "@/components/asset-label";
import { tokenColor } from "@/components/coin";
import { MarketSpark } from "@/components/market-spark";
import { ChecksCell, MetadataCell } from "@/components/metadata-cells";
import { SectionCustomize, useSectionFields } from "@/components/section-customize";
import { Badge } from "@/components/ui";
import { ValueProvenance, type ProvenanceMode } from "@/components/value-provenance";
import { webMode } from "@/lib/api";
import type { MarketRow, TokenMetadata } from "@/lib/api";
import {
	formatUsdCompact,
	formatUsdPrice,
	pairAgeLabel,
	parseDecimal,
	shortAddress,
} from "@/lib/live-format";
import { sectionSpec, type SectionId } from "@/lib/section-fields";
import { useTokenMetadata } from "@/lib/use-token-metadata";
import { watchlistKey } from "@/lib/watchlist";
import styles from "./market-table.module.css";
import { useWatchlist, WatchlistToggle } from "./watchlist-toggle";

function TokenCell({ row, chainName }: { row: MarketRow; chainName: string }) {
	return (
		<Link className="row" href={`/tokens/${row.chain}/${row.base_token}`}>
			<AssetLabel
				symbol={row.symbol}
				name={row.name}
				chain={row.chain}
				chainName={chainName}
				color={tokenColor(row.symbol)}
			/>
		</Link>
	);
}

// The board's delta (design/brand/kit.js ezDelta): an 8×8 triangle, a signed value to
// two decimals, green for a rise and red for a fall. Unknown is an em dash, never 0.00%.
function Change({ value }: { value: string | null }) {
	const n = parseDecimal(value);
	if (n === null) {
		return (
			<span className="delta flat" title="Not enough trades yet">
				—
			</span>
		);
	}
	const up = n >= 0;
	return (
		<span className={`delta ${up ? "up" : "down"} ${styles.change}`}>
			<svg viewBox="0 0 8 8" aria-hidden="true">
				<path d={up ? "M4 1 7.5 6.5H.5Z" : "M4 7 .5 1.5h7Z"} fill="currentColor" />
			</svg>
			{up ? "+" : "−"}
			{Math.abs(n).toFixed(2)}%
		</span>
	);
}

// The board tints its 7-day spark by direction and prints nothing when the series is
// missing. An unavailable series stays an em dash with a reason, never a flat line.
function SparkCell({ values, symbol }: { values?: readonly number[]; symbol: string }) {
	const series = values ?? [];
	return (
		<MarketSpark
			values={[...series]}
			tone={series.length > 1 && series[series.length - 1] < series[0] ? "err" : "ok"}
			label={
				series.length > 0
					? `${symbol} last 7 days`
					: `${symbol} last 7 days unavailable`
			}
		/>
	);
}

function entryLabel(symbol: string, baseToken: string): string {
	return symbol || shortAddress(baseToken);
}

interface RowContext {
	row: MarketRow;
	now: number;
	mode: ProvenanceMode;
	chainName: string;
	metadata?: TokenMetadata;
	metadataError?: string;
	spark?: readonly number[];
	held: boolean | null;
}

export type { RowContext };

interface Column {
	key: string;
	label: string;
	hideSm?: boolean;
	numeric?: boolean;
	cell: (context: RowContext) => ReactNode;
	/** A numeric value the row can be sorted or filtered on; null sorts last. */
	sortValue?: (context: RowContext) => number | null;
}

const SOURCE_COLUMN: Column = {
	key: "source",
	label: "Source · age",
	cell: ({ row, now, mode }) => (
		<ValueProvenance
			mode={mode}
			source={row.source.name}
			observedAt={row.source.observed_at}
			now={now}
		/>
	),
};

const POSITION_COLUMN: Column = {
	key: "position",
	label: "Position",
	cell: ({ held }) =>
		held === null ? null : held ? (
			<Badge tone="ok" title="The paper account holds this token">
				open
			</Badge>
		) : (
			<span className="small muted">—</span>
		),
	sortValue: ({ held }) => (held === null ? null : held ? 1 : 0),
};

const COLUMNS: Record<string, Column> = {
	price: {
		key: "price",
		label: "Price",
		numeric: true,
		cell: ({ row }) => <span className="mono">{formatUsdPrice(row.price_usd)}</span>,
		sortValue: ({ row }) => parseDecimal(row.price_usd),
	},
	c5: {
		key: "c5",
		label: "5m",
		numeric: true,
		hideSm: true,
		cell: ({ row, metadata, metadataError, now }) =>
			metadata ? (
				<MetadataCell
					metric={metadata.windows["5m"]?.price_change_pct}
					format="percent"
					reason={metadataError ?? "Pair younger than 5m"}
					now={now}
				/>
			) : (
				<Change value={row.price_change_m5} />
			),
		sortValue: ({ row, metadata }) =>
			parseDecimal(metadata?.windows["5m"]?.price_change_pct?.value as string) ??
			parseDecimal(row.price_change_m5),
	},
	c1: {
		key: "c1",
		label: "1h",
		numeric: true,
		hideSm: true,
		cell: ({ row, metadata, metadataError, now }) =>
			metadata ? (
				<MetadataCell
					metric={metadata.windows["1h"]?.price_change_pct}
					format="percent"
					reason={metadataError ?? "Pair younger than 1h"}
					now={now}
				/>
			) : (
				<Change value={row.price_change_h1} />
			),
		sortValue: ({ row, metadata }) =>
			parseDecimal(metadata?.windows["1h"]?.price_change_pct?.value as string) ??
			parseDecimal(row.price_change_h1),
	},
	c24: {
		key: "c24",
		label: "24h",
		numeric: true,
		cell: ({ row, metadata, metadataError, now }) =>
			metadata ? (
				<MetadataCell
					metric={metadata.windows["24h"]?.price_change_pct}
					format="percent"
					reason={metadataError ?? "Pair younger than 24h"}
					now={now}
				/>
			) : (
				<Change value={row.price_change_h24} />
			),
		sortValue: ({ row, metadata }) =>
			parseDecimal(metadata?.windows["24h"]?.price_change_pct?.value as string) ??
			parseDecimal(row.price_change_h24),
	},
	vol: {
		key: "vol",
		label: "Volume 24h",
		numeric: true,
		hideSm: true,
		cell: ({ row }) => <span className="mono">{formatUsdCompact(row.volume_24h_usd)}</span>,
		sortValue: ({ row }) => parseDecimal(row.volume_24h_usd),
	},
	liq: {
		key: "liq",
		label: "Liquidity",
		numeric: true,
		cell: ({ row, metadata, metadataError, now }) => {
			if (!metadata) return <span className="mono">{formatUsdCompact(row.liquidity_usd)}</span>;
			const liquidity = metadata.market.liquidity_usd;
			const change = metadata.market.liquidity_change_pct;
			// The board prints the value with its arrow, or a dash alone: an unknown
			// liquidity never carries an arrow.
			const known = liquidity.known && liquidity.value !== null;
			return (
				<span className="mono" style={{ display: "inline-flex", gap: 4 }}>
					<MetadataCell
						metric={liquidity}
						format="usd"
						reason={metadataError ?? "No pool liquidity reported"}
						now={now}
					/>
					{known && change?.known ? (
						<span
							className={Number(change.value) >= 0 ? "up" : "down"}
							title={`Liquidity change · ${change.value}%`}
						>
							{Number(change.value) >= 0 ? "▲" : "▼"}
						</span>
					) : null}
				</span>
			);
		},
		sortValue: ({ row, metadata }) =>
			parseDecimal((metadata?.market.liquidity_usd.value as string) ?? null) ??
			parseDecimal(row.liquidity_usd),
	},
	mc: {
		key: "mc",
		label: "Market cap",
		numeric: true,
		hideSm: true,
		cell: ({ metadata, metadataError, now }) => (
			<MetadataCell
				metric={metadata?.market.market_cap_usd}
				format="usd"
				reason={metadataError ?? "No market cap reported"}
				now={now}
			/>
		),
		sortValue: ({ metadata }) =>
			parseDecimal(metadata?.market.market_cap_usd.value as string),
	},
	fdv: {
		key: "fdv",
		label: "FDV",
		numeric: true,
		hideSm: true,
		cell: ({ metadata, metadataError, now }) => (
			<MetadataCell
				metric={metadata?.market.fdv_usd}
				format="usd"
				reason={metadataError ?? "No max supply reported"}
				now={now}
			/>
		),
		sortValue: ({ metadata }) => parseDecimal(metadata?.market.fdv_usd.value as string),
	},
	lp: {
		key: "lp",
		label: "LP",
		hideSm: true,
		cell: ({ metadata, metadataError, now }) => (
			<MetadataCell
				metric={metadata?.liquidity.state}
				format="text"
				reason={metadataError ?? "No single pool to read a lock from"}
				now={now}
			/>
		),
		sortValue: ({ metadata }) => {
			const state = metadata?.liquidity.state.value;
			return state === "burned" ? 3 : state === "locked" ? 2 : state === "unlocked" ? 1 : null;
		},
	},
	hold: {
		key: "hold",
		label: "Holders",
		numeric: true,
		hideSm: true,
		cell: ({ metadata, metadataError, now }) => (
			<MetadataCell
				metric={metadata?.holders.count}
				format="count"
				reason={metadataError ?? "Holders are not indexed for this token"}
				now={now}
			/>
		),
		sortValue: ({ metadata }) => parseDecimal(metadata?.holders.count.value as string),
	},
	top10: {
		key: "top10",
		label: "Top 10",
		numeric: true,
		hideSm: true,
		cell: ({ metadata, metadataError, now }) => (
			<MetadataCell
				metric={metadata?.holders.top_10_pct}
				format="percent"
				reason={metadataError ?? "Not counted for this token"}
				now={now}
			/>
		),
		sortValue: ({ metadata }) => parseDecimal(metadata?.holders.top_10_pct.value as string),
	},
	dev: {
		key: "dev",
		label: "Dev",
		numeric: true,
		hideSm: true,
		cell: ({ metadata, metadataError, now }) => (
			<MetadataCell
				metric={metadata?.holders.dev_holdings_pct}
				format="percent"
				reason={metadataError ?? "No dev wallet reported"}
				now={now}
			/>
		),
		sortValue: ({ metadata }) =>
			parseDecimal(metadata?.holders.dev_holdings_pct.value as string),
	},
	txns: {
		key: "txns",
		label: "Txns 24h",
		numeric: true,
		hideSm: true,
		cell: ({ metadata, metadataError, now }) => (
			<MetadataCell
				metric={metadata?.windows["24h"]?.buys}
				format="count"
				reason={metadataError ?? "Not enough trades in this window"}
				now={now}
			/>
		),
		sortValue: ({ metadata }) => parseDecimal(metadata?.windows["24h"]?.buys.value as string),
	},
	makers: {
		key: "makers",
		label: "Makers 24h",
		numeric: true,
		hideSm: true,
		cell: ({ metadata, metadataError, now }) => (
			<MetadataCell
				metric={metadata?.windows["24h"]?.buying_makers}
				format="count"
				reason={metadataError ?? "Not enough trades in this window"}
				now={now}
			/>
		),
		sortValue: ({ metadata }) =>
			parseDecimal(metadata?.windows["24h"]?.buying_makers.value as string),
	},
	bsr: {
		key: "bsr",
		label: "BSR",
		numeric: true,
		hideSm: true,
		cell: ({ metadata, metadataError, now }) => (
			<MetadataCell
				metric={metadata?.windows["24h"]?.bsr}
				format="ratio"
				reason={metadataError ?? "Not enough trades in this window"}
				now={now}
			/>
		),
		sortValue: ({ metadata }) => parseDecimal(metadata?.windows["24h"]?.bsr.value as string),
	},
	age: {
		key: "age",
		label: "Age",
		hideSm: true,
		cell: ({ row, now }) => (
			<span className="small muted">{pairAgeLabel(row.pair_created_at, now)}</span>
		),
		sortValue: ({ row }) => {
			if (!row.pair_created_at) return null;
			const time = Date.parse(row.pair_created_at);
			return Number.isFinite(time) ? time : null;
		},
	},
	checks: {
		key: "checks",
		label: "Checks",
		cell: ({ metadata, now }) => <ChecksCell metadata={metadata} now={now} />,
		sortValue: ({ metadata }) => {
			if (!metadata) return null;
			return Object.values(metadata.safety.checks).filter((check) => check.status === "pass")
				.length;
		},
	},
	spark: {
		key: "spark",
		label: "7d",
		hideSm: true,
		cell: ({ row, spark }) => <SparkCell values={spark} symbol={row.symbol} />,
		sortValue: ({ spark }) => (spark && spark.length > 0 ? spark[spark.length - 1]! : null),
	},
	source: SOURCE_COLUMN,
	position: POSITION_COLUMN,
};

// The columns a section shows, in the board's order (design/brand/app.html FIELDS and
// its table renderers). Fields the registry names but this table cannot source yet stay
// out rather than render an empty header.
const SECTION_COLUMNS: Record<SectionId, string[]> = {
	holdings: [],
	tiles: [],
	watchlist: [
		"price",
		"c5",
		"c1",
		"c24",
		"liq",
		"mc",
		"fdv",
		"lp",
		"hold",
		"top10",
		"dev",
		"txns",
		"vol",
		"makers",
		"bsr",
		"age",
		"checks",
		"spark",
	],
	launches: ["age", "price", "mc", "liq", "hold", "c5", "c1", "bsr", "vol", "checks"],
	trending: ["vol", "price", "liq", "hold", "c5", "c1", "c24", "bsr", "age", "checks"],
	strip: [],
};

export interface MarketTableSort {
	key: string;
	direction: "asc" | "desc";
}

export function MarketTable({
	rows,
	chainNames,
	starredOnly = false,
	showAllHref,
	now,
	heldKeys,
	sparks,
	showStar = false,
	mode = "unknown",
	section,
	metadata: metadataProp,
	metadataErrors: metadataErrorsProp,
	fields: fieldsProp,
	sort,
	onSort,
	renderActions,
}: {
	rows: MarketRow[];
	chainNames: Record<string, string>;
	starredOnly?: boolean;
	showAllHref?: string;
	now?: number;
	/** The data mode the rows came from. A fixture row is labelled, never called live. */
	mode?: ProvenanceMode;
	/**
	 * The board's markets row starts with the token mark and has no star; its watchlist
	 * frame shows a star on every row. A surface opts in when the board's frame has one.
	 */
	showStar?: boolean;
	/**
	 * `chain:base_token` keys the paper account holds. When present the table gains a
	 * Position column; when absent it gains no column at all, so a surface that has no
	 * account read (Markets) keeps the shape its own tests pin.
	 */
	heldKeys?: readonly string[];
	/**
	 * `chain:base_token` keys of the board's 7-day trend, one series per row. When absent
	 * the table gains no Spark column, so a surface that has no series read keeps its
	 * own shape. An empty series prints an em dash, never a flat invented line.
	 */
	sparks?: Readonly<Record<string, readonly number[]>>;
	/**
	 * Render one of the board's named sections: its own field set from the registry, its
	 * Customize popover, and the metadata columns that need a per-token read.
	 */
	section?: SectionId;
	/** Pre-read metadata when the owner already fetched it (the watchlist filters on it). */
	metadata?: ReadonlyMap<string, TokenMetadata>;
	metadataErrors?: ReadonlyMap<string, string>;
	/** The owner already holds the field choice (it also filters rows on it). */
	fields?: Set<string>;
	sort?: MarketTableSort;
	onSort?: (key: string) => void;
	/** Extra row actions (alert, trade) rendered in a last column. */
	renderActions?: (context: RowContext) => ReactNode;
}) {
	const entries = useWatchlist();
	const clock = now ?? Date.now();
	// A caller that does not name the mode gets the one the app is actually serving
	// (lib/api.ts webMode), never an assumed live.
	const effectiveMode: ProvenanceMode = mode !== "unknown" ? mode : webMode();
	const held = heldKeys ? new Set(heldKeys) : null;
	const sparkFor = (row: MarketRow) => sparks?.[watchlistKey(row.chain, row.base_token)];
	const labelFor = (id: string) => chainNames[id] ?? id;
	const starredKeys = new Set(
		entries.map((entry) => watchlistKey(entry.chain, entry.base_token)),
	);
	const pageKeys = new Set(rows.map((row) => watchlistKey(row.chain, row.base_token)));
	const visibleRows = starredOnly
		? rows.filter((row) => starredKeys.has(watchlistKey(row.chain, row.base_token)))
		: rows;
	const missing = starredOnly
		? entries.filter((entry) => !pageKeys.has(watchlistKey(entry.chain, entry.base_token)))
		: [];
	const missingNames = missing.map((entry) => entryLabel(entry.symbol, entry.base_token)).join(", ");

	// The section's choice and its metadata reads. A caller that already holds either
	// passes it in; the hooks still run with silent inputs so their order never changes.
	const fieldState = useSectionFields(section ?? "launches");
	const activeFields = fieldsProp ?? fieldState.fields;
	const needsMetadata = section === "launches" || section === "trending" || section === "watchlist";
	const fetched = useTokenMetadata(
		needsMetadata && !metadataProp
			? visibleRows.map((row) => ({ chain: row.chain, address: row.base_token }))
			: [],
	);
	const metadata = metadataProp ?? fetched.metadata;
	const metadataErrors = metadataErrorsProp ?? fetched.errors;

	const sectionColumns = section ? SECTION_COLUMNS[section] : null;
	const keys =
		sectionColumns && section
			? [
					...sectionColumns.filter(
						(key) =>
							!sectionSpec(section).fields.some((field) => field.key === key) ||
							activeFields.has(key),
					),
					// The watchlist keeps the row's source and the paper position at the end,
					// so a value's provenance is on the row even when every cell is unknown.
					...(section === "watchlist"
						? ["source", ...(held ? ["position"] : [])]
						: []),
				]
			: [
					"price",
					"c1",
					"c24",
					"vol",
					"liq",
					...(sparks ? ["spark"] : []),
					"source",
					"age",
					...(held ? ["position"] : []),
					"checks",
				];

	// The plain markets table keeps the labels its own specs pin; a named section uses
	// the board's labels from the column definitions above.
	const DEFAULT_LABELS: Record<string, string> = {
		vol: "Vol 24h",
		age: "Pair age",
		checks: "Safety",
	};
	const columns = keys
		.map((key) => COLUMNS[key])
		.filter((column): column is Column => Boolean(column))
		.map((column) =>
			section ? column : { ...column, label: DEFAULT_LABELS[column.key] ?? column.label },
		);
	const sortedRows = sort
		? [...visibleRows].sort((a, b) => {
				const column = columns.find((candidate) => candidate.key === sort.key);
				if (!column?.sortValue) return 0;
				const left = column.sortValue({
					row: a,
					now: clock,
					mode: effectiveMode,
					chainName: labelFor(a.chain),
					metadata: metadata.get(watchlistKey(a.chain, a.base_token)),
					metadataError: metadataErrors.get(watchlistKey(a.chain, a.base_token)),
					spark: sparkFor(a),
					held: held ? held.has(watchlistKey(a.chain, a.base_token)) : null,
				});
				const right = column.sortValue({
					row: b,
					now: clock,
					mode: effectiveMode,
					chainName: labelFor(b.chain),
					metadata: metadata.get(watchlistKey(b.chain, b.base_token)),
					metadataError: metadataErrors.get(watchlistKey(b.chain, b.base_token)),
					spark: sparkFor(b),
					held: held ? held.has(watchlistKey(b.chain, b.base_token)) : null,
				});
				if (left === null && right === null) return 0;
				if (left === null) return 1;
				if (right === null) return -1;
				return sort.direction === "asc" ? left - right : right - left;
			})
		: visibleRows;

	return (
		<>
			{starredOnly && (
				<div className={styles.starredNote} data-testid="starred-only-summary">
					<Badge tone="ghost">STARRED ONLY</Badge>
					<span className={`small ${styles.noteText}`}>
						{entries.length === 0
							? "No tokens are starred yet. Use the star on a token or position page to add one."
							: visibleRows.length > 0
								? `Showing ${visibleRows.length} starred row${
										visibleRows.length === 1 ? "" : "s"
									} on this server page.`
								: "No starred markets on this server page."}
						{missing.length > 0 && (
							<>
								{" "}
								{missing.length} starred token{missing.length === 1 ? "" : "s"} not on this
								page: {missingNames}.{" "}
								<Link href="/watchlist" aria-label="Open watchlist">
									Open watchlist →
								</Link>
							</>
						)}{" "}
						The footer counts describe the server result; the star narrows this page in your
						browser.
					</span>
					{showAllHref && (
						<Link className={`small ${styles.showAll}`} href={showAllHref}>
							Show all markets
						</Link>
					)}
				</div>
			)}

			{section && !fieldsProp ? (
				<div className="row mb-8" style={{ justifyContent: "flex-end" }}>
					<SectionCustomize
						section={section}
						fields={fieldState.fields}
						onToggle={fieldState.toggle}
						onReset={fieldState.reset}
					/>
				</div>
			) : null}

			{visibleRows.length > 0 && (
				<div className="table-wrap" tabIndex={0} role="region" aria-label="Markets table">
					<table className="table">
						<caption className="sr-only">Markets</caption>
						<thead>
							<tr>
								<th scope="col">{section === "launches" ? "Launch" : "Token"}</th>
								{columns.map((column) => (
									<th
										key={column.key}
										scope="col"
										className={[column.numeric ? "num" : "", column.hideSm ? "col-hide-sm" : ""]
											.filter(Boolean)
											.join(" ")}
									>
										{onSort && column.sortValue ? (
											<button
												type="button"
												className={styles.sortButton}
												aria-label={`Sort by ${column.label}`}
												aria-pressed={sort?.key === column.key}
												onClick={() => onSort(column.key)}
											>
												{column.label}
												{sort?.key === column.key ? (
													<span aria-hidden="true">{sort?.direction === "asc" ? "▲" : "▼"}</span>
												) : null}
											</button>
										) : (
											column.label
										)}
									</th>
								))}
								{renderActions ? <th scope="col">Actions</th> : null}
							</tr>
						</thead>
						<tbody>
							{sortedRows.map((row) => {
								const context: RowContext = {
									row,
									now: clock,
									mode: effectiveMode,
									chainName: labelFor(row.chain),
									metadata: metadata.get(watchlistKey(row.chain, row.base_token)),
									metadataError: metadataErrors.get(watchlistKey(row.chain, row.base_token)),
									spark: sparkFor(row),
									held: held ? held.has(watchlistKey(row.chain, row.base_token)) : null,
								};
								return (
									<tr key={`${row.chain}:${row.pair_address}`}>
										<td>
											<div className={styles.identity}>
												{showStar && (
													<WatchlistToggle
														chain={row.chain}
														baseToken={row.base_token}
														symbol={row.symbol}
														name={row.name}
													/>
												)}
												<TokenCell row={row} chainName={labelFor(row.chain)} />
											</div>
											{section === "launches" || section === "trending" ? (
												<span style={{ display: "block", marginTop: 4 }}>
													<ValueProvenance
														mode={effectiveMode}
														source={row.source.name}
														observedAt={row.source.observed_at}
														now={clock}
													/>
												</span>
											) : null}
										</td>
										{columns.map((column) => (
											<td
												key={column.key}
												className={[column.numeric ? "num" : "", column.hideSm ? "col-hide-sm" : ""]
													.filter(Boolean)
													.join(" ")}
											>
												{column.cell(context)}
											</td>
										))}
										{renderActions ? <td>{renderActions(context)}</td> : null}
									</tr>
								);
							})}
						</tbody>
					</table>
				</div>
			)}
		</>
	);
}

/**
 * One row's numeric value for a column key, the same value that column sorts on. The
 * watchlist enforces its filter chips with this, so a filter and a sort never disagree
 * about a row's value. Unknown is null, never zero.
 */
export function marketFieldValue(
	key: string,
	row: MarketRow,
	metadata: TokenMetadata | undefined,
	now = Date.now(),
): number | null {
	const column = COLUMNS[key];
	if (!column?.sortValue) return null;
	return column.sortValue({ row, now, mode: "unknown", chainName: "", metadata, held: null });
}
