// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import type { ReactNode } from "react";
import {
	formatMetric,
	liquidityChangeText,
	provenance,
	type MetricFormat,
} from "@/components/metadata-cells";
import { Coin, tokenColor } from "@/components/coin";
import { SectionCustomize, useSectionFields } from "@/components/section-customize";
import { Badge } from "@/components/ui";
import { WatchlistToggle } from "@/components/watchlist-toggle";
import { CandleSparkline } from "@/components/token-chart";
import { PositionTile } from "@ezchain/ui";
import { SharePnlButton, type PnlCardData } from "@/components/brand/pnl-card";
import { ValueProvenance } from "@/components/value-provenance";
import type { MetadataMetric } from "@/lib/api";
import type { CandleLoad } from "@/lib/candle-view";
import type { PaperPosition } from "@/lib/paper-api";
import { positionToTile } from "@/lib/position-tile-view";
import type { ProtectionArm, ProtectionProfile } from "@/lib/protection-api";
import { metadataKey, useTokenMetadata } from "@/lib/use-token-metadata";
import {
	POSITION_VIEWS,
	money,
	positionHref,
	positionKey,
	markAge,
	quantity,
	positionsHref,
	type PositionQuery,
	type PositionView,
} from "@/lib/position-view";
import styles from "./position-views.module.css";

function initials(symbol: string): string {
	return symbol.replace(/[^A-Za-z0-9]/g, "").slice(0, 2).toUpperCase() || "?";
}

function TokenCell({ position, query }: { position: PaperPosition; query: PositionQuery }) {
	return (
		<Link className={styles.tokenLink} href={positionHref(position, query)}>
			<span className="token sm" aria-hidden="true">
				{initials(position.symbol)}
			</span>
			<span>
				<span className="strong">{position.symbol}</span>
				<span className={styles.tokenAddress} title={position.token_address}>
					{position.token_address.slice(0, 6)}…{position.token_address.slice(-4)}
				</span>
			</span>
		</Link>
	);
}

function SourceBadge({ position }: { position: PaperPosition }) {
	const age = markAge(position);
	const observed = position.source ? Date.parse(position.source.observed_at) : Number.NaN;
	const stamp = Number.isNaN(observed)
		? null
		: new Date(observed).toISOString().replace("T", " ").slice(0, 16);
	return (
		<span className={styles.sourceCell}>
			<ValueProvenance
				mode={position.mode}
				source={position.source?.name}
				age={age.unknown ? null : age.label}
				status={position.mark_status}
				reason={position.mark_usd === null ? "POSITION_MARK_UNKNOWN" : null}
			/>
			{stamp && (
				<span className={styles.sourceStamp} title={position.source?.observed_at}>
					{stamp}Z
				</span>
			)}
		</span>
	);
}

export function PositionViewSwitcher({
	view,
	query,
}: {
	view: PositionView;
	query: PositionQuery;
}) {
	return (
		<nav className={styles.switcher} aria-label="Position view">
			{POSITION_VIEWS.map((option) => (
				<Link
					key={option.value}
					className={`${styles.switchLink}${option.value === view ? ` ${styles.switchActive}` : ""}`}
					href={positionsHref({ ...query, view: option.value })}
					aria-current={option.value === view ? "page" : undefined}
				>
					{option.label}
				</Link>
			))}
		</nav>
	);
}

