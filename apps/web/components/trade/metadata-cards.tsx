// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The board's Market and Safety cards beside the Trade chart (design/brand/app.html
// #tmarket / #tsafe). Market is the metadata read's market, liquidity and holder facts;
// Safety is the seven served checks with pass, fail or unknown, and the tax pair.
// Every row names its source and age on hover; unknown is an em dash or an unknown
// badge with the reason, never a pass.

import { Icon } from "@/components/brand/icon";
import type { MetadataCheck, MetadataMetric, TokenMetadata } from "@/lib/api";
import {
	ageLabel,
	ageLabelSpaced,
	formatAmountCompact,
	formatUsdCompact,
	sourceLabel,
} from "@/lib/live-format";

const CHECK_LABELS: Record<string, string> = {
	mint_revoked: "Mint revoked",
	freeze_revoked: "Freeze revoked",
	lp_burned_or_locked: "LP burned",
	top_10_under_30: "Top 10 under 30%",
	dev_under_5: "Dev under 5%",
	sells_work: "Sells work",
	buy_sell_tax: "Taxes buy / sell",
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

/** The board's change arrow (app.html arrow()): a coloured ▲/▼ with the move to one decimal. */
function changeArrow(metric: MetadataMetric | undefined): React.ReactNode {
	const value = text(metric);
	if (value === null) return null;
	const number = Number(value);
	if (!Number.isFinite(number)) return null;
	return (
		<i className={number >= 0 ? "up" : "down"}>
			{number >= 0 ? "▲" : "▼"} {Math.abs(number).toFixed(1)}%
		</i>
	);
}

/**
 * The board's holders change (app.html holdH): a coloured signed move over 1h.
 * The served metric is a percent (TokenMetadata has no absolute delta), so the
 * pill carries the signed percent the source actually reported.
 */
function holderChange(metric: MetadataMetric | undefined): React.ReactNode {
	const value = text(metric);
	if (value === null) return null;
	const number = Number(value);
	if (!Number.isFinite(number)) return null;
	return (
		<i className={number >= 0 ? "up" : "down"}>
			{number >= 0 ? "+" : "−"}
			{Math.abs(number).toFixed(1)}% 1h
		</i>
	);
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
			<span>{label}</span>
			<b className="v mono" title={unknown ? (reason ?? "No value reported") : provenance(metric, now)}>
				{unknown ? "—" : value}
			</b>
		</div>
	);
}

/** The board's value copy: a pass reads as the board writes it, a miss keeps the served evidence. */
function checkValue(name: string, check: MetadataCheck, now: number, detail?: string): string {
	const served = check.value === null || check.value === "" ? null : String(check.value);
	if (check.status === "unknown") return "unknown";
	if (check.status === "pass") {
		switch (name) {
			case "mint_revoked":
			case "freeze_revoked":
				return "Yes";
			case "lp_burned_or_locked":
				return detail ?? served ?? "Yes";
			case "sells_work":
				return check.observed_at
					? `Sim sell passed ${ageLabelSpaced(check.observed_at, now)} ago`
					: "Sim sell passed";
			case "buy_sell_tax":
				return detail ?? served ?? "Yes";
		}
	}
	if (served === null) return check.status === "fail" ? "No" : "unknown";
	if ((name === "top_10_under_30" || name === "dev_under_5") && !served.endsWith("%")) {
		return `${served}%`;
	}
	return served;
}

function CheckRow({
	name,
	check,
	now,
	detail,
}: {
	name: string;
	check: MetadataCheck;
	now: number;
	detail?: string;
}) {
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
				{checkValue(name, check, now, detail)}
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
	// The board's LP chip (app.html lpH): a green burned/locked badge, amber unlocked.
	const lockDuration = humanAge(text(liquidity?.lp_lock_duration_seconds ?? undefined));
	const lpBadge =
		lpState === null ? null : lpState === "burned" ? (
			<span className="badge green">LP burned {lpBurned ?? "?"}%</span>
		) : lpState === "locked" ? (
			<span className="badge green">
				Locked {lpLocked ?? "?"}%{lockDuration ? ` · ${lockDuration}` : ""}
			</span>
		) : (
			<span className="badge amber">Unlocked</span>
		);
	const checks = Object.values(safety?.checks ?? {});
	const passed = checks.filter((check) => check.status === "pass").length;
	const safetyTone =
		checks.length > 0 && passed === checks.length
			? "green"
			: passed * 2 >= checks.length && checks.length > 0
				? "amber"
				: "red";
	const lpDetail =
		lpState === "burned" && lpBurned !== null
			? `${lpBurned}%`
			: lpState === "locked" && lpLocked !== null
				? `${lpLocked}%`
				: undefined;
	const buyTax = text(safety?.buy_tax_pct);
	const sellTax = text(safety?.sell_tax_pct);
	const taxDetail = buyTax !== null && sellTax !== null ? `${buyTax}% / ${sellTax}%` : undefined;
	const detailFor = (name: string) =>
		name === "lp_burned_or_locked" ? lpDetail : name === "buy_sell_tax" ? taxDetail : undefined;

	return (
		<div className="grid cols-2 mb-12">
			<div className="card flush-card" aria-label="Market metadata">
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
							usd(market?.liquidity_usd) === null ? null : (
								<span className="chg">
									{usd(market?.liquidity_usd)}
									{changeArrow(market?.liquidity_change_pct)}
								</span>
							)
						}
						reason="No pool liquidity reported"
						metric={market?.liquidity_usd}
						now={now}
					/>
					<Row label="LP" value={lpBadge} reason="No single pool to read a lock from" metric={liquidity?.state} now={now} />
					<Row
						label="Holders"
						value={
							count(holders?.count) === null ? null : (
								<span className="chg">
									{formatAmountCompact(text(holders?.count))}
									{holderChange(holders?.change_h1_pct)}
								</span>
							)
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
			<div className="card flush-card" aria-label="Safety metadata">
				<div className="card-hd">
					<h3>Safety</h3>
					<span className="end">
						{metadata ? (
							<span className={`badge ${safetyTone}`} title={provenance(safety?.buy_tax_pct, now)}>
								{passed} of {checks.length}
							</span>
						) : (
							<span className="badge red">{error?.code ?? "SAFETY_METADATA_UNKNOWN"}</span>
						)}
					</span>
				</div>
				{metadata ? (
					<div className="checks">
						{Object.entries(safety?.checks ?? {}).map(([name, check]) => (
							<CheckRow
								key={name}
								name={name}
								check={check}
								now={now}
								detail={detailFor(name)}
							/>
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
