// SPDX-License-Identifier: AGPL-3.0-or-later
// One renderer per metadata value, shared by the Launches, Trending and Watchlist
// columns and the Trade strip. Each cell prints the value or an em dash, and always
// carries the source and observation age in its title. A check count is a badge with
// its unknown count named, never a silent pass.

import type { MetadataMetric, TokenMetadata } from "@/lib/api";
import { ageLabel, formatUsdCompact, sourceLabel } from "@/lib/live-format";

export type MetricFormat = "usd" | "count" | "percent" | "ratio" | "text" | "price";

export function metricText(metric: MetadataMetric | undefined): string | null {
	if (!metric || !metric.known || metric.value === null) return null;
	return String(metric.value);
}

export function formatMetric(
	metric: MetadataMetric | undefined,
	format: MetricFormat,
): string | null {
	const value = metricText(metric);
	if (value === null) return null;
	const number = Number(value);
	if (format === "text") return value;
	if (!Number.isFinite(number)) return value;
	switch (format) {
		case "usd":
			return formatUsdCompact(value);
		case "count":
			return number.toLocaleString("en-US");
		case "percent":
			return `${number > 0 ? "+" : ""}${number.toFixed(2)}%`;
		case "ratio":
			return number.toFixed(2);
		case "price":
			return `$${value}`;
	}
}

export function provenance(metric: MetadataMetric | undefined, now: number): string {
	if (!metric?.source) return "no source answered";
	return `${sourceLabel(metric.source.name)} · ${ageLabel(metric.observed_at, now)} ago`;
}

/** A value with its source and age in the title; unknown is an em dash with a reason. */
export function MetadataCell({
	metric,
	format,
	reason,
	now,
}: {
	metric: MetadataMetric | undefined;
	format: MetricFormat;
	reason: string;
	now: number;
}) {
	const value = formatMetric(metric, format);
	if (value === null) {
		return (
			<span className="muted mono" title={reason}>
				—
			</span>
		);
	}
	const tone =
		format === "percent" && Number(metric?.value) !== 0
			? Number(metric?.value) > 0
				? "up"
				: "down"
			: undefined;
	return (
		<span className={`mono ${tone ?? ""}`} title={provenance(metric, now)}>
			{value}
		</span>
	);
}

/**
 * The board's liquidity change beside a liquidity value (design/brand/app.html
 * `arrow`): a triangle and the change to one decimal. Unknown is null, never an
 * arrow alone. One helper for the market tables and the position tiles, so both
 * read `market.liquidity_change_pct` alike.
 */
export function liquidityChangeText(
	metric: MetadataMetric | undefined,
): { text: string; up: boolean } | null {
	const value = metricText(metric);
	if (value === null) return null;
	const number = Number(value);
	if (!Number.isFinite(number)) return null;
	const up = number >= 0;
	return { text: `${up ? "▲" : "▼"} ${Math.abs(number).toFixed(1)}%`, up };
}

/** `liquidityChangeText` as a cell's inline span, with the metric's source and age. */
export function LiquidityChange({
	metric,
	now,
}: {
	metric: MetadataMetric | undefined;
	now: number;
}) {
	const change = liquidityChangeText(metric);
	if (change === null) return null;
	return (
		<span className={change.up ? "up" : "down"} title={`Liquidity change · ${provenance(metric, now)}`}>
			{change.text}
		</span>
	);
}

/** The board's checks badge: passed of seven, with unknowns and a source in the title. */
export function ChecksCell({
	metadata,
	now,
}: {
	metadata: TokenMetadata | undefined;
	now: number;
}) {
	if (!metadata) {
		return (
			<span className="badge warn" title="No metadata read answered">
				unknown
			</span>
		);
	}
	const checks = Object.values(metadata.safety.checks);
	if (checks.length === 0) {
		return (
			<span className="badge warn" title="The source returned no checks">
				unknown
			</span>
		);
	}
	const passed = checks.filter((check) => check.status === "pass").length;
	const unknown = checks.filter((check) => check.status === "unknown").length;
	const tone = passed === checks.length ? "green" : passed >= 5 ? "amber" : "red";
	const firstUnknown = checks.find((check) => check.status === "unknown");
	const title = `${passed} of ${checks.length}${unknown ? ` · ${unknown} unknown` : ""} · ${
		firstUnknown?.reason ??
		(firstUnknown?.observed_at ? ageLabel(firstUnknown.observed_at, now) + " ago" : "no reason reported")
	}`;
	return (
		<span className={`badge ${tone}`} title={title}>
			{passed} of {checks.length}
			{unknown ? ` · ${unknown} unknown` : ""}
		</span>
	);
}
