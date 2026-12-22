// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { LazyMoverSpark } from "@/components/lazy-spark";
import { RefreshAged } from "@/components/refresh-aged";
import { TokenAvatar } from "@/components/ui";
import { MarketMovers, type LinkRenderer } from "@ezchain/ui";
import type { ApiError, MarketList } from "@/lib/api";
import { chainInitial, formatUsdPrice, initials } from "@/lib/live-format";
import { ChangeCell, compactUsd, unknown } from "./home-format";

export type MarketsOutcome = { ok: true; list: MarketList } | { ok: false; error: ApiError };

const NextLink: LinkRenderer = ({ href, children, ...rest }) => (
	<Link href={href} {...rest}>
		{children}
	</Link>
);

/** Holds the sections' place while a scan runs; it states a wait, never an empty market. */
export function HomeMarketsPending() {
	return (
		<section aria-busy="true">
			<div className="sec-hd">
				<h3>Markets</h3>
			</div>
			<div className="card">
				<div className="note" role="status">
					Reading markets…
				</div>
			</div>
		</section>
	);
}

/** Home's market sections. They await the list themselves so the account never waits. */
export async function HomeMarkets({
	markets,
	labels,
}: {
	markets: Promise<MarketsOutcome>;
	labels: Record<string, string>;
}) {
	const marketsOutcome = await markets;
	const marketRows = marketsOutcome.ok ? marketsOutcome.list.rows : [];
	const labelFor = (id: string) => labels[id] ?? id;
	const moverRows = [...marketRows]
		.sort(
			(a, b) =>
				Math.abs(Number(b.price_change_h24 ?? 0)) -
				Math.abs(Number(a.price_change_h24 ?? 0)),
		)
		.slice(0, 4);
	const watchRows = marketRows.slice(0, 5);

	return (
		<>
			{marketsOutcome.ok && marketsOutcome.list.stale && (
				<RefreshAged observedAt={marketsOutcome.list.source.observed_at} />
			)}
			<MarketMovers
				rows={moverRows.map((row) => ({
					key: `${row.chain}:${row.pair_address}`,
					href: `/tokens/${row.chain}/${row.base_token}`,
					symbol: row.symbol,
					name: row.name,
					chainLabel: labelFor(row.chain),
					chainInitial: chainInitial(labelFor(row.chain)),
					change24h: row.price_change_h24,
					price: formatUsdPrice(row.price_usd),
					liquidity: row.liquidity_usd ? compactUsd(row.liquidity_usd) : null,
					liquidityReason: "No pool liquidity reported",
					bsr: "",
					volume: compactUsd(row.volume_24h_usd),
				}))}
				linkComponent={NextLink}
				tokenMarkFor={(row) => <TokenAvatar size="sm">{initials(row.symbol)}</TokenAvatar>}
				sparkFor={(row) => {
					const pair = moverRows.find((item) => `${item.chain}:${item.pair_address}` === row.key);
					return pair ? <LazyMoverSpark chain={pair.chain} token={pair.base_token} /> : null;
				}}
				moreHref="/markets"
				emptyNote={marketsOutcome.ok ? undefined : "Markets unavailable."}
			/>

			<section>
				<div className="sec-hd">
					<h3>Watchlist</h3>
					<span className="end">
						<Link className="btn sm ghost" href="/watchlist">
							Open watchlist
						</Link>
					</span>
				</div>
				<div className="card">
					{watchRows.length === 0 ? (
						<div className="note">
							{marketsOutcome.ok ? "No market rows reported." : "Markets unavailable."}
						</div>
					) : (
						<div className="tw">
							<table className="tbl" aria-label="Watchlist">
								<thead>
									<tr>
										<th>Asset</th>
										<th className="num">Price</th>
										<th className="num">1h</th>
										<th className="num">24h</th>
										<th className="num">Liquidity</th>
										<th className="num">BSR</th>
									</tr>
								</thead>
								<tbody>
									{watchRows.map((row) => (
										<tr key={`${row.chain}:${row.pair_address}`}>
											<td>
												<Link className="asset" href={`/tokens/${row.chain}/${row.base_token}`}>
													<TokenAvatar size="sm">{initials(row.symbol)}</TokenAvatar>
													<span>
														<span className="strong">{row.symbol}</span>
														<span className="sub" style={{ display: "block" }}>
															{row.name} · {labelFor(row.chain)}
														</span>
													</span>
												</Link>
											</td>
											<td className="num mono">{formatUsdPrice(row.price_usd)}</td>
											<td className="num mono">
												<ChangeCell value={row.price_change_h1} />
											</td>
											<td className="num mono">
												<ChangeCell value={row.price_change_h24} />
											</td>
											<td className="num mono">
												{row.liquidity_usd ? (
													<span className="chg">{compactUsd(row.liquidity_usd)}</span>
												) : (
													unknown("No pool liquidity reported")
												)}
											</td>
											<td className="num mono">
												{unknown("Buy and sell counts are not reported for this market")}
											</td>
										</tr>
									))}
								</tbody>
							</table>
						</div>
					)}
				</div>
			</section>
		</>
	);
}
