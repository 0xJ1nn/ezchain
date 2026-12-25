// SPDX-License-Identifier: AGPL-3.0-or-later
import { parseDecimal } from "@/lib/live-format";

/* The board's Home chart geometry (design/brand/app.html calls ezChart with h 200,
   volume/ath/legend off): a 76 px right axis, a 22 px time strip and an 8 px top pad. */
const CHART_W = 714;
const CHART_H = 200;
const CHART_AX = 76;
const CHART_BT = 22;
const CHART_T = 8;
const CHART_PH = CHART_H - CHART_BT - CHART_T;

/** The board's Home axis formatter: "$" plus the value in thousands, one decimal. */
function axisFormatter(value: number): string {
	return `$${(value / 1000).toFixed(1)}K`;
}

function dayLabel(iso: string): string {
	const date = new Date(iso);
	if (!Number.isFinite(date.getTime())) return "";
	return date.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

/**
 * Plots only points the caller supplied with a numeric value; a null point is skipped.
 * The shape is the board's area chart: evenly spaced gridlines with the price axis on the
 * right, short date ticks, the green fill and the last-value tag, all at the board's geometry.
 */
export function EquitySeriesChart({ points }: { points: { t: string; value: string | null }[] }) {
	const plotted = points
		.map((point, index) => ({ index, value: parseDecimal(point.value) }))
		.filter((point): point is { index: number; value: number } => point.value !== null);
	if (plotted.length < 2) {
		return <div className="note">No numeric point was returned; nothing is drawn.</div>;
	}
	const values = plotted.map((point) => point.value);
	const rawLo = Math.min(...values);
	const rawHi = Math.max(...values);
	const pad = (rawHi - rawLo || Math.abs(rawHi) || 1) * 0.08;
	const lo = rawLo - pad;
	const hi = rawHi + pad;
	// The board spreads the points over the whole plot width, so the last point meets the
	// price tag column. A half-candle inset per side grows into a visible gap on a short
	// series, which is what a fixed n in the board's formula hides at its 84 points.
	const x = (index: number) =>
		points.length > 1 ? (index / (points.length - 1)) * (CHART_W - CHART_AX) : 0;
	const y = (value: number) => CHART_T + (1 - (value - lo) / (hi - lo)) * CHART_PH;
	const line = plotted
		.map((point, i) => `${i ? "L" : "M"}${x(point.index).toFixed(1)} ${y(point.value).toFixed(1)}`)
		.join("");
	const area = `${line}L${x(plotted[plotted.length - 1].index).toFixed(1)} ${CHART_T + CHART_PH}L${x(plotted[0].index).toFixed(1)} ${CHART_T + CHART_PH}Z`;
	// The board's tick generation: evenly spaced points between the padded bounds. Its
	// formatter rounds to one decimal of thousands, so a narrow range can print the same
	// label twice; the board's data never does, and the fixture's does. Draw the largest
	// tick count whose labels stay distinct rather than change the board's precision.
	const priceTicks = (count: number) =>
		Array.from({ length: count }, (_, i) => lo + ((hi - lo) * (i + 0.5)) / count);
	let priceTickCount = 6;
	while (priceTickCount > 1) {
		const labels = priceTicks(priceTickCount).map(axisFormatter);
		if (new Set(labels).size === labels.length) break;
		priceTickCount -= 1;
	}
	const ticks = priceTicks(priceTickCount);
	const tickCount = Math.min(7, points.length);
	const timeIndexes = Array.from({ length: tickCount }, (_, i) =>
		Math.round(((i + 0.5) * (points.length - 1)) / tickCount),
	);
	const last = plotted[plotted.length - 1].value;
	const previous = plotted.length > 1 ? plotted[plotted.length - 2].value : last;
	const lastUp = last >= previous;
	return (
		<div className="ezc-wrap">
			<svg
				className="ezc"
				viewBox={`0 0 ${CHART_W} ${CHART_H}`}
				role="img"
				aria-label={`Equity history, ${plotted.length} of ${points.length} points plotted`}
			>
				<g className="grid">
					{ticks.map((tick) => (
						<line key={tick} x1={0} x2={CHART_W - CHART_AX} y1={y(tick)} y2={y(tick)} />
					))}
					{timeIndexes.map((_, i) => (
						<line
							key={i}
							y1={CHART_T}
							y2={CHART_H - CHART_BT}
							x1={((i + 0.5) * (CHART_W - CHART_AX)) / tickCount}
							x2={((i + 0.5) * (CHART_W - CHART_AX)) / tickCount}
						/>
					))}
				</g>
				<g className="axis">
					{ticks.map((tick) => (
						<text key={tick} x={CHART_W - CHART_AX + 10} y={y(tick) + 4}>
							{axisFormatter(tick)}
						</text>
					))}
					{timeIndexes.map((index, i) => (
						<text
							key={i}
							x={((i + 0.5) * (CHART_W - CHART_AX)) / tickCount}
							y={CHART_H - 6}
							textAnchor="middle"
						>
							{dayLabel(points[index]?.t ?? "")}
						</text>
					))}
				</g>
				<g className="lineview">
					<defs>
						<linearGradient id="home-equity-fill" x1="0" x2="0" y1="0" y2="1">
							<stop offset="0" stopColor="currentColor" stopOpacity=".22" />
							<stop offset="1" stopColor="currentColor" stopOpacity="0" />
						</linearGradient>
					</defs>
					<path className="f" fill="url(#home-equity-fill)" d={area} />
					<path className="l" data-testid="equity-series" d={line} />
				</g>
				<g className={`lastp ${lastUp ? "u" : "d"}`}>
					<line x1={0} x2={CHART_W - CHART_AX} y1={y(last)} y2={y(last)} />
					<rect
						x={CHART_W - CHART_AX + 2}
						y={y(last) - 10}
						width={CHART_AX - 4}
						height={20}
						rx={5}
					/>
					<text x={CHART_W - CHART_AX + 10} y={y(last) + 4}>
						{axisFormatter(last)}
					</text>
				</g>
			</svg>
			{/* The server values every past point with one current set of marks. */}
			<p className="small muted" data-testid="equity-basis">
				Past points use current prices, not the prices at the time.
			</p>
		</div>
	);
}
