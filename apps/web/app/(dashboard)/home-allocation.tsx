// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useState } from "react";

import { formatUsd } from "@/lib/live-format";

export type AllocRow = {
	key: string;
	label: string;
	value: number;
	pct: number | null;
	color: string;
};

/** A holding no mark prices: it is listed, never stacked, and never added to a total. */
export type AllocUnpriced = { key: string; label: string; count: number };

// The board's Allocation card: the segmented, multicolour bar with the By chain / By type
// switch above it, then the list that repeats each segment with its value and share. An
// unpriced holding is the board's dashed row: an em dash with its reason, not a zero.
export function HomeAllocation({
	byChain,
	byType,
	unpriced,
}: {
	byChain: AllocRow[];
	byType: AllocRow[];
	unpriced: AllocUnpriced[];
}) {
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
					<>
						<div className="stack" role="img" aria-label={`Allocation by ${mode}: ${summary}`}>
							{rows.map((row) => (
								<i key={row.key} style={{ flex: `${row.value} 0 0`, background: row.color }} />
							))}
						</div>
						<div className="alist" aria-label={`Allocation list by ${mode}`}>
							{rows.map((row) => (
								<div className="r" key={row.key}>
									<span className="sw" style={{ background: row.color }} />
									<span>{row.label}</span>
									<b>{formatUsd(String(row.value))}</b>
									<small>{row.pct === null ? "—" : `${row.pct.toFixed(1)}%`}</small>
								</div>
							))}
							{unpriced.map((row) => (
								<div className="r" key={row.key}>
									<span
										className="sw"
										style={{ background: "none", border: "1px dashed var(--line-2)" }}
									/>
									<span>{row.label}</span>
									<b>
										<span className="unk" title="No mark yet: left out of the total">
											—
										</span>
									</b>
									<small>{row.count}</small>
								</div>
							))}
						</div>
					</>
				)}
			</div>
		</div>
	);
}
