// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { Value } from "@/components/brand/value";
import { Unavailable } from "@/components/ops";
import { Badge, Panel } from "@/components/ui";
import { ValueProvenance } from "@/components/value-provenance";
import { formatAmount, formatUsd, formatUsdPrice } from "@/lib/live-format";
import type { LiveAccount, LiveRead } from "@/lib/live-book";

/** The live account alone. Every number carries the shared LIVE label or is unknown. */
export function LiveBook({ read }: { read: LiveRead<LiveAccount> }) {
	if (!read.ok) {
		return (
			<Panel title="Live account" action={<Badge tone="err">{read.error.code}</Badge>}>
				<Unavailable title="Live account unavailable" code={read.error.code} message={read.error.message}>
					Nothing from the paper account is shown in its place.
				</Unavailable>
			</Panel>
		);
	}
	const account = read.data;
	if (!account.opened) {
		return (
			<Panel title="Live account" action={<Badge tone="ghost">not opened</Badge>}>
				<div data-testid="live-book-closed">
					<p>There is no live account yet.</p>
					<p className="small muted mt-8">
						It opens the first time live trading starts, from what the wallet holds. Until then
						every trade is on paper. <Link href="/settings/trading">See what live trading needs</Link>
					</p>
				</div>
			</Panel>
		);
	}
	const cells = [
		["Live account value", account.equity_usd],
		["Unrealized", account.unrealized_usd],
		["Cash", account.cash_usd],
		["Realized", account.realized_usd],
	] as const;
	return (
		<div data-testid="live-book">
			<div className="summary four" aria-label="Live account summary">
				{cells.map(([label, value]) => (
					<div key={label}>
						<Value
							label={label}
							value={value === null ? "—" : formatUsd(value)}
							mode="live"
							source="ledger"
							observedAt={account.as_of}
							status={value === null ? "unknown" : "fresh"}
						/>
					</div>
				))}
			</div>
			{!account.complete && (
				<p className="note warn mt-12">
					A holding has no current price, so the account value is unknown.
				</p>
			)}
			<Panel title="Live positions" sub={`${account.positions.length} from the live ledger`} flush className="mt-16">
				{account.positions.length === 0 ? (
					<p className="muted" style={{ padding: 16 }}>No open positions in the live account.</p>
				) : (
					<div className="table-wrap">
						<table className="table">
							<thead>
								<tr>
									<th>Asset</th>
									<th className="num">Amount</th>
									<th className="num">Average cost</th>
									<th className="num">Price</th>
									<th className="num">Value</th>
									<th className="num">Unrealized</th>
								</tr>
							</thead>
							<tbody>
								{account.positions.map((position) => (
									<tr key={`${position.chain}:${position.token_address}`}>
										<td>
											<Link href={`/trade?chain=${position.chain}&token=${position.token_address}&side=sell`}>
												{position.symbol}
											</Link>
											<div>
												<ValueProvenance
													mode="live"
													source={position.source?.name ?? null}
													ageSeconds={position.mark_age_seconds}
													status={position.mark_status}
													reason={position.mark_status === "unknown" ? "POSITION_MARK_UNKNOWN" : null}
												/>
											</div>
										</td>
										<td className="num mono">{formatAmount(position.quantity)}</td>
										<td className="num mono">{formatUsdPrice(position.avg_cost_usd)}</td>
										<td className="num mono">{formatUsdPrice(position.mark_usd)}</td>
										<td className="num mono">
											{position.market_value_usd === null ? "—" : formatUsd(position.market_value_usd)}
										</td>
										<td className="num mono">
											{position.unrealized_usd === null ? "—" : formatUsd(position.unrealized_usd)}
										</td>
									</tr>
								))}
							</tbody>
						</table>
					</div>
				)}
			</Panel>
		</div>
	);
}
