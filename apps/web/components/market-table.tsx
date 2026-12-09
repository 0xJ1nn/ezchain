// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import { AssetLabel } from "@/components/asset-label";
import { tokenColor } from "@/components/coin";
import { MarketTable as SharedMarketTable, type LinkRenderer, type MarketRowView } from "@ezchain/ui";
import type { MarketRow } from "@/lib/api";
import {
	ageLabel,
	formatUsdCompact,
	formatUsdPrice,
	pairAgeLabel,
	shortAddress,
	sourceLabel,
} from "@/lib/live-format";
import { watchlistKey } from "@/lib/watchlist";
import { useWatchlist, WatchlistToggle } from "./watchlist-toggle";

const NextLink: LinkRenderer = ({ href, children, ...rest }) => (
	<Link href={href} {...rest}>
		{children}
	</Link>
);

function entryLabel(symbol: string, baseToken: string): string {
	return symbol || shortAddress(baseToken);
}

/**
 * The markets table adapter: it maps the server rows into display values and
 * supplies the application's router, token mark and watchlist star to the
 * shared table. The shared component owns the markup, columns and states.
 */
export function MarketTable({
	rows,
	chainNames,
	starredOnly = false,
	showAllHref,
	now,
	heldKeys,
	sparks,
	showStar = false,
}: {
	rows: MarketRow[];
	chainNames: Record<string, string>;
	starredOnly?: boolean;
	showAllHref?: string;
	now?: number;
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
	const labelFor = (id: string) => chainNames[id] ?? id;
	const starredKeys = new Set(entries.map((entry) => watchlistKey(entry.chain, entry.base_token)));
	const pageKeys = new Set(rows.map((row) => watchlistKey(row.chain, row.base_token)));
	const visible = starredOnly
		? rows.filter((row) => starredKeys.has(watchlistKey(row.chain, row.base_token)))
		: rows;
	const missing = starredOnly
		? entries.filter((entry) => !pageKeys.has(watchlistKey(entry.chain, entry.base_token)))
		: [];

	const view = (row: MarketRow): MarketRowView => ({
		key: `${row.chain}:${row.pair_address}`,
		href: `/tokens/${row.chain}/${row.base_token}`,
		baseToken: row.base_token,
		symbol: row.symbol,
		name: row.name,
		chain: row.chain,
		chainLabel: labelFor(row.chain),
		chainInitial: labelFor(row.chain).slice(0, 1).toUpperCase(),
		price: formatUsdPrice(row.price_usd),
		change1h: row.price_change_h1,
		change24h: row.price_change_h24,
		volume: formatUsdCompact(row.volume_24h_usd),
		liquidity: formatUsdCompact(row.liquidity_usd),
		sourceAge: `${sourceLabel(row.source.name)} · ${ageLabel(row.source.observed_at, clock)}`,
		pairAge: pairAgeLabel(row.pair_created_at, clock),
		spark: sparks?.[watchlistKey(row.chain, row.base_token)],
		held: held ? held.has(watchlistKey(row.chain, row.base_token)) : null,
	});

	return (
		<SharedMarketTable
			rows={visible.map(view)}
			linkComponent={NextLink}
			starred={
				starredOnly
					? {
							entries: entries.length,
							visible: visible.length,
							missing: missing.map((entry) => entryLabel(entry.symbol, entry.base_token)),
						}
					: undefined
			}
			watchlistHref="/watchlist"
			showAllHref={showAllHref}
			showStar={showStar}
			showSpark={sparks !== undefined}
			showPosition={held !== null}
			tokenMarkFor={(row) => (
				<AssetLabel
					symbol={row.symbol}
					name={row.name}
					chain={row.chain}
					chainName={row.chainLabel}
					color={tokenColor(row.symbol)}
				/>
			)}
			starFor={(row) => (
				<WatchlistToggle
					chain={row.chain}
					baseToken={row.baseToken}
					symbol={row.symbol}
					name={row.name}
				/>
			)}
		/>
	);
}
