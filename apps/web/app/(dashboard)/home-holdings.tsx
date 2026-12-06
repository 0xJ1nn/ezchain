// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { Icon } from "@/components/brand/icon";
import { TokenAvatar } from "@/components/ui";

export type HoldingExit = { label: string; tone: "red" | "green" | "amber" };

export type HoldingRow = {
	key: string;
	href: string;
	symbol: string;
	initials: string;
	name: string;
	chainLabel: string;
	chainInitial: string;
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

/* The board's Holdings fields (app.html FIELDS.holdings): every column it can show,
   in its order, with its own defaults. The choice is kept per section like the board. */
const FIELDS: { key: string; label: string; on: boolean }[] = [
	{ key: "bal", label: "Balance", on: false },
	{ key: "val", label: "Value", on: true },
	{ key: "avg", label: "Average entry", on: false },
	{ key: "mark", label: "Mark", on: false },
	{ key: "pnl", label: "P&L $ and %", on: true },
	{ key: "share", label: "Share of book", on: true },
	{ key: "liq", label: "Liquidity", on: true },
	{ key: "c5", label: "5m change", on: false },
	{ key: "bsr", label: "BSR", on: false },
	{ key: "exits", label: "Exits", on: true },
];
const DEFAULTS = FIELDS.filter((field) => field.on).map((field) => field.key);
const STORE = "ez-fields:holdings";

function storedFields(): Set<string> {
	try {
		const raw = localStorage.getItem(STORE);
		const parsed: unknown = raw === null ? null : JSON.parse(raw);
		if (Array.isArray(parsed)) {
			return new Set(parsed.filter((key): key is string => typeof key === "string"));
		}
	} catch {
		// A private-mode store or a corrupt value falls back to the board's defaults.
	}
	return new Set(DEFAULTS);
}

function Unknown({ why }: { why: string }) {
	return (
		<span className="unk" title={why}>
			—
		</span>
	);
}

// The board's Holdings card: its header (count, Customize, Portfolio) and its table.
// Customize shows and hides the board's columns and remembers the choice per section.
export function HoldingsCard({ rows }: { rows: HoldingRow[] }) {
	const [fields, setFields] = useState<Set<string>>(() => new Set(DEFAULTS));
	const [open, setOpen] = useState(false);
	const custom = useRef<HTMLDivElement>(null);

	useEffect(() => {
		setFields(storedFields());
	}, []);
	useEffect(() => {
		if (!open) return;
		const close = (event: MouseEvent) => {
			if (!custom.current?.contains(event.target as Node)) setOpen(false);
		};
		document.addEventListener("click", close);
		return () => document.removeEventListener("click", close);
	}, [open]);

	const save = (next: Set<string>) => {
		setFields(next);
		try {
			localStorage.setItem(STORE, JSON.stringify([...next]));
		} catch {
			// The choice still applies for this visit when the store is unavailable.
		}
	};
	const toggle = (key: string) => {
		const next = new Set(fields);
		if (next.has(key)) next.delete(key);
		else next.add(key);
		save(next);
	};
	const reset = () => {
		try {
			localStorage.removeItem(STORE);
		} catch {
			// Nothing stored, nothing to clear.
		}
		setFields(new Set(DEFAULTS));
	};
	const on = (key: string) => fields.has(key);

	return (
		<div className="card">
			<div className="card-hd">
				<h3>Holdings</h3>
				<span className="badge">{rows.length}</span>
				<span className="end">
					<div className="custom" ref={custom}>
						<button
							type="button"
							className="btn sm ghost"
							aria-haspopup="true"
							aria-expanded={open}
							onClick={(event) => {
								event.stopPropagation();
								setOpen((value) => !value);
							}}
						>
							<Icon name="options" size={16} />
							Customize
						</button>
						{open ? (
							<div className="pop on" role="menu" aria-label="Holdings fields">
								<div className="ph2">
									<span>Holdings</span>
									<button type="button" onClick={reset}>
										Reset
									</button>
								</div>
								{FIELDS.map((field) => (
									<label key={field.key}>
										<input
											type="checkbox"
											className="cbx"
											checked={on(field.key)}
											onChange={() => toggle(field.key)}
										/>
										{field.label}
									</label>
								))}
							</div>
						) : null}
					</div>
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
							{on("bal") ? <th>Balance</th> : null}
							{on("val") ? <th>Value</th> : null}
							{on("avg") ? <th>Avg entry</th> : null}
							{on("mark") ? <th>Mark</th> : null}
							{on("pnl") ? <th>P&amp;L</th> : null}
							{on("share") ? <th>Share</th> : null}
							{on("liq") ? <th>Liquidity</th> : null}
							{on("c5") ? <th>5m</th> : null}
							{on("bsr") ? <th>BSR</th> : null}
							{on("exits") ? <th>Exits</th> : null}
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
													<span className="sq">{row.chainInitial}</span>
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
