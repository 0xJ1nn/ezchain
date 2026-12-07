// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The board's Market and Safety cards beside the Trade chart (design/brand/app.html
// #tmarket / #tsafe). Market is the metadata read's market, liquidity and holder facts;
// Safety is the seven served checks with pass, fail or unknown, and the tax pair.
// Every row names its source and age on hover; unknown is an em dash or an unknown
// badge with the reason, never a pass.

import { Icon } from "@/components/brand/icon";
import type { MetadataCheck, MetadataMetric, TokenMetadata } from "@/lib/api";
import { ageLabel, formatUsdCompact, sourceLabel } from "@/lib/live-format";

const CHECK_LABELS: Record<string, string> = {
	mint_revoked: "Mint revoked",
	freeze_revoked: "Freeze revoked",
	lp_burned_or_locked: "LP burned or locked",
	top_10_under_30: "Top 10 under 30%",
	dev_under_5: "Dev under 5%",
	sells_work: "Sells work",
	buy_sell_tax: "Taxes",
};

function text(metric: MetadataMetric | undefined): string | null {
	if (!metric || !metric.known || metric.value === null) return null;
	return String(metric.value);
}

function humanAge(seconds: string | null): string | null {
	if (seconds === null) return null;
	const value = Number(seconds);
	if (!Number.isFinite(value) || value < 0) return null;
	if (value < 60) return `${Math.floor(value)}s`;
	if (value < 3600) return `${Math.floor(value / 60)}m`;
	if (value < 86_400) return `${Math.floor(value / 3600)}h`;
	return `${Math.floor(value / 86_400)}d`;
}

function percent(metric: MetadataMetric | undefined, digits = 2): string | null {
	const value = text(metric);
	if (value === null) return null;
	const number = Number(value);
	if (!Number.isFinite(number)) return value;
	return `${number > 0 ? "+" : ""}${number.toFixed(digits)}%`;
}

function usd(metric: MetadataMetric | undefined): string | null {
	const value = text(metric);
	return value === null ? null : formatUsdCompact(value);
}

function count(metric: MetadataMetric | undefined): string | null {
	const value = text(metric);
	if (value === null) return null;
	const number = Number(value);
	return Number.isFinite(number) ? number.toLocaleString("en-US") : value;
}

function provenance(metric: MetadataMetric | undefined, now: number): string {
	if (!metric?.source) return "no source answered";
	return `${sourceLabel(metric.source.name)} · ${ageLabel(metric.observed_at, now)} ago`;
}

function Row({
	label,
	value,
	reason,
	now,
	metric,
}: {
	label: string;
	value: React.ReactNode;
	reason?: string;
	now: number;
	metric?: MetadataMetric;
}) {
	const unknown = value === null || value === undefined || value === "";
	return (
		<div className="kv" data-testid="metadata-row" data-field={label}>
			<span className="label">{label}</span>
			<span className="v mono" title={unknown ? (reason ?? "No value reported") : provenance(metric, now)}>
				{unknown ? "—" : value}
			</span>
		</div>
	);
}

function CheckRow({ name, check, now }: { name: string; check: MetadataCheck; now: number }) {
	const status = check.status;
	return (
		<div className="ck" data-testid="metadata-check" data-check={name} data-status={status}>
			<span className={status === "pass" ? "ok" : status === "fail" ? "bad" : "unk"}>
				<Icon
					name={
						status === "pass" ? "checkmark" : status === "fail" ? "close" : "information-circle"
					}
					size={16}
				/>
			</span>
			<span>{CHECK_LABELS[name] ?? name.replaceAll("_", " ")}</span>
			<b
				className={status === "pass" ? "ok" : status === "fail" ? "bad" : "unk"}
				title={
					status === "unknown"
						? (check.reason ?? "The source did not answer this check")
						: `${status} · ${check.observed_at ? `${ageLabel(check.observed_at, now)} ago` : "no observation time"}`
				}
			>
				{check.value === null || check.value === "" ? (status === "unknown" ? "unknown" : "—") : String(check.value)}
			</b>
		</div>
	);
}

