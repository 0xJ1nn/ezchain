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
	cash: boolean;
	icon: string | null;
};

export type AllocUnpriced = { chain: string; label: string; count: number; icon: string | null };

// The board's Allocation card: one segmented, multicolour bar over its list, with the
// By chain / By type switch above. Values and colours are the page's; this only picks
// which server-built grouping is shown.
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
						<div className="stack" aria-label={`Allocation by ${mode}`}>
							{rows.map((row) => (
								<i
									key={row.key}
									style={{ flex: `${row.value} 0 0`, background: row.color }}
								/>
							))}
						</div>
						<div className="alist">
							{rows.map((row) => (
								<div className="r" key={row.key}>
									<span className="sw" style={{ background: row.color }} />
									<span>
										{row.icon ? (
											<span className="c">
												{/* eslint-disable-next-line @next/next/no-img-element */}
												<img src={row.icon} width={14} height={14} alt="" />
												{row.label}
											</span>
										) : (
											row.label
										)}
									</span>
									<b>{formatUsd(String(row.value))}</b>
									<small>{row.pct === null ? "—" : `${row.pct.toFixed(1)}%`}</small>
								</div>
							))}
							{unpriced.map((row) => (
								<div className="r" key={`unpriced-${row.chain}`}>
									<span
										className="sw"
										style={{ background: "none", border: "1px dashed var(--line-2)" }}
									/>
									<span>
										<span className="c">
											{row.icon ? (
												// eslint-disable-next-line @next/next/no-img-element
												<img src={row.icon} width={14} height={14} alt="" />
											) : null}
											{row.label}
										</span>
									</span>
									<b>
										<span className="unk" title="No mark yet">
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
