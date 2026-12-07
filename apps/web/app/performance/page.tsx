// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { EmptyState, ModeBadge, Unavailable, FixtureBadge } from "@/components/ops";
import { Badge, Panel, Stat } from "@/components/ui";
import {
	getPaperAttribution,
	getPaperPerformance,
	type AttributionRow,
	type PaperPerformance,
	type PerformanceStats,
} from "@/lib/account-api";
import { formatAmount, formatUsd, formatUsdPrice, shortAddress, ageLabel } from "@/lib/live-format";
import { holdTimeStat, isInsufficient, percentStat, statText } from "@/lib/performance-view";
import {
	getPaperFills,
	getPaperOrders,
	getPaperSnapshot,
	getStrategies,
	getStrategyPerformance,
	type PaperAccount,
	type PaperFillRecord,
	type PaperOrderRecord,
	type PaperResult,
	type PaperSnapshot,
	type StrategyPerformance,
} from "@/lib/paper-api";
import type { Strategy } from "@/lib/strategy-fixtures";

export const dynamic = "force-dynamic";

// The board's period segment, verbatim: 1M, 3M, 1Y, All.
const PERIODS: Array<{ key: string; label: string }> = [
	{ key: "30d", label: "1M" },
	{ key: "90d", label: "3M" },
	{ key: "1y", label: "1Y" },
	{ key: "all", label: "All" },
];

function markCountLabel(count: number) {
	return `${count} open mark${count === 1 ? "" : "s"} unknown`;
}

function statTone(value: string | null | undefined): "up" | "down" | undefined {
	if (isInsufficient(value)) return undefined;
	const n = Number(value);
	if (!Number.isFinite(n) || n === 0) return undefined;
	return n > 0 ? "up" : "down";
}

/** A USD stat the API could define, formatted; insufficient and unknown stay words. */
function usdStat(value: string | null | undefined): string {
	const text = statText(value);
	return text === "insufficient data" || text === "—" ? text : formatUsd(text);
}

// The board's performance cards: label, then one 22 px figure. A stat the ledger
// cannot define says so in words and is never styled as a number.
function StatsGrid({ stats }: { stats: PerformanceStats | null | undefined }) {
	const rows: Array<{ label: string; value: string; tone?: "up" | "down" }> = [
		{ label: "Profit factor", value: statText(stats?.profit_factor) },
		{
			label: "Expectancy",
			value: usdStat(stats?.expectancy_usd),
			tone: statTone(stats?.expectancy_usd),
		},
		{
			label: "Max drawdown",
			value: percentStat(stats?.max_drawdown_pct),
			tone: isInsufficient(stats?.max_drawdown_pct) ? undefined : "down",
		},
		{ label: "Average win", value: usdStat(stats?.avg_win_usd), tone: statTone(stats?.avg_win_usd) },
		{
			label: "Average loss",
			value: usdStat(stats?.avg_loss_usd),
			tone: statTone(stats?.avg_loss_usd),
		},
		{ label: "Average hold", value: holdTimeStat(stats?.avg_hold_time_seconds) },
		{ label: "Sharpe", value: statText(stats?.sharpe_ratio), tone: statTone(stats?.sharpe_ratio) },
		{
			label: "Win rate",
			value: percentStat(stats?.win_rate_pct),
			tone: statTone(stats?.win_rate_pct),
		},
	];
	return (
		<div className="grid4">
			{rows.map((row) => (
				<div
					className="card"
					key={row.label}
					style={{ padding: "16px 18px", display: "grid", gap: 10 }}
				>
					<span className="label">{row.label}</span>
					<span
						className={row.tone}
						style={{ font: "600 22px/1 var(--font)", letterSpacing: "-0.03em" }}
					>
						{row.value}
					</span>
				</div>
			))}
		</div>
	);
}

function demoError<T>(mode: PaperSnapshot["mode"], message: string): PaperResult<T> {
	return { ok: false, mode, error: { code: "FIXTURE_DEMO_ERROR", message } };
}

