// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useState } from "react";
import { Badge } from "@/components/ui";
import type { MetadataWindow, Metric } from "@/lib/api";
import { ageLabel, sourceLabel } from "@/lib/live-format";

const WINDOWS = ["5m", "1h", "6h", "24h"] as const;

function number(metric: Metric | undefined): number | null {
	if (!metric || !metric.known || metric.value === null || typeof metric.value === "boolean") {
		return null;
	}
	const value = Number(metric.value);
	return Number.isFinite(value) ? value : null;
}

function count(value: number): string {
	if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
	if (value >= 1_000) return `${(value / 1_000).toFixed(1)}K`;
	return String(Math.round(value));
}

function usd(value: number): string {
	if (value >= 1_000_000) return `$${(value / 1_000_000).toFixed(2)}M`;
	if (value >= 1_000) return `$${(value / 1_000).toFixed(1)}K`;
	return `$${value.toFixed(2)}`;
}

function pct(value: number): string {
	return `${value >= 0 ? "+" : ""}${value.toFixed(1)}%`;
}

function stamp(metric: Metric | undefined): string {
	if (!metric) return "no source";
	return `${sourceLabel(metric.source?.name)} · ${ageLabel(metric.observed_at)}`;
}

function Split({ left, right }: { left: number | null; right: number | null }) {
	const total = (left ?? 0) + (right ?? 0);
	if (!total) return <div className="split" aria-hidden="true"><i style={{ flex: 1 }} /></div>;
	return (
		<div className="split" aria-hidden="true">
			<i style={{ flex: left ?? 0 }} />
			<i style={{ flex: right ?? 0 }} />
		</div>
	);
}

/**
 * The board's activity strip: one window selected, the buy/sell split of counts,
 * volume and makers, and the buy-to-sell ratio. Every cell is a served metric or
 * an em dash with its reason; a window the pair is too young for says so.
 */
export function ActivityStrip({
	windows,
	degraded,
	source,
	observedAt,
	mode,
}: {
	windows: Record<string, MetadataWindow>;
	/** Reasons the API recorded, such as a window longer than the pair's age. */
	degraded: string[];
	source: string | null;
	observedAt: string | null;
	mode: string;
}) {
	const [window, setWindow] = useState<(typeof WINDOWS)[number]>("1h");
	const current = windows[window];
	const suppressed = degraded.includes(`WINDOW_EXCEEDS_PAIR_AGE:${window}`);

	const buys = number(current?.buys);
	const sells = number(current?.sells);
	const buyVolume = number(current?.buy_volume_usd);
	const sellVolume = number(current?.sell_volume_usd);
	const buyers = number(current?.buying_makers);
	const sellers = number(current?.selling_makers);
	const bsr = number(current?.bsr);
	const change = number(current?.price_change_pct);

	const cell = (
		id: string,
		label: string,
		total: string | null,
		left: number | null,
		right: number | null,
		names: [string, string],
		metric: Metric | undefined,
		reason: string,
	) => (
		<div className="mcell" data-testid={`strip-${id}`}>
			{label}
			<b>{total ?? "—"}</b>
			{total === null ? (
				<span className="small muted">{reason}</span>
			) : (
				<>
					<Split left={left} right={right} />
					<span className="lr">
						<span className="up">{left === null ? "—" : count(left)} {names[0]}</span>
						<span className="down">{right === null ? "—" : count(right)} {names[1]}</span>
					</span>
					<span className="small muted">{stamp(metric)}</span>
				</>
			)}
		</div>
	);

	return (
		<section className="mstrip mb-12" aria-label="Activity metadata" data-testid="activity-strip">
			<div className="row" style={{ alignItems: "center", gap: 8 }}>
				<span className="label">Activity</span>
				<span className="row" style={{ marginLeft: "auto", gap: 8 }}>
					<span className="small muted">{source === null ? "no source" : `${source} · ${ageLabel(observedAt)}`}</span>
					<Badge tone="ghost">{mode}</Badge>
				</span>
			</div>
			<div className="wins" role="group" aria-label="Activity windows">
				{WINDOWS.map((id) => {
					const value = number(windows[id]?.price_change_pct);
					return (
						<button
							key={id}
							type="button"
							className={id === window ? "on" : undefined}
							aria-pressed={id === window}
							data-testid={`strip-window-${id}`}
							onClick={() => setWindow(id)}
						>
							{id}
							<b className={value === null ? "unk" : value >= 0 ? "up" : "down"}>
								{value === null ? "—" : pct(value)}
							</b>
						</button>
					);
				})}
			</div>
			<div className="cells">
				{suppressed ? (
					<div className="mcell" style={{ gridColumn: "1 / -1" }} data-testid="strip-suppressed">
						<span className="muted">The pair is younger than this window. No activity is invented for it.</span>
					</div>
				) : (
					<>
						{cell(
							"txns",
							"Txns",
							buys !== null && sells !== null ? count(buys + sells) : null,
							buys,
							sells,
							["buys", "sells"],
							current?.buys,
							"The API returned no transaction counts.",
						)}
						{cell(
							"volume",
							"Volume",
							buyVolume !== null && sellVolume !== null ? usd(buyVolume + sellVolume) : null,
							buyVolume,
							sellVolume,
							["bought", "sold"],
							current?.buy_volume_usd,
							"The API returned no volume for this window.",
						)}
						{cell(
							"makers",
							"Makers",
							buyers !== null && sellers !== null ? count(buyers + sellers) : null,
							buyers,
							sellers,
							["buyers", "sellers"],
							current?.buying_makers,
							"The API returned no maker counts.",
						)}
						<div className="mcell" data-testid="strip-bsr">
							BSR · buys ÷ sells
							<b className={bsr === null ? "unk" : bsr >= 1 ? "up" : "down"}>
								{bsr === null ? "—" : bsr.toFixed(2)}
							</b>
							<span className="small muted">
								{bsr === null ? "No buy/sell counts, so no ratio is claimed." : stamp(current?.bsr)}
							</span>
						</div>
					</>
				)}
			</div>
			{change !== null && (
				<span className="small muted" data-testid="strip-change">
					{window} change {pct(change)}
				</span>
			)}
		</section>
	);
}
