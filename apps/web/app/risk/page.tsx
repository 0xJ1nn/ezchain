// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { EmptyState, FixtureBadge, ModeBadge, Unavailable } from "@/components/ops";
import { Badge, ButtonLink, Panel, Stat } from "@/components/ui";
import { getPaperLimits, getPaperPerformance } from "@/lib/account-api";
import { formatUsd, formatUsdPrice, quoteKindLabel, shortAddress } from "@/lib/live-format";
import {
	KILL_SWITCH_LEVELS,
	KILL_SWITCH_LEVEL_ORDER,
	KILL_SWITCH_MANUAL_ORDER_NOTE,
	killSwitchScopeSummary,
} from "@/lib/kill-switch-copy";
import {
	getKillSwitch,
	getPaperOrders,
	getPaperSnapshot,
	type PaperMarkStatus,
	type PaperOrderRecord,
} from "@/lib/paper-api";
import { KillSwitchControl } from "./kill-switch";

export const dynamic = "force-dynamic";

/**
 * A mark's freshness is the server's verdict. This page never turns an observation
 * timestamp into its own stale/fresh label: the budget is configuration and the same
 * row can be fresh for one deployment and stale for another.
 */
function markBadgeLabel(status: PaperMarkStatus, sourceName: string | null): string {
	if (status === "unknown" || sourceName === null) return status;
	return `${status} · ${sourceName}`;
}

function markCountLabel(count: number) {
	return `${count} open mark${count === 1 ? "" : "s"} unknown`;
}

/** Rejected attempts are the only risk-decision records this build exposes. */
function rejectionSummary(orders: PaperOrderRecord[]) {
	const rejected = orders.filter((order) => order.status === "rejected");
	const reasons = new Map<string, number>();
	for (const order of rejected) {
		const key = order.reason ?? "UNKNOWN_REASON";
		reasons.set(key, (reasons.get(key) ?? 0) + 1);
	}
	return { rejected, reasons: [...reasons.entries()] };
}