export default async function PerformancePage({
	searchParams,
}: {
	searchParams: Promise<{ state?: string; window?: string; chain?: string }>;
}) {
	const { state, window: rawWindow, chain: rawChain } = await searchParams;
	const period = PERIODS.some((entry) => entry.key === rawWindow) ? rawWindow : undefined;
	const chain = rawChain?.trim() || undefined;
	const periodKey = period ?? "all";
	const snapshot = await getPaperSnapshot();
	const mode = snapshot.mode;
	const [ordersResult, fillsResult, performanceResult, attributionResult, strategiesResult] =
		await Promise.all([
			getPaperOrders(50),
			getPaperFills(50),
			getPaperPerformance(period, chain),
			getPaperAttribution(),
			getStrategies(),
		]);
	const performance: PaperPerformance | null = performanceResult.ok ? performanceResult.data : null;
	const attribution: AttributionRow[] = attributionResult.ok ? attributionResult.data : [];
	const strategies: Strategy[] = strategiesResult.ok ? strategiesResult.data : [];
	const strategyPerformance: Array<{ strategy: Strategy; result: PaperResult<StrategyPerformance> }> =
		await Promise.all(
			strategies.map(async (strategy) => ({
				strategy,
				result: await getStrategyPerformance(strategy.id, period),
			})),
		);
	const demo = mode === "fixture" ? state : undefined;
	const chainOptions = Array.from(
		new Set([...(performance?.by_token.map((row) => row.chain) ?? []), ...(chain ? [chain] : [])]),
	).sort();

	const accountResult =
		demo === "error"
			? demoError<PaperAccount>(mode, "Fixture demo: the paper account request failed.")
			: snapshot.account;
	const orderResult =
		demo === "error"
			? demoError<PaperOrderRecord[]>(mode, "Fixture demo: the orders request failed.")
			: demo === "empty"
				? { ok: true as const, mode, data: [] as PaperOrderRecord[] }
				: ordersResult;
	const fillResult =
		demo === "error"
			? demoError<PaperFillRecord[]>(mode, "Fixture demo: the fills request failed.")
			: demo === "empty"
				? { ok: true as const, mode, data: [] as PaperFillRecord[] }
				: fillsResult;

	const account = accountResult.ok ? accountResult.data : null;
	const fills = fillResult.ok ? fillResult.data : [];
	const marksUnknown = account?.marks_unknown ?? performance?.equity_usd === null;
	const unpricedCount = account?.unpriced_positions.length ?? 0;
	const withheldLabel =
		unpricedCount > 0 ? `equity unavailable — ${markCountLabel(unpricedCount)}` : "equity unavailable";
	const error = !accountResult.ok
		? accountResult.error
		: !orderResult.ok
			? orderResult.error
			: !fillResult.ok
				? fillResult.error
				: !performanceResult.ok
					? { code: performanceResult.code, message: performanceResult.message }
					: null;

	return (
		<AppShell active="performance">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">Overview / Performance</div>
					<h1>Performance</h1>
					<p className="sub">
						Paper account results exactly as the API returns them. Realized and unrealized
						values are server numbers; this page does not compute PnL, time-weight returns or
						an equity curve.
					</p>
				</div>
				<div className="page-actions">
					<ModeBadge mode={mode} />
					<form
						method="get"
						action="/performance"
						style={{ display: "flex", alignItems: "center", gap: 8 }}
					>
						{period && <input type="hidden" name="window" value={period} />}
						<label className="label" htmlFor="chain-filter">
							Chain
						</label>
						<select
							id="chain-filter"
							name="chain"
							className="select"
							defaultValue={chain ?? ""}
							style={{ width: 130 }}
						>
							<option value="">All chains</option>
							{chainOptions.map((name) => (
								<option key={name} value={name}>
									{name}
								</option>
							))}
						</select>
						<button className="btn" type="submit">
							Apply
						</button>
					</form>
					<Link className="btn" href="/ledger">
						Activity
					</Link>
					<Link className="btn" href="/reports">
						Export
					</Link>
				</div>
			</header>

			{error && (
				<div className="mb-12">
					<Unavailable
						title="Performance data unavailable"
						code={error.code}
						message={error.message}
						action={
							<Link className="small" href="/performance">
								Retry →
							</Link>
						}
					>
						Missing values stay <span className="mono">—</span>. No fixture rows replace a
						failed live read.
						{demo === "error" && " Fixture demo state ?state=error."}
					</Unavailable>
				</div>
			)}

			<section className="kpi-band mb-12" aria-label="Paper account performance">
				<Stat
					label="Equity"
					value={
						performance
							? formatUsd(performance.equity_usd)
							: account
								? formatUsd(account.equity_usd)
								: "—"
					}
					meta={marksUnknown ? withheldLabel : "PAPER · cash + known marks"}
				/>
				<Stat
					label="Cash"
					value={performance ? formatUsd(performance.cash_usd) : account ? formatUsd(account.cash_usd) : "—"}
					meta={performance ? "PAPER · ledger projection" : "account unavailable"}
				/>
				<Stat
					label="Realized"
					value={performance ? formatUsd(performance.realized_usd) : account ? formatUsd(account.realized_usd) : "—"}
					tone={performance && Number(performance.realized_usd) < 0 ? "err" : "ok"}
					meta={performance ? `PAPER · total ${formatUsd(performance.fees_usd)} fees paid` : "account unavailable"}
				/>
				<Stat
					label="Unrealized"
					value={
						performance
							? formatUsd(performance.unrealized_usd)
							: account
								? formatUsd(account.unrealized_usd)
								: "—"
					}
					tone={
						(performance?.unrealized_usd ?? account?.unrealized_usd) !== null &&
						(performance?.unrealized_usd ?? account?.unrealized_usd) !== undefined &&
						Number(performance?.unrealized_usd ?? account?.unrealized_usd) < 0
							? "err"
							: "ok"
					}
					meta={
						marksUnknown
							? `unrealized unavailable — ${
									unpricedCount > 0 ? markCountLabel(unpricedCount) : "open mark unknown"
								}`
							: "PAPER · known marks only"
					}
				/>
				<Stat
					label="Fills"
					value={performance ? String(performance.trades) : "—"}
					meta={performance ? "executions · PAPER" : "performance unavailable"}
				/>
				<Stat
					label="Closed trades"
					value={performance ? String(performance.wins + performance.losses) : "—"}
					meta={performance ? `${performance.win_rate_pct ?? "—"}% win rate · ${performance.wins}W ${performance.losses}L` : "performance unavailable"}
				/>
			</section>

			<div className="split">
				<div className="stack">
					<Panel
						title="Stats"
						sub={
							performance
								? `${performance.window ?? "all"} · ${performance.chain ?? "every chain"} · PAPER book`
								: "unavailable"
						}
						action={<Badge tone="ghost">LEDGER</Badge>}
						footer="Every figure is computed by the API from the same ledger projection as the series beside it. “insufficient data” means the ledger cannot define the stat; it is never a zero. The live book is a separate ledger and is not readable from this build."
					>
						<form method="get" action="/performance" className="seg" aria-label="Period">
							{chain && <input type="hidden" name="chain" value={chain} />}
							{PERIODS.map((entry) => (
								<button
									key={entry.key}
									type="submit"
									name="window"
									value={entry.key}
									className={entry.key === periodKey ? "on" : ""}
								>
									{entry.label}
								</button>
							))}
						</form>
						<div style={{ marginTop: 12 }}>
							{performance?.stats ? (
								<StatsGrid stats={performance.stats} />
							) : (
								<div className="note">
									{performanceResult.ok
										? "Stats unavailable: the API returned no stats for this read."
										: `${performanceResult.code}: ${performanceResult.message}`}
								</div>
							)}
						</div>
						{performance?.stats && (
							<div className="note" style={{ marginTop: 8 }}>
								{performance.stats.closed_trades} closed · {performance.stats.decided_trades}{" "}
								decided · {performance.window ?? "all"} window
							</div>
						)}
					</Panel>

					<Panel
						title="Realized by position"
						sub={performance ? `${performance.by_token.length} token rows · server projection` : "unavailable"}
						action={mode === "fixture" ? <FixtureBadge /> : <Badge tone="ghost">PAPER</Badge>}
						flush
						footer="Realized and unrealized values are carried by /api/v1/paper/performance; the UI only formats them."
					>
						{performance && performance.by_token.length > 0 ? (
							<div className="table-wrap">
								<table className="table compact">
									<thead>
										<tr>
											<th>Token</th>
											<th className="num">Realized</th>
											<th className="num">Unrealized</th>
											<th className="num col-hide-sm">Mark</th>
											<th className="num col-hide-sm">Value</th>
										</tr>
									</thead>
									<tbody>
										{performance.by_token.map((position) => (
											<tr key={`${position.chain}:${position.token_address}`}>
												<td>
													<Link href={`/tokens/${position.chain}/${position.token_address}`}>
														<span className="strong">{position.symbol}</span>
													</Link>
													<span className="sub" style={{ display: "block" }}>
														{position.chain} · {shortAddress(position.token_address)}
													</span>
												</td>
												<td className={`num ${Number(position.realized_usd) < 0 ? "err" : ""}`}>
													{formatUsd(position.realized_usd)}
												</td>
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
												<td className="num col-hide-sm">{formatUsdPrice(position.mark_usd)}</td>
												<td className="num col-hide-sm">{formatUsd(position.market_value_usd)}</td>
											</tr>
										))}
									</tbody>
								</table>
							</div>
						) : (
							<div className="panel-body">
								<EmptyState
									title={performance ? "No token results" : "Performance unavailable"}
									links={[{ href: "/positions", label: "Open positions" }]}
								>
									{performance
										? "No token has a realized or open result yet. Unknown values are never printed as zero."
										: "No token rows are rendered while the performance read fails."}
								</EmptyState>
							</div>
						)}
					</Panel>

					<Panel
						title="Recent fills"
						sub={fillResult.ok ? `${fills.length} · last 50` : "unavailable"}
						action={mode === "fixture" ? <FixtureBadge /> : undefined}
						flush
					>
						{fillResult.ok ? (
							fills.length > 0 ? (
								<div className="table-wrap">
									<table className="table compact">
										<thead>
											<tr>
												<th>Time</th>
												<th>Token</th>
												<th>Side</th>
												<th className="num">Quantity</th>
												<th className="num col-hide-sm">Notional</th>
												<th className="num col-hide-sm">Fee</th>
												<th className="col-hide-sm">Quote</th>
											</tr>
										</thead>
										<tbody>
											{fills.slice(0, 10).map((fill) => (
												<tr key={fill.id}>
													<td className="small mono">{fill.created_at.slice(0, 19)}Z</td>
													<td>
														<Link href={`/tokens/${fill.chain}/${fill.token_address}`}>
															{shortAddress(fill.token_address)}
														</Link>
													</td>
													<td>
														<Badge tone={fill.side === "buy" ? "ok" : "warn"}>{fill.side}</Badge>
													</td>
													<td className="num">{formatAmount(fill.quantity)}</td>
													<td className="num col-hide-sm">{formatUsd(fill.notional_usd)}</td>
													<td className="num col-hide-sm">{formatUsd(fill.fee_usd)}</td>
													<td className="col-hide-sm small">{fill.quote_kind}</td>
												</tr>
											))}
										</tbody>
									</table>
								</div>
							) : (
								<div className="panel-body">
									<EmptyState
										title="No fills yet"
										links={[{ href: "/markets", label: "Browse markets", primary: true }]}
									>
										Fills appear here after a paper order is accepted. Rejected orders stay in
										Activity with their reason codes.
									</EmptyState>
								</div>
							)
						) : (
							<div className="panel-body">
								<div className="note err">{fillResult.error.message}</div>
							</div>
						)}
					</Panel>
				</div>

				<div className="stack">
					<Panel
						title="Equity and drawdown"
						sub={performance ? `${performance.equity_series?.length ?? 0} server points · ${performance.source ?? "ledger"} · ${performance.window ?? "all"}` : "unavailable"}
						action={mode === "fixture" ? <FixtureBadge /> : <Badge tone="ghost">PAPER</Badge>}
						flush
					>
						{performance && (performance.equity_series?.length ?? 0) > 0 ? (
							<div className="panel-body">
								<svg viewBox="0 0 320 120" width="100%" height="120" role="img" aria-label="Equity and drawdown">
									<polyline
										fill="none"
										stroke="currentColor"
										strokeWidth="1.5"
										points={(() => {
											const series = performance.equity_series ?? [];
											const finite = series
												.map((p) => Number(p.value ?? p.equity_usd))
												.filter((n) => Number.isFinite(n));
											const min = finite.length ? Math.min(...finite) : 0;
											const max = finite.length ? Math.max(...finite) : 0;
											const span = max - min || 1;
											return series
												.map((point, index) => {
													const num = Number(point.value ?? point.equity_usd);
													if (!Number.isFinite(num)) return null;
													const x = (index / Math.max(1, series.length - 1)) * 320;
													const y = 100 - ((num - min) / span) * 80;
													return `${x},${y}`;
												})
												.filter((p): p is string => p !== null)
												.join(" ");
										})()}
									/>
								</svg>
								<div className="small muted mt-8">
									Source: {performance.source ?? "ledger"} · Window: {performance.window ?? "all"} · Mode:{" "}
									{mode === "fixture" ? "FIXTURE" : "live API"} · Complete: {String(performance.complete)} ·
									Win rate: {performance.win_rate_pct ?? "—"}% · Trades: {performance.trades}
								</div>
								{performance.reason && <div className="note err mt-8">{performance.reason}</div>}
							</div>
						) : (
							<div className="panel-body">
								<div className="note">
									{performance?.reason ?? "No server series available."}
								</div>
							</div>
						)}
					</Panel>

					<Panel
						title="Daily realized"
						sub="ledger groups · UTC days"
						action={<Badge tone="ghost">PAPER</Badge>}
						flush
					>
						{performance && performance.daily_realized.length > 0 ? (
							<div className="table-wrap">
								<table className="table compact">
									<thead><tr><th>Date</th><th className="num">Realized</th><th className="num">Fees</th></tr></thead>
									<tbody>
										{performance.daily_realized.map((day) => (
											<tr key={day.date}>
												<td className="mono small">{day.date}</td>
												<td className={`num ${Number(day.realized_usd) < 0 ? "err" : ""}`}>{formatUsd(day.realized_usd)}</td>
												<td className="num">{formatUsd(day.fees_usd)}</td>
											</tr>
										))}
									</tbody>
								</table>
							</div>
						) : (
							<div className="panel-body"><div className="note">No realized journal groups yet. The API does not store an equity snapshot series, so no equity curve is drawn.</div></div>
						)}
					</Panel>

					<Panel
						title="Attribution"
						sub="per token · share of absolute realized"
						action={<Badge tone="ghost">PAPER</Badge>}
						flush
					>
						{attribution.length > 0 ? (
							<div className="table-wrap">
								<table className="table compact">
									<thead><tr><th>Token</th><th className="num">Realized</th><th className="num">Share</th></tr></thead>
									<tbody>
										{attribution.map((row) => (
											<tr key={`${row.chain}:${row.token_address}`}>
												<td><Link href={`/tokens/${row.chain}/${row.token_address}`}>{row.symbol}</Link><span className="sub" style={{ display: "block" }}>{row.chain}</span></td>
												<td className={`num ${Number(row.realized_usd) < 0 ? "err" : ""}`}>{formatUsd(row.realized_usd)}</td>
												<td className="num">{row.share_pct === null ? "—" : `${row.share_pct}%`}</td>
											</tr>
										))}
									</tbody>
								</table>
							</div>
						) : (
							<div className="panel-body"><div className="note">No token attribution yet. Per-strategy performance is available from the strategy detail endpoint; this table is per token and shared-position attribution is not invented.</div></div>
						)}
					</Panel>

					<Panel
						title="By strategy"
						sub={`${strategies.length} strategies · each from its own fills`}
						action={<Badge tone="ghost">PAPER</Badge>}
						flush
						footer="A strategy's figures come from its own fills, never the whole account's. A dash is an unknown mark; “insufficient data” is a stat its ledger cannot define."
					>
						{strategyPerformance.length > 0 ? (
							<div className="table-wrap">
								<table className="table compact">
									<thead>
										<tr>
											<th>Strategy</th>
											<th className="num">Trades</th>
											<th className="num">Win rate</th>
											<th className="num">Realized</th>
											<th className="num col-hide-sm">Unrealized</th>
											<th className="num col-hide-sm">Fees</th>
										</tr>
									</thead>
									<tbody>
										{strategyPerformance.map(({ strategy, result }) => {
											const data = result.ok ? result.data : null;
											return (
												<tr key={strategy.id}>
													<td>
														<Link href={`/strategies/${strategy.id}`}>{strategy.name}</Link>
														<span className="sub" style={{ display: "block" }}>
															{strategy.chain} · {strategy.kind}
														</span>
													</td>
													{data ? (
														<>
															<td className="num">{data.trades}</td>
															<td className="num">
																{data.trades === 0
																	? "insufficient data"
																	: percentStat(data.win_rate_pct)}
															</td>
															<td
																className={`num ${Number(data.realized_pnl_usd) < 0 ? "err" : ""}`}
															>
																{formatUsd(data.realized_pnl_usd)}
															</td>
															<td className="num col-hide-sm">
																{data.unrealized_pnl_usd === null
																	? "insufficient data"
																	: formatUsd(data.unrealized_pnl_usd)}
															</td>
															<td className="num col-hide-sm">{formatUsd(data.fees_usd)}</td>
														</>
													) : (
														<td className="num" colSpan={5} title={result.ok ? undefined : result.error.message}>
															{result.ok ? "insufficient data" : result.error.code}
														</td>
													)}
												</tr>
											);
										})}
									</tbody>
								</table>
							</div>
						) : (
							<div className="panel-body">
								<EmptyState
									title="No strategies"
									links={[{ href: "/strategies", label: "Strategies" }]}
								>
									Per-strategy stats need a strategy. Nothing is invented for an empty list.
								</EmptyState>
							</div>
						)}
					</Panel>

					<Panel title="Population" sub="what the numbers above cover" action={mode === "fixture" ? <FixtureBadge /> : undefined}>
						<div className="small muted">
							<div>
								Account: <span className="mono">/api/v1/paper/account</span>
							</div>
							<div>
								Performance: <span className="mono">/api/v1/paper/performance</span> · attribution:{" "}
								<span className="mono">/api/v1/paper/attribution</span>
							</div>
							<div>
								Orders: <span className="mono">/api/v1/paper/orders?limit=50</span>
							</div>
							<div>
								Fills: <span className="mono">/api/v1/paper/fills?limit=50</span>
							</div>
							<div className="mt-8">
								Mode: <span className="mono">{mode === "fixture" ? "FIXTURE sample" : "live API"}</span>
							</div>
							<div>
								Latest fill:{" "}
								<span className="mono">
									{fills[0] ? `${ageLabel(fills[0].created_at)} ago` : "—"}
								</span>
							</div>
						</div>
					</Panel>
				</div>
			</div>
		</AppShell>
	);
}