export function MetadataCards({
	metadata,
	error,
	now,
}: {
	metadata: TokenMetadata | null;
	error: { code: string; message: string } | null;
	now: number;
}) {
	const market = metadata?.market;
	const liquidity = metadata?.liquidity;
	const holders = metadata?.holders;
	const safety = metadata?.safety;
	const lpState = text(liquidity?.state);
	const lpBurned = text(liquidity?.lp_burned_pct);
	const lpLocked = text(liquidity?.lp_locked_pct);
	const lp =
		lpState === null
			? null
			: lpState === "burned"
				? `burned ${lpBurned ?? "?"}%`
				: lpState === "locked"
					? `locked ${lpLocked ?? "?"}%`
					: "unlocked";

	return (
		<div className="grid cols-2 mb-12">
			<div className="card" aria-label="Market metadata">
				<div className="card-hd">
					<h3>Market</h3>
					<span className="end">
						{metadata ? (
							<span className="badge" title={provenance(market?.market_cap_usd, now)}>
								{sourceLabel(market?.market_cap_usd.source?.name)} · {ageLabel(market?.market_cap_usd.observed_at, now)}
							</span>
						) : (
							<span className="badge red">{error?.code ?? "MARKET_METADATA_UNKNOWN"}</span>
						)}
					</span>
				</div>
				<div className="kvgrid">
					<Row label="Market cap" value={usd(market?.market_cap_usd)} reason="No market cap reported" metric={market?.market_cap_usd} now={now} />
					<Row label="FDV" value={usd(market?.fdv_usd)} reason="No max supply reported" metric={market?.fdv_usd} now={now} />
					<Row
						label="Liquidity"
						value={
							usd(market?.liquidity_usd) === null
								? null
								: `${usd(market?.liquidity_usd)}${percent(market?.liquidity_change_pct) ? ` (${percent(market?.liquidity_change_pct)})` : ""}`
						}
						reason="No pool liquidity reported"
						metric={market?.liquidity_usd}
						now={now}
					/>
					<Row label="LP" value={lp} reason="No single pool to read a lock from" metric={liquidity?.state} now={now} />
					<Row
						label="Holders"
						value={
							count(holders?.count) === null
								? null
								: `${count(holders?.count)}${percent(holders?.change_h1_pct) ? ` (${percent(holders?.change_h1_pct)} 1h)` : ""}`
						}
						reason="Holders are not indexed for this token"
						metric={holders?.count}
						now={now}
					/>
					<Row label="Top 10" value={percent(holders?.top_10_pct, 1)} reason="Not counted for this token" metric={holders?.top_10_pct} now={now} />
					<Row label="Dev holds" value={percent(holders?.dev_holdings_pct, 1)} reason="No dev wallet reported" metric={holders?.dev_holdings_pct} now={now} />
					<Row label="Pair age" value={humanAge(text(metadata?.pair_age_seconds ?? undefined))} reason="The pair's birth is not known" metric={metadata?.pair_age_seconds} now={now} />
				</div>
			</div>
			<div className="card" aria-label="Safety metadata">
				<div className="card-hd">
					<h3>Safety</h3>
					<span className="end">
						{metadata ? (
							<span className="badge" title={provenance(safety?.buy_tax_pct, now)}>
								{Object.values(safety?.checks ?? {}).filter((check) => check.status === "pass").length} of 7
							</span>
						) : (
							<span className="badge red">{error?.code ?? "SAFETY_METADATA_UNKNOWN"}</span>
						)}
					</span>
				</div>
				{metadata ? (
					<div className="checks">
						{Object.entries(safety?.checks ?? {}).map(([name, check]) => (
							<CheckRow key={name} name={name} check={check} now={now} />
						))}
					</div>
				) : (
					<div className="checks">
						<div className="ck">
							<span className="unk">
								<Icon name="information-circle" size={16} />
							</span>
							<span>No safety checks were returned.</span>
							<b className="unk" title={error?.message ?? "The metadata read failed"}>
								unknown
							</b>
						</div>
					</div>
				)}
			</div>
		</div>
	);
}
