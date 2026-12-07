// SPDX-License-Identifier: AGPL-3.0-or-later
// Markets-only 7d sparkline. The board draws a 96×28 polyline with a 1.5 px stroke in
// `--green` when the week rose and `--red` when it fell (design/brand/kit.js ezSpark,
// components.css `.tbl .spark`); this component copies those values and adds the text
// alternative required for charts. It renders fixture values only — no price, PnL or
// quote math happens here.

const WIDTH = 96;
const HEIGHT = 28;

export function MarketSpark({
	values,
	tone = "ok",
	label,
}: {
	values: number[];
	tone?: "ok" | "err";
	label: string;
}) {
	if (values.length < 2) {
		return (
			<span className="muted" role="img" aria-label={label}>
				—
			</span>
		);
	}

	const min = Math.min(...values);
	const max = Math.max(...values);
	const span = max - min || 1;
	const points = values
		.map((value, index) => {
			const x = (index / (values.length - 1)) * WIDTH;
			const y = HEIGHT - ((value - min) / span) * (HEIGHT - 2) - 1;
			return `${x},${y}`;
		})
		.join(" ");

	return (
		<span
			style={{
				display: "inline-block",
				color: tone === "err" ? "var(--red)" : "var(--green)",
			}}
		>
			<svg
				width={WIDTH}
				height={HEIGHT}
				viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
				role="img"
				aria-label={label}
			>
				<polyline points={points} fill="none" stroke="currentColor" strokeWidth="1.5" />
			</svg>
		</span>
	);
}
