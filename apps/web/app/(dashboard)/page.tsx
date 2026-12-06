import Link from "next/link";

import { Value } from "@/components/brand/value";
import { AppShell } from "@/components/shell";
import { PositionTile } from "@/components/position-tile";
import { Badge, ButtonLink, Panel, TokenAvatar } from "@/components/ui";
import {
	getMarketOverview,
	getPaperAlerts,
	getPaperLimits,
	getPaperOrders,
	getPaperPerformance,
} from "@/lib/account-api";
import { asApiError, getChains, getLaunches, getMarkets, LAUNCH_WINDOW_MINUTES } from "@/lib/api";
import { killSwitchLevels, killSwitchScopeSummary } from "@/lib/kill-switch-copy";
import {
	getExecutionMode,
	type ExecutionMode,
	type SystemResult,
} from "@/lib/system-api";
import {
	ageLabel,
	changeText,
	changeTone,
	formatAmount,
	formatUsd,
	formatUsdPrice,
	initials,
	shortAddress,
	sourceLabel,
} from "@/lib/live-format";
import { fixtureEquitySeries } from "@/lib/dashboard-fixtures";
import { positionToTile } from "@/lib/position-tile-view";
import {
	fixturePaperAccountComplete,
	fixturePaperAccountFlat,
	fixturePaperAccountMany,
	fixturePaperAccountSingle,
	fixturePaperAccountUnpricedSource,
	getKillSwitch,
	getPaperSnapshot,
	getStrategies,
} from "@/lib/paper-api";
import { DashboardKillSwitchCard } from "./kill-switch-card";

type Failure = {
	ok: false;
	code?: string;
	message?: string;
	error?: { code: string; message: string };
};

function failure(result: Failure) {
	const code = result.code ?? result.error?.code ?? "UNAVAILABLE";
	const message = result.message ?? result.error?.message ?? "The read is unavailable.";
	return (
		<div className="note">
			<Badge tone="warn">{code}</Badge> {message}
		</div>
	);
}

/** Plots only points the caller supplied with a numeric value; a null point is skipped. */
function EquitySeries({ points }: { points: { t: string; value: string | null }[] }) {
	const finite = points
		.map((point) => (point.value === null ? Number.NaN : Number(point.value)))
		.filter((value) => Number.isFinite(value));
	if (finite.length === 0) {
		return <div className="note">No numeric point was returned; nothing is drawn.</div>;
	}
	const min = Math.min(...finite);
	const max = Math.max(...finite);
	const span = max - min || 1;
	const segments = points
		.map((point, index) => {
			const value = point.value === null ? Number.NaN : Number(point.value);
			if (!Number.isFinite(value)) return null;
			const x = (index / Math.max(1, points.length - 1)) * 320;
			const y = 100 - ((value - min) / span) * 80;
			return `${x},${y}`;
		})
		.filter((segment): segment is string => segment !== null)
		.join(" ");
	return (
		<svg
			viewBox="0 0 320 120"
			width="100%"
			height="120"
			role="img"
			aria-label={`Equity history, ${points.length} server points, paper mode`}
		>
			<polyline fill="none" stroke="currentColor" strokeWidth="1.5" points={segments} />
			<text className="axis-text" x="2" y="116">
				{points[0]?.t.slice(0, 10)}
			</text>
			<text className="axis-text" x="230" y="116">
				{points[points.length - 1]?.t.slice(0, 10)}
			</text>
		</svg>
	);
}

function SectionBadge({ mode }: { mode: SystemResult<ExecutionMode> }) {
	if (!mode.ok) {
		return (
			<Badge
				tone="warn"
				title={`Execution mode unavailable · ${mode.error.code}: ${mode.error.message}`}
			>
				UNKNOWN
			</Badge>
		);
	}
	return (
		<Badge
			tone={mode.data === "live" ? "info" : "ghost"}
			title={`Execution mode · ${mode.data} · derived by the API`}
		>
			{mode.data.toUpperCase()}
		</Badge>
	);
}

// Prose uses the same server value the badges render, and says nothing when the
// server reported no mode: a sentence must not assert a mode the page cannot know.
function modeNote(mode: SystemResult<ExecutionMode>) {
	return mode.ok ? ` · ${mode.data}` : "";
}

