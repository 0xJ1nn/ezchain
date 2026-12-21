// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The Launches tab's rows in the board's table (frame 44, option C): the filters above
// choose which launches are listed, Customize chooses the columns, and the feed's own
// bonding and safety answers fill the Bonding and Checks columns.
import { MarketTable, type LaunchExtras } from "@/components/market-table";
import { ButtonLink } from "@/components/ui";
import type { ProvenanceMode } from "@/components/value-provenance";
import type { DiscoveryMetric, DiscoveryNewPair, MarketRow } from "@/lib/api";
import { watchlistKey } from "@/lib/watchlist";

/** A metric the source answered, or null: an unknown value never becomes a zero. */
function known(metric: DiscoveryMetric): string | null {
	return metric.known ? metric.value : null;
}

function marketRow(row: DiscoveryNewPair): MarketRow {
	return {
		chain: row.chain,
		pair_address: row.pair_address,
		dex: row.dex,
		base_token: row.token_address,
		quote_token: "",
		symbol: row.symbol,
		name: row.name,
		// The table formats an empty price as an em dash.
		price_usd: known(row.price_usd) ?? "",
		liquidity_usd: known(row.liquidity_usd),
		volume_24h_usd: known(row.volume_24h_usd),
		price_change_m5: null,
		price_change_h1: null,
		price_change_h6: null,
		price_change_h24: known(row.price_change_h24_pct),
		pair_created_at: row.pair_created_at,
		url: row.url,
		source: row.source,
	};
}

export function LaunchesTable({
	rows,
	chainNames,
	now,
	mode,
}: {
	rows: DiscoveryNewPair[];
	chainNames: Record<string, string>;
	now: number;
	mode: ProvenanceMode;
}) {
	const launches: Record<string, LaunchExtras> = {};
	for (const row of rows) {
		launches[watchlistKey(row.chain, row.token_address)] = { bonding: row.bonding, safety: row.safety };
	}
	return (
		<MarketTable
			rows={rows.map(marketRow)}
			chainNames={chainNames}
			now={now}
			mode={mode}
			section="launches"
			launches={launches}
			renderActions={({ row }) => (
				<ButtonLink href={`/tokens/${row.chain}/${row.base_token}`} size="sm">
					Trade
				</ButtonLink>
			)}
		/>
	);
}