export function PositionList({
	positions,
	query,
}: {
	positions: PaperPosition[];
	query: PositionQuery;
}) {
	return (
		<div
			className="table-wrap"
			tabIndex={0}
			role="region"
			aria-label="Server positions table"
		>
			<table className="table" data-view="list">
				<caption className="sr-only">Server positions</caption>
				<thead>
					<tr>
						<th scope="col">Token</th>
						<th scope="col" className="col-hide-sm">
							Chain
						</th>
						<th scope="col" className="num">
							Quantity
						</th>
						<th scope="col" className="num col-hide-sm">
							Avg cost
						</th>
						<th scope="col" className="num">
							Mark
						</th>
						<th scope="col" className="num col-hide-sm">
							Value
						</th>
						<th scope="col" className="num">
							Unrealized
						</th>
						<th scope="col" className="num col-hide-sm">
							Realized
						</th>
						<th scope="col">Source · age</th>
						<th scope="col">Mode</th>
						<th scope="col">Open</th>
					</tr>
				</thead>
				<tbody>
					{positions.map((position) => {
						const age = markAge(position);
						return (
							<tr
								key={positionKey(position)}
								data-position={positionKey(position)}
								className={age.stale ? styles.staleRow : undefined}
							>
								<td>
									<div className="row" style={{ gap: 6 }}>
										<TokenCell position={position} query={query} />
										<WatchlistToggle
											chain={position.chain}
											baseToken={position.token_address}
											symbol={position.symbol}
										/>
									</div>
								</td>
								<td className="col-hide-sm">{position.chain}</td>
								<td className="num mono">{quantity(position.quantity)}</td>
								<td className="num mono col-hide-sm">{money(position.avg_cost_usd)}</td>
								<td className={`num ${styles.monoCell}`}>
									{position.mark_usd === null ? (
										<span className={styles.unknown}>—</span>
									) : (
										money(position.mark_usd)
									)}
								</td>
								<td className="num mono col-hide-sm">{money(position.market_value_usd)}</td>
								<td
									className={`num ${styles.monoCell}${
										position.unrealized_usd && Number(position.unrealized_usd) < 0
											? " err"
											: ""
									}`}
								>
									{position.unrealized_usd === null ? (
										<span className={styles.unknown}>—</span>
									) : (
										money(position.unrealized_usd, true)
									)}
								</td>
								<td className="num mono col-hide-sm">
									{money(position.realized_usd, true)}
								</td>
								<td>
									<SourceBadge position={position} />
								</td>
								<td>
									<Badge tone="ghost">{position.mode}</Badge>
								</td>
								<td>
									<Link
										className={styles.openLink}
										href={positionHref(position, query)}
										aria-label={`Open ${position.symbol} position`}
									>
										Open
									</Link>
								</td>
							</tr>
						);
					})}
				</tbody>
			</table>
		</div>
	);
}

function Fact({
	label,
	value,
	tone,
}: {
	label: string;
	value: ReactNode;
	tone?: "err" | "warn";
}) {
	return (
		<div className={styles.fact}>
			<dt>{label}</dt>
			<dd className={`mono${tone ? ` ${tone}` : ""}`}>{value}</dd>
		</div>
	);
}

/** The share card for one server position: money values only, never its address. */
export function positionShareCard(position: PaperPosition): PnlCardData {
	return {
		symbol: position.symbol,
		chain: position.chain,
		name: position.name ?? null,
		pnlUsd: position.unrealized_usd,
		pnlPct: position.unrealized_pct ?? null,
		kind: "position",
		mode: position.mode,
	};
}

/**
 * The signature 9-zone tile, rendered from server rows.
 *
 * `positionToTile` projects a server `PositionView` into the one `PositionTileView` model
 * the gallery and the dashboard already share. A zone the API does not return (chart,
 * ladder, hold budget) stays explicitly empty in that model, so this view cannot invent
 * one. `data-position` keeps the same stable key the list and grid views carry, which is
 * what lets a test read the same rows out of every view.
 */
