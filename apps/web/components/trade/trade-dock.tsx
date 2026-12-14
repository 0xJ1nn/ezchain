// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useState } from "react";
import type { PaperFillRecord, PaperOrderRecord, PaperPosition } from "@/lib/paper-api";

type DockTab = "positions" | "orders" | "fills";

function dash(value: string | null | undefined): string {
	return value === null || value === undefined || value === "" ? "—" : value;
}

function stamp(value: string | null | undefined): string {
	if (!value) return "—";
	const at = new Date(value);
	return Number.isNaN(at.getTime()) ? value : at.toISOString().replace("T", " ").slice(0, 16);
}

interface DockReadError {
	code: string;
	message: string;
}

/**
 * The Trade dock: open positions, resting orders and the last fills, each read from
 * the paper ledger. A tab never computes a number; it formats what the server sent,
 * and an absent value stays an em dash. A failed read is shown as a failure with its
 * reason code, never as an empty list: unknown is not zero.
 */
export function TradeDock({
	positions,
	orders,
	fills,
	positionsError = null,
	ordersError = null,
	fillsError = null,
}: {
	positions: PaperPosition[];
	orders: PaperOrderRecord[];
	fills: PaperFillRecord[];
	positionsError?: DockReadError | null;
	ordersError?: DockReadError | null;
	fillsError?: DockReadError | null;
}) {
	const [tab, setTab] = useState<DockTab>("positions");
	const tabs: { id: DockTab; label: string; count: number | string }[] = [
		{ id: "positions", label: "Positions", count: positionsError ? "—" : positions.length },
		{ id: "orders", label: "Open orders", count: ordersError ? "—" : orders.length },
		{ id: "fills", label: "Fills", count: fillsError ? "—" : fills.length },
	];
	return (
		<section className="card" aria-label="Trade dock" data-testid="trade-dock">
			<div className="card-hd">
				<div className="tabs" role="tablist" aria-label="Trade dock">
					{tabs.map((item) => (
						<button
							key={item.id}
							type="button"
							role="tab"
							aria-selected={tab === item.id}
							className={`tab${tab === item.id ? " on" : ""}`}
							data-testid={`dock-tab-${item.id}`}
							onClick={() => setTab(item.id)}
						>
							{item.label}
							<span className="count">{item.count}</span>
						</button>
					))}
				</div>
			</div>
			<div className="tw">
				{tab === "positions" &&
					(positionsError ? (
						<p className="note err" style={{ padding: 16 }} data-testid="dock-positions-error">
							{positionsError.code}: {positionsError.message}
						</p>
					) : positions.length === 0 ? (
						<p className="note muted" style={{ padding: 16 }}>No open paper positions.</p>
					) : (
						<table className="tbl">
							<thead>
								<tr>
									<th>Asset</th><th>Size</th><th>Entry</th><th>Mark</th><th>P&amp;L</th><th>Mark age</th>
								</tr>
							</thead>
							<tbody>
								{positions.map((position) => (
									<tr key={`${position.chain}:${position.token_address}`}>
										<td>{position.symbol}</td>
										<td>{dash(position.quantity)}</td>
										<td>{dash(position.avg_cost_usd)}</td>
										<td>{dash(position.mark_usd)}</td>
										<td className={position.unrealized_usd?.startsWith("-") ? "down" : undefined}>
											{dash(position.unrealized_usd)}
										</td>
										<td>{position.mark_status === "fresh" ? `${position.mark_age_seconds ?? "—"} s` : position.mark_status}</td>
									</tr>
								))}
							</tbody>
						</table>
					))}
				{tab === "orders" &&
					(ordersError ? (
						<p className="note err" style={{ padding: 16 }} data-testid="dock-orders-error">
							{ordersError.code}: {ordersError.message}
						</p>
					) : orders.length === 0 ? (
						<p className="note muted" style={{ padding: 16 }}>No resting paper orders.</p>
					) : (
						<table className="tbl">
							<thead>
								<tr><th>Side</th><th>Amount</th><th>Status</th><th>Reason</th><th>Created</th></tr>
							</thead>
							<tbody>
								{orders.map((order) => (
									<tr key={order.id}>
										<td>{order.side}</td>
										<td>{dash(order.amount_usd)}</td>
										<td>{dash(order.status)}</td>
										<td>{dash(order.reason)}</td>
										<td>{stamp(order.created_at)}</td>
									</tr>
								))}
							</tbody>
						</table>
					))}
				{tab === "fills" &&
					(fillsError ? (
						<p className="note err" style={{ padding: 16 }} data-testid="dock-fills-error">
							{fillsError.code}: {fillsError.message}
						</p>
					) : fills.length === 0 ? (
						<p className="note muted" style={{ padding: 16 }}>No paper fills yet.</p>
					) : (
						<table className="tbl">
							<thead>
								<tr><th>Side</th><th>Quantity</th><th>Price</th><th>Notional</th><th>Fee</th><th>At</th></tr>
							</thead>
							<tbody>
								{fills.map((fill) => (
									<tr key={fill.id}>
										<td>{fill.side}</td>
										<td>{dash(fill.quantity)}</td>
										<td>{dash(fill.price_usd)}</td>
										<td>{dash(fill.notional_usd)}</td>
										<td>{dash(fill.fee_usd)}</td>
										<td>{stamp(fill.created_at)}</td>
									</tr>
								))}
							</tbody>
						</table>
					))}
			</div>
		</section>
	);
}
