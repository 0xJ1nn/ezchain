// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";

import { Icon } from "@/components/brand/icon";
import { chainIcon } from "@/components/coin";
import { SectionCustomize, useSectionFields } from "@/components/section-customize";
import { TokenAvatar } from "@/components/ui";
import { sectionSpec } from "@/lib/section-fields";

export type HoldingExit = { label: string; tone: "red" | "green" | "amber" };

export type HoldingRow = {
	key: string;
	href: string;
	symbol: string;
	initials: string;
	name: string;
	chainLabel: string;
	/** The chain id, for the board's chain mark; null when the row carries none. */
	chain: string | null;
	balance: string;
	value: string | null;
	avgEntry: string;
	mark: string;
	pnl: string | null;
	pnlPct: string | null;
	pnlDown: boolean;
	sharePct: number | null;
	liquidity: string | null;
	change5m: string | null;
	change5mDown: boolean;
	exits: HoldingExit[];
};

/** The board's chain mark beside the chain name, from the exported brand icons. */
function ChainMark({ chain }: { chain: string | null }) {
	const icon = chainIcon(chain);
	if (!icon) return null;
	return (
		// eslint-disable-next-line @next/next/no-img-element -- exported brand mark
		<img className="chimg" src={icon} width={12} height={12} alt="" />
	);
}

function Unknown({ why }: { why: string }) {
	return (
		<span className="unk" title={why}>
			—
		</span>
	);
}

// The board's Holdings card: its header (count, Customize, Portfolio) and its table.
// Customize shows and hides the board's columns and remembers the choice per section;
// the same choice is listed in Settings -> Display.
export function HoldingsCard({ rows }: { rows: HoldingRow[] }) {
	const { fields, toggle, reset } = useSectionFields("holdings");
	const labels = new Map(sectionSpec("holdings").fields.map((field) => [field.key, field.label]));
	const on = (key: string) => fields.has(key);

	return (
		<div className="card flush-card">
			<div className="card-hd">
				<h3>Holdings</h3>
				<span className="badge">{rows.length}</span>
				<span className="end">
					<SectionCustomize
						section="holdings"
						fields={fields}
						onToggle={toggle}
						onReset={reset}
					/>
					<Link className="btn sm ghost" href="/portfolio">
						Portfolio
						<Icon name="chevron-down" size={14} className="chev" />
					</Link>
				</span>
			</div>
			<div className="tw">
				<table className="tbl" aria-label="Holdings">
					<thead>
						<tr>
							<th>Asset</th>
							{on("bal") ? <th>{labels.get("bal")}</th> : null}
							{on("val") ? <th>{labels.get("val")}</th> : null}
							{on("avg") ? <th>Avg entry</th> : null}
							{on("mark") ? <th>{labels.get("mark")}</th> : null}
							{on("pnl") ? <th>P&amp;L</th> : null}
							{on("share") ? <th>Share</th> : null}
							{on("liq") ? <th>{labels.get("liq")}</th> : null}
							{on("c5") ? <th>5m</th> : null}
							{on("bsr") ? <th>{labels.get("bsr")}</th> : null}
							{on("exits") ? <th>{labels.get("exits")}</th> : null}
						</tr>
					</thead>
					<tbody>
						{rows.map((row) => (
							<tr key={row.key}>
								<td>
									<Link className="asset" href={row.href}>
										<TokenAvatar size="sm">{row.initials}</TokenAvatar>
										<span>
											<b className="nm">{row.name}</b>
											<span className="where">
												{row.symbol} ·{" "}
												<span className="chain">
													<ChainMark chain={row.chain} />
													{row.chainLabel}
												</span>
											</span>
										</span>
									</Link>
								</td>
								{on("bal") ? <td>{row.balance}</td> : null}
								{on("val") ? (
									<td>
										{row.value ?? <Unknown why="No mark yet: left out of the total" />}
									</td>
								) : null}
								{on("avg") ? <td>{row.avgEntry}</td> : null}
								{on("mark") ? <td>{row.mark}</td> : null}
								{on("pnl") ? (
									<td>
										{row.pnl === null ? (
											<Unknown why="No mark yet" />
										) : (
											<span style={{ display: "grid", gap: 4, justifyItems: "end" }}>
												<span className={row.pnlDown ? "down" : "up"}>{row.pnl}</span>
												<span
													className={row.pnlDown ? "down" : "up"}
													style={{ fontSize: 11.5 }}
												>
													{row.pnlPct ?? "—"}
												</span>
											</span>
										)}
									</td>
								) : null}
								{on("share") ? (
									<td>
										{row.sharePct === null ? (
											<Unknown why="No mark yet" />
										) : (
											<span className="share-bar">
												<span className="b">
													<i
														style={{
															width: `${Math.min(100, Math.max(0, row.sharePct))}%`,
														}}
													/>
												</span>
												{row.sharePct.toFixed(2)}%
											</span>
										)}
									</td>
								) : null}
								{on("liq") ? (
									<td>
										{row.liquidity === null ? (
											<Unknown why="No pool liquidity reported for this holding" />
										) : (
											<span className="chg">{row.liquidity}</span>
										)}
									</td>
								) : null}
								{on("c5") ? (
									<td>
										{row.change5m === null ? (
											<Unknown why="Not enough trades in this window" />
										) : (
											<span className={row.change5mDown ? "down" : "up"}>
												{row.change5m}
											</span>
										)}
									</td>
								) : null}
								{on("bsr") ? (
									<td>
										<Unknown why="Buy and sell counts are not reported for this market" />
									</td>
								) : null}
								{on("exits") ? (
									<td>
										<span style={{ display: "inline-flex", gap: 4 }}>
											{row.exits.length === 0 ? (
												<Link className="btn sm" href="/exits">
													Add exits
												</Link>
											) : (
												row.exits.map((exit, index) => (
													<span
														key={`${exit.label}-${index}`}
														className={`badge ${exit.tone}`}
													>
														{exit.label}
													</span>
												))
											)}
										</span>
									</td>
								) : null}
							</tr>
						))}
					</tbody>
				</table>
			</div>
		</div>
	);
}