export function PositionTiles({
	positions,
	protection = [],
	profiles = [],
}: {
	positions: PaperPosition[];
	protection?: ProtectionArm[];
	profiles?: ProtectionProfile[];
}) {
	// The board's tiles frame has its own Customize (app.html FIELDS.tiles): the four
	// market cells below each tile are optional, and the choice is per section.
	const fieldState = useSectionFields("tiles");
	const metadataState = useTokenMetadata(
		positions.map((position) => ({ chain: position.chain, address: position.token_address })),
	);
	return (
		<>
			<div className="row mb-8" style={{ justifyContent: "flex-end" }}>
				<SectionCustomize
					section="tiles"
					fields={fieldState.fields}
					onToggle={fieldState.toggle}
					onReset={fieldState.reset}
				/>
			</div>
			<div className="grid cols-3 tiles" data-view="tile">
				{positions.map((position) => {
					const tile = positionToTile(position, protection, profiles);
					const metadata = metadataState.metadata.get(
						metadataKey(position.chain, position.token_address),
					);
					const error = metadataState.errors.get(
						metadataKey(position.chain, position.token_address),
					);
					// The board's four tile cells, each an em dash with the reason when the
					// source did not answer. Unknown is never zero. A known value carries
					// its metric's source and age as the cell's title (main's
					// TileMarketCell), not a line under it; the Liquidity cell also
					// carries its change as its sub. While neither an answer nor an
					// error has arrived the cell reads "reading", never a reason for a
					// miss that has not happened yet.
					const now = Date.now();
					const reading = !metadata && !error;
					const cells = [
						{
							key: "liq",
							k: "Liquidity",
							metric: metadata?.market.liquidity_usd,
							format: "usd" as MetricFormat,
							reason: "No pool liquidity reported",
						},
						{
							key: "c5",
							k: "5m",
							metric: metadata?.windows["5m"]?.price_change_pct,
							format: "percent" as MetricFormat,
							reason: "Pair younger than 5m",
						},
						{
							key: "bsr",
							k: "BSR",
							metric: metadata?.windows["24h"]?.bsr,
							format: "ratio" as MetricFormat,
							reason: "Not enough trades in this window",
						},
						{
							key: "hold",
							k: "Holders",
							metric: metadata?.holders.count,
							format: "count" as MetricFormat,
							reason: "Holders are not indexed for this token",
						},
					]
						.filter((cell) => fieldState.fields.has(cell.key))
						.map((cell) => {
							const v = formatMetric(cell.metric, cell.format);
							if (v !== null) {
								const change =
									cell.key === "liq"
										? liquidityChangeText(metadata?.market.liquidity_change_pct)
										: null;
								return {
									k: cell.k,
									v,
									src: provenance(cell.metric as MetadataMetric, now),
									...(change
										? { sub: change.text, subTone: change.up ? ("ok" as const) : ("err" as const) }
										: {}),
								};
							}
							// The board prints an unknown cell's em dash in --text-3 (.unk), not in
							// the value colour, so a missing number never reads as a value.
							return {
								k: cell.k,
								v: "—",
								vTone: "muted" as const,
								src: reading ? "reading…" : (error ?? cell.reason),
							};
						});
					return (
						<div key={positionKey(position)} data-position={positionKey(position)}>
							<PositionTile
								position={{ ...tile, market: cells }}
								coin={
									<Coin
										symbol={position.symbol}
										chain={position.chain}
										color={tokenColor(position.symbol)}
									/>
								}
								share={<SharePnlButton data={positionShareCard(position)} />}
							/>
						</div>
					);
				})}
			</div>
		</>
	);
}

export function PositionGrid({
	positions,
	query,
}: {
	positions: PaperPosition[];
	query: PositionQuery;
}) {
	return (
		<div className={styles.cardGrid} data-view="grid">
			{positions.map((position) => {
				const age = markAge(position);
				const unknown = position.mark_usd === null;
				return (
					<article
						className={`${styles.card}${age.stale ? ` ${styles.cardStale}` : ""}`}
						key={positionKey(position)}
						data-position={positionKey(position)}
					>
						<header className={styles.cardHead}>
							<div className={styles.tokenLink}>
								<span className="token sm" aria-hidden="true">
									{initials(position.symbol)}
								</span>
								<span>
									<span className={styles.cardSymbol}>{position.symbol}</span>
									<span className={styles.tokenAddress}>{position.chain}</span>
								</span>
							</div>
							<Badge tone={unknown || age.stale ? "warn" : "ghost"}>
								{unknown ? "unknown mark" : age.stale ? "stale" : "fresh"}
							</Badge>
						</header>

						<div className={styles.cardMark}>
							<span className={`mono ${unknown ? styles.unknown : ""}`}>
								{unknown ? "—" : money(position.mark_usd)}
							</span>
							<span className="small muted">mark</span>
						</div>

						<dl className={styles.cardFacts}>
							<Fact label="Quantity" value={quantity(position.quantity)} />
							<Fact
								label="Value"
								value={money(position.market_value_usd)}
								tone={position.market_value_usd === null ? "warn" : undefined}
							/>
							<Fact
								label="Unrealized"
								value={position.unrealized_usd === null ? "—" : money(position.unrealized_usd, true)}
								tone={
									position.unrealized_usd === null
										? "warn"
										: Number(position.unrealized_usd) < 0
											? "err"
											: undefined
								}
							/>
							<Fact label="Avg cost" value={money(position.avg_cost_usd)} />
						</dl>

						<div className={styles.cardSource}>
							<SourceBadge position={position} />
						</div>

						<footer className={styles.cardFoot}>
							<span className="small muted">
								{position.mode} · {position.chain}
							</span>
							<Link className={styles.openLink} href={positionHref(position, query)}>
								Open position →
							</Link>
						</footer>
					</article>
				);
			})}
		</div>
	);
}