function money(value: string | null | undefined, signed = false) {
	if (value === null || value === undefined || value === "") return "—";
	const amount = Number(value);
	if (!Number.isFinite(amount)) return "—";
	return signed && amount > 0 ? `+${formatUsd(String(amount))}` : formatUsd(String(amount));
}

// The window is the query the panel sends, so the copy cannot drift from it.
function windowLabel(minutes: number) {
	return minutes % 60 === 0 ? `${minutes / 60}h` : `${minutes}m`;
}

function markCountLabel(count: number) {
	return `${count} open mark${count === 1 ? "" : "s"} unknown`;
}

export default async function DashboardPage({
	searchParams,
}: {
	searchParams: Promise<{ state?: string }>;
}) {
	const { state } = await searchParams;
	const [
		snapshot,
		strategies,
		marketsOutcome,
		launchesOutcome,
		chainsOutcome,
		limits,
		alerts,
		orders,
		overview,
		executionMode,
		killSwitchResult,
		performance,
	] = await Promise.all([
			getPaperSnapshot(),
			getStrategies(),
			getMarkets({ limit: 5, sort: "trending" })
				.then((list) => ({ ok: true as const, list }))
				.catch((error: unknown) => ({ ok: false as const, error: asApiError(error) })),
			getLaunches({ limit: 3, maxPairAgeMinutes: LAUNCH_WINDOW_MINUTES })
				.then((list) => ({ ok: true as const, list }))
				.catch((error: unknown) => ({ ok: false as const, error: asApiError(error) })),
			getChains()
				.then((rows) => ({ ok: true as const, rows }))
				.catch((error: unknown) => ({ ok: false as const, error: asApiError(error) })),
			getPaperLimits(),
			getPaperAlerts(),
			getPaperOrders(5),
			getMarketOverview(),
			getExecutionMode(),
			getKillSwitch(),
			getPaperPerformance(),
		]);

	const live = snapshot.mode === "live";
	// Deterministic composition states for fixture screenshots and tests. Live mode always
	// renders the API's answer; a demo flag never masks a real outage.
	const demo = live ? undefined : state;
	const performanceRead =
		demo === "series-unavailable"
			? {
					ok: false as const,
					code: "FIXTURE_DEMO_SERIES_ERROR",
					message: "Fixture demo: the performance series read failed.",
				}
			: performance;
	// The series is plotted exactly as the server sent it. In fixture mode a labelled
	// sample series keeps the chart reachable; a live read with no series stays empty.
	const seriesFailed = demo === "series-unavailable" || (live && !performanceRead.ok);
	const seriesError = performanceRead.ok ? null : performanceRead;
	const serverSeries = performanceRead.ok
		? (performanceRead.data.equity_series ?? performanceRead.data.series?.equity ?? [])
		: [];
	const equityPoints: { t: string; value: string | null }[] = live
		? serverSeries.map((point) => {
				const raw: unknown =
					point.value ?? ("equity_usd" in point ? point.equity_usd : undefined);
				return { t: point.t, value: typeof raw === "string" ? raw : null };
			})
		: fixtureEquitySeries.map((point) => ({ t: point.t, value: point.value }));
	const demoAccount =
		demo === "complete"
			? fixturePaperAccountComplete
			: demo === "flat"
				? fixturePaperAccountFlat
				: demo === "many"
					? fixturePaperAccountMany
					: demo === "single"
						? fixturePaperAccountSingle
						: demo === "unpriced-source"
							? fixturePaperAccountUnpricedSource
							: null;
	const accountResult =
		demoAccount === null
			? snapshot.account
			: { ok: true as const, mode: snapshot.mode, data: demoAccount };
	const account = accountResult.ok ? accountResult.data : null;
	const positions = account?.positions ?? [];
	const unpricedCount = account?.unpriced_positions.length ?? 0;
	const strategyRows = strategies.ok ? strategies.data : [];
	const marketRows = marketsOutcome.ok ? marketsOutcome.list.rows.slice(0, 5) : [];
	const marketSource = marketsOutcome.ok ? marketsOutcome.list.source : null;
	const marketStale = marketsOutcome.ok ? marketsOutcome.list.stale : false;
	const chainRows = chainsOutcome.ok ? chainsOutcome.rows : [];
	const launchRows = launchesOutcome.ok ? launchesOutcome.list.rows.slice(0, 3) : [];
	const trendingRows = marketRows.slice(0, 3);
	const trendingScope = marketsOutcome.ok ? marketsOutcome.list.sort_semantics : null;
	const labelFor = (id: string) => chainRows.find((chain) => chain.id === id)?.name ?? id;
	const limitRows = limits.ok ? limits.data : null;
	const alertRows = alerts.ok ? alerts.data.alerts : [];
	const orderRows = orders.ok ? orders.data : [];
	const chainTotal = overview.ok ? overview.data.totals.chains : chainRows.length;
	const chainCovered = overview.ok ? overview.data.totals.covered : null;
	// The switch is read on its own so the card keeps the API's level list even when the
	// limits read fails; the fixture build answers a released state, never a guess.
	const killSwitch = killSwitchResult.ok ? killSwitchResult.data : null;
	const killSwitchError = killSwitchResult.ok ? null : killSwitchResult.error.message;
	// The levels come from the response. An empty list stays empty so the copy says the
	// read did not report them instead of printing a dangling plural.
	const killSwitchScope = killSwitch ? killSwitchScopeSummary(killSwitch.scopes) : null;
	const killSwitchMeta = killSwitch
		? killSwitchLevels(killSwitch.scopes).length > 0
			? `${killSwitchScope} levels`
			: killSwitchScope
		: "switch state unavailable";

	return (
		<AppShell active="dashboard">
			<section className="summary" aria-label="Portfolio summary">
				<div>
					<span className="label">Portfolio value</span>
					<div className="row">
						<span className="v xl">{account?.equity_usd ? formatUsd(account.equity_usd) : "—"}</span>
					</div>
					<small>
						{snapshot.mode.toUpperCase()} · cash {account ? money(account.cash_usd) : "—"}
						{unpricedCount > 0 ? ` · ${unpricedCount} holding${unpricedCount === 1 ? "" : "s"} unpriced` : ""}
					</small>
				</div>
				<div>
					<span className="label">Open P&amp;L</span>
					<span className={`v ${account?.unrealized_usd && Number(account.unrealized_usd) < 0 ? "down" : account?.unrealized_usd ? "up" : ""}`}>
						{account ? money(account.unrealized_usd, true) : "—"}
					</span>
					<small>
						{account
							? `Unrealized · ${Math.max(0, positions.length - unpricedCount)} of ${positions.length} marked`
							: "Account unavailable"}
					</small>
				</div>
				<div>
					<span className="label">Realized today</span>
					<span className={`v ${performanceRead.ok && Number(performanceRead.data.realized_usd) < 0 ? "down" : performanceRead.ok && Number(performanceRead.data.realized_usd) > 0 ? "up" : ""}`}>
						{performanceRead.ok ? money(performanceRead.data.realized_usd, true) : "—"}
					</span>
					<small>{performanceRead.ok ? `${performanceRead.data.trades ?? "—"} paper-filled exits` : "Performance unavailable"}</small>
				</div>
				<div>
					<span className="label">24h change</span>
					<span className="v">—</span>
					<small>24h portfolio change not reported</small>
				</div>
				<div>
					<span className="label">Win rate · 30d</span>
					<span className="v">{performanceRead.ok ? (performanceRead.data.win_rate_pct ?? "—") : "—"}</span>
					<small>
						{performanceRead.ok
							? `${performanceRead.data.wins ?? "—"} of ${performanceRead.data.trades ?? "—"} closed`
							: "Performance unavailable"}
					</small>
				</div>
			</section>

			<div className="two" style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr)", gap: 16 }}>
				<div className="col" style={{ display: "grid", gap: 16 }}>
					<div className="card pv">
						<div className="top2">
							<span className="label" style={{ font: "500 11px/1 var(--font)", letterSpacing: ".04em", textTransform: "uppercase", color: "var(--text-3)" }}>Portfolio value</span>
							<div className="seg" style={{ marginLeft: "auto" }}>
								<button type="button">1D</button>
								<button type="button" className="on">1W</button>
								<button type="button">1M</button>
								<button type="button">1Y</button>
								<button type="button">All</button>
							</div>
						</div>
						<div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
							<span className="big">{account?.equity_usd ? formatUsd(account.equity_usd) : "—"}</span>
						</div>
						{seriesFailed ? (
							<div className="note err">
								<Badge tone="warn">{seriesError?.code ?? "UNAVAILABLE"}</Badge> {seriesError?.message}
							</div>
						) : equityPoints.length === 0 ? (
							<div className="note">No equity points reported. No line is drawn from an empty series.</div>
						) : (
							<EquitySeries points={equityPoints} />
						)}
					</div>

					<div className="card">
						<div className="card-hd">
							<h3>Holdings</h3>
							<span className="badge">{positions.length}</span>
						</div>
						{!accountResult.ok ? (
							failure(accountResult)
						) : positions.length === 0 ? (
							<div className="note">The paper account is flat. No holdings to display.</div>
						) : (
							<div className="tw">
								<table className="tbl" aria-label="Holdings">
									<thead>
										<tr>
											<th>Asset</th>
											<th className="num">Balance</th>
											<th className="num">Value</th>
											<th className="num">Avg entry</th>
											<th className="num">Mark</th>
											<th className="num">P&amp;L</th>
											<th className="num">Share</th>
											<th className="num">Liquidity</th>
										</tr>
									</thead>
									<tbody>
										{positions.map((position) => {
											const asset = account?.by_asset.find(
												(row) => row.chain === position.chain && row.token_address === position.token_address,
											);
											const share = asset?.share_pct == null ? "—" : `${asset.share_pct}%`;
											const pnl = position.unrealized_usd;
											const costBasis =
												Number(position.avg_cost_usd) * Number(position.quantity);
											const pnlPct =
												position.unrealized_usd !== null && costBasis !== 0
													? (Number(position.unrealized_usd) / costBasis) * 100
													: null;
											return (
												<tr key={`${position.chain}:${position.token_address}`}>
													<td>
														<Link className="row" href={`/tokens/${position.chain}/${position.token_address}`} style={{ display: "inline-flex", alignItems: "center", gap: 8, textDecoration: "none", color: "inherit" }}>
															<TokenAvatar size="sm">{initials(position.symbol)}</TokenAvatar>
															<span>
																<span className="strong">{position.symbol}</span>
																<span className="sub" style={{ display: "block" }}>{position.chain}</span>
															</span>
														</Link>
													</td>
													<td className="num mono">{position.quantity}</td>
													<td className="num mono">{money(position.market_value_usd)}</td>
													<td className="num mono">{money(position.avg_cost_usd)}</td>
													<td className="num mono">{money(position.mark_price_usd)}</td>
													<td className="num mono">
														{pnl === null ? (
															"—"
														) : (
															<span style={{ display: "grid", gap: 2, justifyItems: "end" }}>
																<span className={Number(pnl) < 0 ? "down" : "up"}>{money(pnl, true)}</span>
																<span className={pnlPct !== null && pnlPct < 0 ? "down" : "up"} style={{ fontSize: 11 }}>
																	{pnlPct === null ? "—" : `${pnlPct >= 0 ? "+" : ""}${pnlPct.toFixed(1)}%`}
																</span>
															</span>
														)}
													</td>
													<td className="num mono">{share}</td>
													<td className="num mono">—</td>
												</tr>
											);
										})}
									</tbody>
								</table>
							</div>
						)}
					</div>
				</div>
			</div>

			<div className="split">
				<div className="stack">
					<Panel
						title="Open positions"
						sub={`${positions.length} from the ledger${modeNote(executionMode)}`}
						action={<><SectionBadge mode={executionMode} /><ButtonLink href="/positions" size="sm">All positions</ButtonLink></>}
						flush
					>
						{!accountResult.ok ? (
							<div className="panel-body">{failure(accountResult)}</div>
						) : positions.length === 0 ? (
							<div className="panel-body">
								<div className="note">
									<strong>The paper account is flat.</strong> Browse a market and place a paper
									order to open the first position. Unknown values stay —.
								</div>
								<div className="row mt-12">
									<ButtonLink href="/markets" variant="primary">Browse markets</ButtonLink>
								</div>
							</div>
						) : (
							<div className="table-wrap">
								<table className="table">
									<thead>
										<tr>
											<th>Token</th>
											<th className="col-hide-sm">Chain</th>
											<th className="num">Quantity</th>
											<th className="num">Mark</th>
											<th className="num">Value</th>
											<th className="num">Unrealized</th>
											<th className="col-hide-sm">Source</th>
										</tr>
									</thead>
									<tbody>
										{positions.map((position) => (
											<tr key={`${position.chain}:${position.token_address}`}>
												<td>
													<Link className="row" href={`/tokens/${position.chain}/${position.token_address}`}>
														<TokenAvatar size="sm">{initials(position.symbol)}</TokenAvatar>
														<span>
															<span className="strong">{position.symbol}</span>
															<span className="sub" style={{ display: "block" }}>
																{shortAddress(position.token_address)}
															</span>
														</span>
													</Link>
												</td>
												<td className="col-hide-sm">{position.chain}</td>
												<td className="num mono">{formatAmount(position.quantity)}</td>
												<td className="num mono">{formatUsdPrice(position.mark_usd)}</td>
												<td className="num mono">{money(position.market_value_usd)}</td>
												<td className={`num mono ${position.unrealized_usd && Number(position.unrealized_usd) < 0 ? "err" : ""}`}>
													{position.unrealized_usd === null ? "—" : money(position.unrealized_usd, true)}
												</td>
												<td className="col-hide-sm small">
													{position.source ? `${sourceLabel(position.source.name)} · ${ageLabel(position.source.observed_at)}` : "—"}
												</td>
											</tr>
										))}
									</tbody>
								</table>
							</div>
						)}
						{positions.length > 0 && (
							<div className="panel-body">
								<div className="between mb-8">
									<span className="strong">9-zone tiles from the server view model</span>
									<span className="small muted">
										chart, ladder and trail stay empty — the API does not return them
									</span>
								</div>
								<div className="grid cols-2 tiles" data-testid="dashboard-position-tiles">
									{positions.map((position) => (
										<PositionTile position={positionToTile(position)} key={`${position.chain}:${position.token_address}`} />
									))}
								</div>
							</div>
						)}
					</Panel>

					<Panel
						title="Strategies"
						sub={`${strategyRows.filter((row) => row.status === "active").length} active · scheduler-owned`}
						action={<><SectionBadge mode={executionMode} /><ButtonLink href="/strategies" size="sm">All strategies</ButtonLink></>}
						flush
					>
						{!strategies.ok ? (
							<div className="panel-body">{failure(strategies)}</div>
						) : strategyRows.length === 0 ? (
							<div className="panel-body">
								<div className="note">
									No strategies yet. The platform ships no alpha; create a rule set or draw a
									graph, then watch it run{modeNote(executionMode)}.
								</div>
								<div className="row mt-12">
									<ButtonLink href="/strategies" variant="primary">Create a strategy</ButtonLink>
								</div>
							</div>
						) : (
							<div className="stack-sm">
								{strategyRows.slice(0, 5).map((strategy) => (
									<div className="list-row" key={strategy.id} style={{ padding: "9px 12px" }}>
										<Badge tone={strategy.status === "active" ? "ok" : "warn"}>{strategy.status}</Badge>
										<span className="grow">
											<Link className="title" href={`/strategies/${strategy.id}`}>{strategy.name}</Link>
											<span className="sub">
												{strategy.kind} · {strategy.token_symbol} · {strategy.chain}
											</span>
										</span>
										<span className="small muted">
											{strategy.last_run_at ? `last ${ageLabel(strategy.last_run_at)}` : "never run"}
										</span>
									</div>
								))}
							</div>
						)}
					</Panel>

					<Panel
						title="Account history"
						sub={
							live
								? performanceRead.ok
									? `${serverSeries.length} server points · ${performanceRead.data.source ?? "ledger"}`
									: "series unavailable"
								: `${equityPoints.length} fixture sample points`
						}
						action={
							seriesFailed ? (
								<Badge tone="warn">{seriesError?.code ?? "UNAVAILABLE"}</Badge>
							) : !live ? (
								// A data-source label, not a mode: the sub line already says these are
								// fixture sample points, and `the dashboard asserts no execution mode of
								// its own` pins every panel badge to UNKNOWN, FIXTURE or LIVE API.
								<Badge tone="ghost">FIXTURE</Badge>
							) : performanceRead.ok ? (
								<Badge tone="ghost">LIVE API</Badge>
							) : (
								<Badge tone="warn">{seriesError?.code ?? "UNAVAILABLE"}</Badge>
							)
						}
						flush
						footer={
							live
								? "Every point is a server equity snapshot. No bucket is filled in by the browser."
								: "Sample points for the fixture build only. A live deployment reads the server series."
						}
					>
						{seriesFailed ? (
							<div className="panel-body">
								<div className="note err">
									<Badge tone="warn">{seriesError?.code ?? "UNAVAILABLE"}</Badge> {seriesError?.message}
									No equity point is substituted for a failed read.
								</div>
							</div>
						) : equityPoints.length === 0 ? (
							<div className="panel-body">
								<div className="note">
									{performanceRead.ok ? performanceRead.data.reason : "No server series available."} No line is drawn
									from an empty series.
								</div>
							</div>
						) : (
							<div className="panel-body">
								<EquitySeries points={equityPoints} />
								<div className="table-wrap mt-8">
									<table className="table compact">
										<caption className="sr-only">Equity history points</caption>
										<thead>
											<tr>
												<th scope="col">Bucket</th>
												<th scope="col" className="num">Equity</th>
											</tr>
											</thead>
										<tbody>
											{equityPoints.map((point) => (
												<tr key={point.t}>
													<td className="mono">{point.t.slice(0, 16).replace("T", " ")}</td>
													<td className="num mono">{point.value === null ? "—" : formatUsd(point.value)}</td>
												</tr>
											))}
										</tbody>
									</table>
								</div>
							</div>
						)}
					</Panel>
				</div>

				<div className="stack">
					<Panel
						title="Server limits"
						sub={
							limitRows ? `configured${modeNote(executionMode)}` : "limits unavailable"
						}
						action={<><SectionBadge mode={executionMode} /><ButtonLink href="/risk" size="sm">Risk</ButtonLink></>}
					>
						{!limits.ok ? (
							failure(limits)
						) : limitRows ? (
							<div className="stack-sm">
								<div className="between small"><span>Max order</span><span className="mono">{formatUsd(limitRows.max_order_usd)}</span></div>
								<div className="between small"><span>Max position</span><span className="mono">{formatUsd(limitRows.max_position_usd)}</span></div>
								<div className="between small"><span>Max open positions</span><span className="mono">{limitRows.max_open_positions}</span></div>
								<div className="between small"><span>Daily loss cap</span><span className="mono">{formatUsd(limitRows.max_daily_loss_usd)}</span></div>
								<div className="between small"><span>Paper fee</span><span className="mono">{limitRows.paper_fee_bps} bps</span></div>
							</div>
						) : null}
					</Panel>

					<Panel
						title="Kill switch"
						sub="one persisted flag · two levels"
						action={<ButtonLink href="/risk" size="sm">Risk</ButtonLink>}
					>
						<DashboardKillSwitchCard initial={killSwitch} initialError={killSwitchError} />
					</Panel>

					<Panel
						title="Alerts"
						sub={alerts.ok ? `${alertRows.length} derived` : "unavailable"}
						action={<><SectionBadge mode={executionMode} /><ButtonLink href="/alerts" size="sm">All</ButtonLink></>}
						flush
					>
						{!alerts.ok ? (
							<div className="panel-body">{failure(alerts)}</div>
						) : alertRows.length === 0 ? (
							<div className="panel-body">
								<div className="note">No alerts. Reconciliation, marks and rejected orders are clean.</div>
							</div>
						) : (
							alertRows.slice(0, 4).map((alert) => (
								<div className="list-row" style={{ padding: "9px 12px" }} key={alert.id}>
									<Badge tone={alert.severity === "critical" ? "err" : alert.severity === "warning" ? "warn" : "ghost"}>
										{alert.severity}
									</Badge>
									<span className="grow">
										<span className="title">{alert.title}</span>
										<span className="sub">{alert.detail}</span>
									</span>
								</div>
							))
						)}
					</Panel>

					<Panel
						title="Market watch"
						sub={
							!marketsOutcome.ok
								? "markets unavailable"
								: marketStale
									? "stale source"
									: `${sourceLabel(marketSource?.name)} · ${ageLabel(marketSource?.observed_at)}`
						}
						action={<><SectionBadge mode={executionMode} /><ButtonLink href="/markets" size="sm">Markets</ButtonLink></>}
						flush
					>
						{!marketsOutcome.ok ? (
							<div className="panel-body">{failure(marketsOutcome)}</div>
						) : (
						<div className="table-wrap">
							<table className="table compact">
								<thead>
									<tr><th>Token</th><th className="num">Price</th><th className="num col-hide-sm">24h</th><th className="num col-hide-sm">Liquidity</th></tr>
								</thead>
								<tbody>
									{marketRows.map((row) => (
										<tr key={`${row.chain}:${row.pair_address}`}>
											<td>
												<Link href={`/tokens/${row.chain}/${row.base_token}`}>
													<span className="strong">{row.symbol}</span>
													<span className="sub" style={{ display: "block" }}>{row.chain}</span>
												</Link>
											</td>
											<td className="num mono">{formatUsdPrice(row.price_usd)}</td>
											<td className={`num mono col-hide-sm ${changeTone(row.price_change_h24)}`}>{changeText(row.price_change_h24)}</td>
											<td className="num mono col-hide-sm">{row.liquidity_usd ? formatUsd(row.liquidity_usd) : "—"}</td>
										</tr>
									))}
								</tbody>
							</table>
						</div>
						)}
					</Panel>

					<Panel
						title="Chains"
						sub={chainCovered === null ? `${chainTotal} registered` : `${chainCovered}/${chainTotal} with fresh data`}
						action={<><SectionBadge mode={executionMode} /><ButtonLink href="/chains" size="sm">Coverage</ButtonLink></>}
					>
						{!chainsOutcome.ok ? (
							failure(chainsOutcome)
						) : (
							<div className="note">
								Market observation, quote ladders and candle capability are per-chain. A chain
								with no data is reported as <span className="mono">no_data</span>, never zero.
								{overview.ok ? ` ${overview.data.totals.snapshots} persisted snapshots.` : ""}
							</div>
						)}
						<div className="row mt-12">
							<ButtonLink href="/chains" size="sm">Chain registry</ButtonLink>
							<ButtonLink href="/integrations" size="sm">Providers</ButtonLink>
						</div>
					</Panel>
				</div>
			</div>

			<Panel
				title="Recent paper orders"
				sub={orders.ok ? `${orderRows.length} newest` : "unavailable"}
				action={<><SectionBadge mode={executionMode} /><ButtonLink href="/ledger" size="sm">Activity</ButtonLink></>}
				flush
				footer="Orders are append-only evidence. A rejection carries its reason code; it is never shown as a fill."
			>
				{!orders.ok ? (
					<div className="panel-body">{failure(orders)}</div>
				) : orderRows.length === 0 ? (
					<div className="panel-body"><div className="note">No paper orders yet.</div></div>
				) : (
					<div className="table-wrap">
						<table className="table">
							<thead><tr><th>Side</th><th>Token</th><th className="num">Amount</th><th>Status</th><th className="col-hide-sm">Reason</th><th className="col-hide-sm">Age</th></tr></thead>
							<tbody>
								{orderRows.map((order) => (
									<tr key={order.id}>
										<td><Badge tone={order.side === "buy" ? "info" : "default"}>{order.side}</Badge></td>
										<td><Link href={`/tokens/${order.chain}/${order.token_address}`}>{order.chain} · {shortAddress(order.token_address)}</Link></td>
										<td className="num mono">{formatUsd(order.amount_usd)}</td>
										<td><Badge tone={order.status === "filled" ? "ok" : order.status === "rejected" ? "err" : "warn"}>{order.status}</Badge></td>
										<td className="col-hide-sm small">{order.reason ?? "—"}</td>
										<td className="col-hide-sm small">{ageLabel(order.created_at)}</td>
									</tr>
								))}
							</tbody>
						</table>
					</div>
				)}
			</Panel>
		</AppShell>
	);
}