export default async function RiskPage() {
	const [snapshot, killSwitchResult, ordersResult, limitsResult, performanceResult] =
		await Promise.all([
			getPaperSnapshot(),
			getKillSwitch(),
			getPaperOrders(100),
			getPaperLimits(),
			getPaperPerformance(),
		]);
	const limits = limitsResult.ok ? limitsResult.data : null;
	const drawdown =
		performanceResult.ok
			? (performanceResult.data.drawdown_series ?? performanceResult.data.series?.drawdown ?? [])
			: [];
	// The server sends the points; the browser prints them as returned and never picks a
	// maximum, averages a bucket or turns a null point into a zero.
	const drawdownRows = drawdown.slice(-6).map((point) => {
		const raw: unknown = "drawdown_pct" in point ? point.drawdown_pct : point.value;
		return { t: point.t, pct: typeof raw === "string" ? raw : null };
	});
	const mode = snapshot.mode;
	const account = snapshot.account.ok ? snapshot.account.data : null;
	const positions = snapshot.positions.ok ? snapshot.positions.data : [];
	const orders = ordersResult.ok ? ordersResult.data : [];
	const rejected = rejectionSummary(orders);
	const killSwitch = killSwitchResult.ok ? killSwitchResult.data : null;
	const killSwitchError = killSwitchResult.ok ? null : killSwitchResult.error.message;
	const error = !snapshot.account.ok
		? snapshot.account.error
		: !snapshot.positions.ok
			? snapshot.positions.error
			: null;
	const stale = positions.filter((position) => position.mark_status === "stale");
	// A stale mark is withheld from every money number too, so counting `mark_usd` nulls
	// would report stale rows as unknown. The status is the only distinction.
	const unknown = positions.filter((position) => position.mark_status === "unknown");

	return (
		<AppShell active="risk">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">Protect / Risk</div>
					<h1>Risk</h1>
					<p className="sub">
						The persisted operator switch, the server risk limits, the paper account as the API
						returns it, and the rejected order attempts that are actually recorded. Limits come
						from <span className="mono">/api/v1/paper/limits</span>; no number is invented here.
					</p>
				</div>
				<div className="page-actions">
					<ModeBadge mode={mode} />
					<Link className="btn" href="/alerts">
						Alerts
					</Link>
					<Link className="btn" href="/ledger">
						Activity
					</Link>
				</div>
			</header>

			{error && (
				<div className="mb-12">
					<Unavailable
						title="Risk inputs unavailable"
						code={error.code}
						message={error.message}
						action={
							<Link className="small" href="/risk">
								Retry →
							</Link>
						}
					>
						The kill switch control is separate and still reads its own persisted state.
					</Unavailable>
				</div>
			)}

			<Panel
				title="Kill switch"
				sub="persisted · global and strategy scope"
				action={mode === "fixture" ? <FixtureBadge /> : <Badge tone="ghost">/api/v1/system/kill-switch</Badge>}
				className="mb-12"
			>
				<KillSwitchControl initial={killSwitch} initialError={killSwitchError} />
				<div className="hr" />
				<div className="grid cols-2">
					<div className="note">
						<strong>What arming does.</strong> One persisted flag governs these levels (
						<span className="mono">{killSwitchScopeSummary(killSwitch?.scopes)}</span>):
						<ul className="small mt-8" style={{ paddingLeft: 18 }}>
							{KILL_SWITCH_LEVEL_ORDER.map((level) => (
								<li key={level}>
									<span className="strong">{KILL_SWITCH_LEVELS[level].label}</span> —{" "}
									{KILL_SWITCH_LEVELS[level].gates}
								</li>
							))}
						</ul>
						The refusal code on a rejected order is{" "}
						<span className="mono">KILL_SWITCH_ARMED</span>; the engine&apos;s own hold is{" "}
						<span className="mono">KILL_SWITCH_ACTIVE</span>. The state is persisted in the API
						database and survives a restart.
					</div>
					<div className="note warn">
						<strong>What it does not do.</strong> It does not sell, close or mark a position.
						Exits, stops and reduce-only sells still settle, because blocking them would trap
						funds. {KILL_SWITCH_MANUAL_ORDER_NOTE}
					</div>
				</div>
				{mode === "fixture" && (
					<p className="small muted mt-8">
						Fixture mode shows a sample released state. The arm/release action is still sent
						to the API through the Next proxy and never fabricates a persisted result.
					</p>
				)}
			</Panel>

			<section className="kpi-band mb-12" aria-label="Paper risk inputs">
				<Stat
					label="Equity"
					value={account ? formatUsd(account.equity_usd) : "—"}
					meta={
						account
							? account.marks_unknown
								? `equity unavailable — ${markCountLabel(account.unpriced_positions.length)}`
								: "PAPER · server snapshot"
							: "unavailable"
					}
				/>
				<Stat
					label="Cash"
					value={account ? formatUsd(account.cash_usd) : "—"}
					meta={account ? "PAPER · ledger cash" : "unavailable"}
				/>
				<Stat
					label="Open positions"
					value={snapshot.positions.ok ? String(positions.length) : "—"}
					meta="server PositionView"
				/>
				<Stat
					label="Stale marks"
					value={snapshot.positions.ok ? String(stale.length) : "—"}
					tone={stale.length > 0 ? "err" : undefined}
					meta="server verdict · not executable"
				/>
				<Stat
					label="Unknown marks"
					value={snapshot.positions.ok ? String(unknown.length) : "—"}
					tone={unknown.length > 0 ? "err" : undefined}
					meta="value not known · never zero"
				/>
				<Stat
					label="Rejected orders"
					value={ordersResult.ok ? String(rejected.rejected.length) : "—"}
					meta="last 100 attempts"
				/>
			</section>

			<Panel
				title="Server limits"
				sub={limits ? "configured · PAPER" : "unavailable"}
				action={mode === "fixture" ? <FixtureBadge /> : <Badge tone="ghost">/api/v1/paper/limits</Badge>}
				className="mb-12"
			>
				{limits ? (
					<div className="grid cols-3">
						<div className="between small"><span>Max order</span><span className="mono">{formatUsd(limits.max_order_usd)}</span></div>
						<div className="between small"><span>Max position</span><span className="mono">{formatUsd(limits.max_position_usd)}</span></div>
						<div className="between small"><span>Max open positions</span><span className="mono">{limits.max_open_positions}</span></div>
						<div className="between small"><span>Daily loss cap</span><span className="mono">{formatUsd(limits.max_daily_loss_usd)}</span></div>
						<div className="between small"><span>Min pair age</span><span className="mono">{limits.min_pair_age_minutes}m</span></div>
						<div className="between small"><span>Min liquidity</span><span className="mono">{formatUsd(limits.min_liquidity_usd)}</span></div>
						<div className="between small"><span>Paper mark cap</span><span className="mono">{formatUsd(limits.paper_mark_max_order_usd)}</span></div>
						<div className="between small"><span>Paper fee</span><span className="mono">{limits.paper_fee_bps} bps</span></div>
						<div className="between small"><span>Max quote age</span><span className="mono">{limits.max_quote_age_seconds}s</span></div>
					</div>
				) : (
					<Unavailable title="Limits unavailable" code={limitsResult.ok ? "UNAVAILABLE" : limitsResult.code} message={limitsResult.ok ? "No limits returned." : limitsResult.message} />
				)}
			</Panel>

			<div className="split">
				<div className="stack">
					<Panel
						title="Drawdown"
						sub={
							performanceResult.ok
								? `${drawdown.length} server points · latest last`
								: "series unavailable"
						}
						action={
							performanceResult.ok ? (
								<Badge tone="ghost">PAPER · SERVER SERIES</Badge>
							) : (
								<Badge tone="warn">{performanceResult.code}</Badge>
							)
						}
						flush
						footer="Each row is a point the API returned, in its own order. No peak, average or maximum is computed in the browser."
					>
						{!performanceResult.ok ? (
							<div className="panel-body">
								<Unavailable
									title="Drawdown series unavailable"
									code={performanceResult.code}
									message={performanceResult.message}
								>
									No drawdown value is substituted when the read is unavailable.
								</Unavailable>
							</div>
						) : drawdownRows.length === 0 ? (
							<div className="panel-body">
								<EmptyState title="No drawdown points returned">
									The server series is empty. Nothing is drawn from an empty series and no peak is
									inferred from the account snapshot.
								</EmptyState>
							</div>
						) : (
							<div className="table-wrap">
								<table className="table compact">
									<caption className="sr-only">Drawdown points</caption>
									<thead>
										<tr>
											<th scope="col">Bucket</th>
											<th scope="col" className="num">Drawdown</th>
										</tr>
									</thead>
									<tbody>
										{drawdownRows.map((point, index) => (
											<tr key={`${point.t}-${index}`}>
												<td className="mono">{point.t}</td>
												<td className={`num mono${point.pct === null ? " muted" : ""}`}>
													{point.pct === null ? "—" : point.pct}
												</td>
											</tr>
										))}
									</tbody>
								</table>
							</div>
						)}
					</Panel>

					<Panel
						title="Exposure by position"
						sub={snapshot.positions.ok ? `${positions.length} open` : "unavailable"}
						action={mode === "fixture" ? <FixtureBadge /> : undefined}
						flush
						footer="These are server marks and values. There is no aggregate exposure endpoint in this build, so the page does not add them up itself."
					>
						{snapshot.positions.ok ? (
							positions.length > 0 ? (
								<div className="table-wrap">
									<table className="table">
										<thead>
											<tr>
												<th>Token</th>
												<th>Chain</th>
												<th className="num">Quantity</th>
												<th className="num">Mark</th>
												<th className="num">Market value</th>
												<th className="num">Unrealized</th>
												<th>Mark source</th>
											</tr>
										</thead>
										<tbody>
											{positions.map((position) => {
												return (
													<tr key={`${position.chain}:${position.token_address}`}>
														<td>
															<Link href={`/tokens/${position.chain}/${position.token_address}`}>
																<span className="strong">{position.symbol}</span>
															</Link>
															<span className="sub" style={{ display: "block" }}>
																{shortAddress(position.token_address)}
															</span>
														</td>
														<td>{position.chain}</td>
														<td className="num mono">{position.quantity}</td>
														<td className="num">{formatUsdPrice(position.mark_usd)}</td>
														<td className="num">{formatUsd(position.market_value_usd)}</td>
														<td
															className={`num ${
																position.unrealized_usd === null
																	? "muted"
																	: Number(position.unrealized_usd) < 0
																		? "err"
																		: ""
															}`}
														>
															{formatUsd(position.unrealized_usd)}
														</td>
														<td>
															<Badge tone={position.mark_status === "fresh" ? "ghost" : "warn"}>
																{markBadgeLabel(
																	position.mark_status,
																	position.source?.name ?? null,
																)}
															</Badge>
														</td>
													</tr>
												);
											})}
										</tbody>
									</table>
								</div>
							) : (
								<div className="panel-body">
									<EmptyState title="Flat paper account" links={[{ href: "/markets", label: "Markets" }]}>
										No open position carries exposure. That is a real zero-position state,
										not an unknown value.
									</EmptyState>
								</div>
							)
						) : (
							<div className="panel-body">
								<div className="note err">{snapshot.positions.error.message}</div>
							</div>
						)}
					</Panel>

					<Panel
						title="Recent rejected attempts"
						sub={ordersResult.ok ? `${rejected.rejected.length} of the last 100 orders` : "unavailable"}
						flush
						footer="A rejection is a stored order with its reason codes. No decision is reconstructed from a log."
					>
						{!ordersResult.ok ? (
							<div className="panel-body">
								<div className="note err">{ordersResult.error.message}</div>
							</div>
						) : rejected.rejected.length > 0 ? (
							<div className="table-wrap">
								<table className="table compact">
									<thead>
										<tr>
											<th>Time</th>
											<th>Order</th>
											<th>Token</th>
											<th>Side</th>
											<th className="num col-hide-sm">Amount</th>
											<th>Reason</th>
											<th>Quote</th>
										</tr>
									</thead>
									<tbody>
										{rejected.rejected.slice(0, 10).map((order) => (
											<tr key={order.id}>
												<td className="small mono">{order.created_at.slice(0, 19)}Z</td>
												<td className="mono small">{order.id}</td>
												<td>
													<Link href={`/tokens/${order.chain}/${order.token_address}`}>
														{shortAddress(order.token_address)}
													</Link>
												</td>
												<td>{order.side}</td>
												<td className="num col-hide-sm">{formatUsd(order.amount_usd)}</td>
												<td className="small err mono">{order.reason ?? "—"}</td>
												<td className="small muted">{quoteKindLabel(order.quote_kind)}</td>
											</tr>
										))}
									</tbody>
								</table>
							</div>
						) : (
							<div className="panel-body">
								<EmptyState title="No rejected orders in the last 100">
									A clean rejection history is a real result. The page does not manufacture a
									risk event to fill the panel.
								</EmptyState>
							</div>
						)}
					</Panel>
				</div>

				<div className="stack">
					<Panel title="Limit ownership" sub="server-side numbers">
						<div className="note">
							<strong>No limit read endpoint.</strong> The API enforces order size, position
							size, open-position count, daily loss, quote age, pair age, liquidity and price
							impact. The values live in the API configuration (one home, CONTRACT I7) and are
							not exposed to this page. Nothing is printed as a limit from the web bundle.
						</div>
						<div className="mt-12 stack-sm small muted">
							<div className="between">
								<span>Order / position caps</span>
								<span className="mono">API config</span>
							</div>
							<div className="between">
								<span>Quote and pair freshness</span>
								<span className="mono">API config</span>
							</div>
							<div className="between">
								<span>Daily loss gate</span>
								<span className="mono">API config</span>
							</div>
							<div className="between">
								<span>Circuit breakers</span>
								<span className="mono">not exposed</span>
							</div>
						</div>
					</Panel>

					<Panel title="Rejection reasons" sub="observed in this history">
						{ordersResult.ok ? (
							rejected.reasons.length > 0 ? (
								<div className="stack-sm">
									{rejected.reasons.map(([reason, count]) => (
										<div className="between small" key={reason}>
											<span className="mono">{reason}</span>
											<span>{count}</span>
										</div>
									))}
								</div>
							) : (
								<div className="small muted">No reason codes observed in the last 100 orders.</div>
							)
						) : (
							<div className="small muted">Order history unavailable.</div>
						)}
						<p className="note mt-12">
							Fail-closed codes such as <span className="mono">QUOTE_STALE</span>,{" "}
							<span className="mono">LIQUIDITY_UNKNOWN</span> and{" "}
							<span className="mono">NO_SELL_ROUTE</span> are recorded by the API, not
							generated by this page.
						</p>
					</Panel>

					<Panel title="Operate safely" sub="links">
						<div className="row">
							<ButtonLink href="/operations" size="sm">
								Operations
							</ButtonLink>
							<ButtonLink href="/security" size="sm">
								Security
							</ButtonLink>
							<ButtonLink href="/ledger" size="sm">
								Activity
							</ButtonLink>
						</div>
					</Panel>
				</div>
			</div>
		</AppShell>
	);
}
