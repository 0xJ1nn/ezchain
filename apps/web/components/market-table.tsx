// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import { AssetLabel } from "@/components/asset-label";
import { tokenColor } from "@/components/coin";
import { MarketSpark } from "@/components/market-spark";
import { Badge } from "@/components/ui";
import { ValueProvenance, type ProvenanceMode } from "@/components/value-provenance";
import type { MarketRow } from "@/lib/api";
import {
	formatUsdCompact,
	formatUsdPrice,
	pairAgeLabel,
	parseDecimal,
	shortAddress,
} from "@/lib/live-format";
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
}) {
	const entries = useWatchlist();
	const clock = now ?? Date.now();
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

			{visibleRows.length > 0 && (
				<div className="table-wrap" tabIndex={0} role="region" aria-label="Markets table">
					<table className="table">
						<caption className="sr-only">Markets</caption>
						<thead>
							<tr>
								<th scope="col">Token</th>
								<th scope="col" className="num">
									Price
								</th>
								<th scope="col" className="num col-hide-sm">
									1h
								</th>
								<th scope="col" className="num">
									24h
								</th>
								<th scope="col" className="num col-hide-sm">
									Vol 24h
								</th>
								<th scope="col" className="num">
									Liquidity
								</th>
								{sparks && (
									<th scope="col" className="col-hide-sm">
										7d
									</th>
								)}
								<th scope="col">Source · age</th>
								<th scope="col" className="col-hide-sm">
									Pair age
								</th>
								{held && <th scope="col">Position</th>}
								<th scope="col">Safety</th>
							</tr>
						</thead>
						<tbody>
							{visibleRows.map((row) => (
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
									</td>
									<td className="num mono">{formatUsdPrice(row.price_usd)}</td>
									<td className="num col-hide-sm">
										<Change value={row.price_change_h1} />
									</td>
									<td className="num">
										<Change value={row.price_change_h24} />
									</td>
									<td className="num col-hide-sm">
										{formatUsdCompact(row.volume_24h_usd)}
									</td>
									<td className="num">{formatUsdCompact(row.liquidity_usd)}</td>
									{sparks && (
										<td className="col-hide-sm">
											<SparkCell values={sparkFor(row)} symbol={row.symbol} />
										</td>
									)}
									<td>
										<ValueProvenance
											mode={mode}
											source={row.source.name}
											observedAt={row.source.observed_at}
											now={clock}
										/>
									</td>
									<td className="small muted col-hide-sm">
										{pairAgeLabel(row.pair_created_at, clock)}
									</td>
									{held && (
										<td>
											{held.has(watchlistKey(row.chain, row.base_token)) ? (
												<Badge tone="ok" title="The paper account holds this token">
													open
												</Badge>
											) : (
												<span className="small muted">—</span>
											)}
										</td>
									)}
									<td>
										<Badge tone="warn" title="Safety checks are not implemented">
											unknown
										</Badge>
									</td>
								</tr>
							))}
						</tbody>
					</table>
				</div>
			)}
		</>
	);
}
