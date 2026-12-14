// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

// The board's Trade activity strip (design/brand/app.html #mstrip): four window tabs,
// each with its own change, then txns, volume, makers and BSR for the chosen window.
// Every value comes from the served metadata read; an unknown stays an em dash with its
// reason and the source's age on hover, never a zero.

import { useState } from "react";

import { SectionCustomize, useSectionFields } from "@/components/section-customize";
import type { MetadataMetric, TokenMetadata } from "@/lib/api";
import { ageLabel, formatUsdCompact, sourceLabel } from "@/lib/live-format";
import styles from "./trade.module.css";

const WINDOWS = ["5m", "1h", "6h", "24h"] as const;
type WindowId = (typeof WINDOWS)[number];

function known(metric: MetadataMetric | undefined): string | null {
	if (!metric || !metric.known || metric.value === null) return null;
	return String(metric.value);
}

function count(metric: MetadataMetric | undefined): number | null {
	const text = known(metric);
	if (text === null) return null;
	const value = Number(text);
	return Number.isFinite(value) ? value : null;
}

function sourceAge(metric: MetadataMetric | undefined, now: number): string {
	if (!metric?.source) return "no source answered";
	return `${sourceLabel(metric.source.name)} · ${ageLabel(metric.observed_at, now)} ago`;
}

function SplitBar({ first, second }: { first: number | null; second: number | null }) {
	if (first === null || second === null || first + second <= 0) return null;
	return (
		<div className={styles.splitBar} aria-hidden="true">
			<i style={{ flex: first }} />
			<i style={{ flex: second }} />
		</div>
	);
}

function Legend({ first, second }: { first: string | null; second: string | null }) {
	return (
		<span className={styles.legend}>
			<span className="up">{first ?? "—"}</span>
			<span className="down">{second ?? "—"}</span>
		</span>
	);
}

function Change({ value }: { value: string | null }) {
	if (value === null) {
		return <span className="muted">—</span>;
	}
	const number = Number(value);
	const tone = !Number.isFinite(number) ? "muted" : number >= 0 ? "up" : "down";
	return (
		<span className={tone}>
			{Number.isFinite(number) && number > 0 ? "+" : ""}
			{Number.isFinite(number) ? number.toFixed(2) : value}%
		</span>
	);
}

export function ActivityStrip({
	metadata,
	error,
	now,
}: {
	metadata: TokenMetadata | null;
	error: { code: string; message: string } | null;
	now: number;
}) {
	const [window, setWindow] = useState<WindowId>("1h");
	const { fields, toggle, reset } = useSectionFields("strip");
	const facts = metadata?.windows[window];
	const suppressed = metadata?.degraded.includes(`WINDOW_EXCEEDS_PAIR_AGE:${window}`) ?? false;
	const unavailable = suppressed || !facts;

	const buys = count(facts?.buys);
	const sells = count(facts?.sells);
	const buyVolume = count(facts?.buy_volume_usd);
	const sellVolume = count(facts?.sell_volume_usd);
	const buyingMakers = count(facts?.buying_makers);
	const sellingMakers = count(facts?.selling_makers);

	const reason = error
		? `${error.code}: ${error.message}`
		: suppressed
			? "The pair is younger than this window."
			: "The source answered without this window.";

	return (
		<section className="mstrip mb-12" aria-label="Activity metadata" data-testid="activity-strip">
			<div className="row" style={{ alignItems: "center", gap: 8, marginBottom: 10 }}>
				<span className="label">Activity</span>
				<span className="end" style={{ marginLeft: "auto" }}>
					<SectionCustomize
						section="strip"
						fields={fields}
						onToggle={toggle}
						onReset={reset}
					/>
				</span>
			</div>
			<div className="wins" role="tablist" aria-label="Activity windows">
				{WINDOWS.map((id) => {
					const change = known(metadata?.windows[id]?.price_change_pct);
					return (
						<button
							key={id}
							type="button"
							role="tab"
							aria-selected={id === window}
							className={id === window ? "on" : ""}
							onClick={() => setWindow(id)}
						>
							{id}
							<b className={change === null ? "unk" : Number(change) >= 0 ? "up" : "down"}>
								{change === null ? "—" : <Change value={change} />}
							</b>
						</button>
					);
				})}
			</div>
			{unavailable ? (
				<div className={styles.stripUnknown}>
					<span className="unk" title={reason}>
						—
					</span>{" "}
					{reason}
				</div>
			) : (
				<div className="cells">
					{fields.has("txns") ? (
						<div className="mcell">
							<span>Txns</span>
							{/* The server serves buys and sells, not their total, so the total
							    stays unknown rather than being summed in the browser. */}
							<b title={`no served txns total · buys ${buys ?? "unknown"} · sells ${sells ?? "unknown"} · ${sourceAge(facts?.buys, now)}`}>
								—
							</b>
							<SplitBar first={buys} second={sells} />
							<Legend first={buys === null ? null : `${buys} buys`} second={sells === null ? null : `${sells} sells`} />
						</div>
					) : null}
					{fields.has("vol") ? (
						<div className="mcell">
							<span>Volume</span>
							{/* As with Txns: no served total volume, so no browser sum. */}
							<b title={`no served total volume · buy ${buyVolume ?? "unknown"} · sell ${sellVolume ?? "unknown"} · ${sourceAge(facts?.buy_volume_usd, now)}`}>
								—
							</b>
							<SplitBar first={buyVolume} second={sellVolume} />
							<Legend
								first={buyVolume === null ? null : formatUsdCompact(String(buyVolume))}
								second={sellVolume === null ? null : formatUsdCompact(String(sellVolume))}
							/>
						</div>
					) : null}
					{fields.has("makers") ? (
						<div className="mcell">
							<span>Makers</span>
							{/* As with Txns: no served makers total, so no browser sum. */}
							<b title={`no served makers total · buyers ${buyingMakers ?? "unknown"} · sellers ${sellingMakers ?? "unknown"} · ${sourceAge(facts?.buying_makers, now)}`}>
								—
							</b>
							<SplitBar first={buyingMakers} second={sellingMakers} />
							<Legend
								first={buyingMakers === null ? null : `${buyingMakers} buyers`}
								second={sellingMakers === null ? null : `${sellingMakers} sellers`}
							/>
						</div>
					) : null}
					{fields.has("bsr") ? (
						<div className="mcell">
							<span>BSR · buys ÷ sells</span>
							<b
								className={(() => {
									const bsr = count(facts?.bsr);
									return bsr === null ? "unk" : bsr >= 1 ? "up" : "down";
								})()}
								title={sourceAge(facts?.bsr, now)}
							>
								{known(facts?.bsr) === null ? "—" : Number(known(facts?.bsr)).toFixed(2)}
							</b>
							<span className={styles.stripSource}>{sourceAge(facts?.bsr, now)}</span>
						</div>
					) : null}
				</div>
			)}
		</section>
	);
}