export function PositionDetailed({
	positions,
	query,
	candles,
	timeframe,
}: {
	positions: PaperPosition[];
	query: PositionQuery;
	candles: Record<string, CandleLoad>;
	timeframe: string;
}) {
	return (
		<div className={styles.detailedList} data-view="detailed">
			{positions.map((position) => {
				const age = markAge(position);
				return (
					<article
						className={`${styles.detailedRow}${age.stale ? ` ${styles.cardStale}` : ""}`}
						key={positionKey(position)}
						data-position={positionKey(position)}
					>
						<header className={styles.detailedHead}>
							<div className={styles.tokenLink}>
								<span className="token sm" aria-hidden="true">
									{initials(position.symbol)}
								</span>
								<span>
									<span className={styles.cardSymbol}>{position.symbol}</span>
									<span className={styles.tokenAddress}>
										{position.chain} · {position.token_address.slice(0, 6)}…
										{position.token_address.slice(-4)}
									</span>
								</span>
							</div>
							<div className={styles.detailedHeadRight}>
								<ValueProvenance
									mode={position.mode}
									source={position.source?.name}
									age={age.unknown ? null : age.label}
									status={position.mark_status}
									reason={position.mark_usd === null ? "POSITION_MARK_UNKNOWN" : null}
								/>
								<Link className={styles.openLink} href={positionHref(position, query)}>
									Open full position →
								</Link>
							</div>
						</header>

						<div className={styles.detailedBody}>
							<div className={styles.sparkCell}>
								<span className="micro">Inline chart</span>
								{candles[positionKey(position)] ? (
									<CandleSparkline
										load={candles[positionKey(position)]}
										label={`${position.symbol} ${position.chain}`}
									/>
								) : (
									<span className={styles.miniEmpty}>— not requested</span>
								)}
								<span className="small muted">
									<ValueProvenance
										mode={position.mode}
										source={position.source?.name}
										age={age.unknown ? null : age.label}
										status={position.mark_status}
										reason={position.mark_usd === null ? "POSITION_MARK_UNKNOWN" : null}
									/>{" "}
									· closed {timeframe} bars · full chart on the position page
								</span>
							</div>

							<dl className={styles.detailFacts}>
								<Fact label="Quantity" value={quantity(position.quantity)} />
								<Fact label="Avg cost" value={money(position.avg_cost_usd)} />
								<Fact
									label="Mark"
									value={position.mark_usd === null ? "—" : money(position.mark_usd)}
									tone={position.mark_usd === null ? "warn" : undefined}
								/>
								<Fact
									label="Value"
									value={money(position.market_value_usd)}
									tone={position.market_value_usd === null ? "warn" : undefined}
								/>
								<Fact
									label="Unrealized"
									value={
										position.unrealized_usd === null
											? "—"
											: money(position.unrealized_usd, true)
									}
									tone={
										position.unrealized_usd === null
											? "warn"
											: Number(position.unrealized_usd) < 0
												? "err"
												: undefined
									}
								/>
								<Fact label="Realized" value={money(position.realized_usd, true)} />
							</dl>

							<div className={styles.protection}>
								<span className="micro">Protection</span>
								<div className="row">
									<Badge tone="ghost">unknown</Badge>
								</div>
								<p className="small muted">
									Protection status not reported by the positions API. No stop,
									take-profit or trailing rule is claimed as present or absent.
								</p>
							</div>
						</div>
					</article>
				);
			})}
		</div>
	);
}
