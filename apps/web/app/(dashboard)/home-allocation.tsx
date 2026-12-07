// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useState } from "react";

export type AllocRow = {
	key: string;
	label: string;
	value: number;
	pct: number | null;
	color: string;
};

// The board's Allocation card: the segmented, multicolour bar with the By chain / By type
// switch above it. Values and colours are the page's; this only picks which server-built
// grouping is shown. The board renders no legend in this state, so neither does this; the
// bar's own label names every segment and its server share for a screen reader.
export function HomeAllocation({ byChain, byType }: { byChain: AllocRow[]; byType: AllocRow[] }) {
	const [mode, setMode] = useState<"chain" | "type">("chain");
	const rows = mode === "chain" ? byChain : byType;
	const summary = rows
		.map((row) => `${row.label} ${row.pct === null ? "share unknown" : `${row.pct}%`}`)
		.join(", ");
	return (
		<div className="card">
			<div className="card-hd">
				<h3>Allocation</h3>
				<div className="seg" style={{ marginLeft: "auto" }}>
					<button
						type="button"
						className={mode === "chain" ? "on" : undefined}
						aria-pressed={mode === "chain"}
						onClick={() => setMode("chain")}
					>
						By chain
					</button>
					<button
						type="button"
						className={mode === "type" ? "on" : undefined}
						aria-pressed={mode === "type"}
						onClick={() => setMode("type")}
					>
						By type
					</button>
				</div>
			</div>
			<div className="alloc">
				{rows.length === 0 ? (
					<div className="note">No priced holdings to allocate.</div>
				) : (
					<div className="stack" role="img" aria-label={`Allocation by ${mode}: ${summary}`}>
						{rows.map((row) => (
							<i key={row.key} style={{ flex: `${row.value} 0 0`, background: row.color }} />
						))}
					</div>
				)}
			</div>
		</div>
	);
}
