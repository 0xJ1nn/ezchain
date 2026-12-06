import Link from "next/link";

import { AppShell } from "@/components/shell";
import { Badge, TokenAvatar } from "@/components/ui";
import {
	getPaperAlerts,
	getPaperLimits,
	getPaperPerformance,
} from "@/lib/account-api";
import { asApiError, getChains, getMarkets } from "@/lib/api";
import { getExecutionMode } from "@/lib/system-api";
import {
	changeText,
	changeTone,
	formatUsd,
	formatUsdPrice,
	initials,
} from "@/lib/live-format";
import { fixtureEquitySeries } from "@/lib/dashboard-fixtures";
import { HomeKillSwitch } from "./home-kill-switch";
import {
	fixturePaperAccountComplete,
	fixturePaperAccountFlat,
	fixturePaperAccountMany,
	fixturePaperAccountSingle,
	fixturePaperAccountUnpricedSource,
	getKillSwitch,
	getPaperSnapshot,
} from "@/lib/paper-api";
import type { MarketRow } from "@/lib/api";
import type { PaperPosition } from "@/lib/paper-api";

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
			data-testid="equity-series"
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

const RANGES = ["1D", "1W", "1M", "1Y", "All"] as const;
type Range = (typeof RANGES)[number];
const RANGE_MS: Record<Exclude<Range, "All">, number> = {
	"1D": 24 * 60 * 60 * 1000,
	"1W": 7 * 24 * 60 * 60 * 1000,
	"1M": 30 * 24 * 60 * 60 * 1000,
	"1Y": 365 * 24 * 60 * 60 * 1000,
};

/**
 * The board's range control selects the window that ends at the newest report. The window
 * is measured on the series' own clock (the last point), not on the wall clock, so a
 * fixture captured on another day still draws the same window. One point before the
 * window is kept so the line has a start; a single point cannot draw a line.
 */
function sliceRange(
	points: { t: string; value: string | null }[],
	range: Range,
): { t: string; value: string | null }[] {
	if (range === "All" || points.length === 0) return points;
	const times = points
		.map((point) => Date.parse(point.t))
		.filter((time) => Number.isFinite(time));
	if (times.length === 0) return points;
	const start = Math.max(...times) - RANGE_MS[range];
	const kept = points.filter((point) => {
		const time = Date.parse(point.t);
		return Number.isFinite(time) && time >= start;
	});
	if (kept.length >= 2) return kept;
	const firstKept = points.findIndex((point) => kept.includes(point));
	return firstKept > 0 ? points.slice(firstKept - 1) : kept;
}

function money(value: string | null | undefined, signed = false) {
	if (value === null || value === undefined || value === "") return "—";
	const amount = Number(value);
	if (!Number.isFinite(amount)) return "—";
	return signed && amount > 0 ? `+${formatUsd(String(amount))}` : formatUsd(String(amount));
}

export default async function DashboardPage({
	searchParams,
}: {
	searchParams: Promise<{ state?: string; range?: string }>;
}) {
	const { state, range } = await searchParams;
	const activeRange: Range = RANGES.includes(range as Range) ? (range as Range) : "1W";
	const [
		snapshot,
		marketsOutcome,
		chainsOutcome,
		limits,
		alerts,
		killSwitchResult,
		performance,
		executionMode,
	] = await Promise.all([
		getPaperSnapshot(),
		getMarkets({ limit: 100, sort: "trending" })
			.then((list) => ({ ok: true as const, list }))
			.catch((error: unknown) => ({ ok: false as const, error: asApiError(error) })),
		getChains()
			.then((rows) => ({ ok: true as const, rows }))
			.catch((error: unknown) => ({ ok: false as const, error: asApiError(error) })),
		getPaperLimits(),
		getPaperAlerts(),
		getKillSwitch(),
		getPaperPerformance(),
		getExecutionMode(),
	]);

	const live = snapshot.mode === "live";
	// The board's summary names the account mode. That is the API's execution mode, not the
	// data mode: a fixture copy never claims paper, and a missing probe says so.
	const modeLabel = executionMode.ok
		? executionMode.data === "live"
			? "Live"
			: "Paper"
		: "Mode unknown";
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
	const rangedPoints = sliceRange(equityPoints, activeRange);
	const rangedValues = rangedPoints
		.map((point) => (point.value === null ? Number.NaN : Number(point.value)))
		.filter((value) => Number.isFinite(value));
	const seriesDelta =
		rangedValues.length >= 2
			? rangedValues[rangedValues.length - 1] - rangedValues[0]
			: null;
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
	const marketRows = marketsOutcome.ok ? marketsOutcome.list.rows : [];
	const chainRows = chainsOutcome.ok ? chainsOutcome.rows : [];
	const labelFor = (id: string) => chainRows.find((chain) => chain.id === id)?.name ?? id;
	const limitRows = limits.ok ? limits.data : null;
	const alertRows = alerts.ok ? alerts.data.alerts : [];
	// The switch is read on its own so the card keeps the API's value even when the
	// limits read fails; the fixture build answers a released state, never a guess.
	const killSwitch = killSwitchResult.ok ? killSwitchResult.data : null;
	const marketFor = (position: PaperPosition): MarketRow | undefined =>
		marketRows.find(
			(row) =>
				row.chain === position.chain &&
				(row.base_token === position.token_address ||
					row.pair_address === position.token_address),
		);

	const equityUsd = account?.equity_usd == null ? null : Number(account.equity_usd);
	const knownEquity = equityUsd !== null && Number.isFinite(equityUsd) ? equityUsd : null;
	const cashUsd = account?.cash_usd == null ? null : Number(account.cash_usd);
	const knownCash = cashUsd !== null && Number.isFinite(cashUsd) ? cashUsd : null;
	const allocationByChain = (() => {
		const map = new Map<string, number>();
		for (const position of positions) {
			if (position.market_value_usd == null) continue;
			const value = Number(position.market_value_usd);
			if (!Number.isFinite(value)) continue;
			map.set(position.chain, (map.get(position.chain) ?? 0) + value);
		}
		const rows = [...map.entries()].map(([chain, value]) => ({
			key: chain,
			label: labelFor(chain),
			value,
			cash: false,
		}));
		// The board's allocation always carries cash as its own slice, labelled with the
		// account it settles in.
		if (knownCash !== null) {
			rows.push({ key: "cash", label: "Cash · paper USD", value: knownCash, cash: true });
		}
		return rows
			.map((row) => ({
				...row,
				pct:
					knownEquity !== null && knownEquity > 0
						? (row.value / knownEquity) * 100
						: null,
			}))
			.sort((a, b) => b.value - a.value);
	})();
	const allocationPalette = [
		"var(--text-1)",
		"var(--blue)",
		"var(--violet)",
		"var(--green)",
		"var(--amber)",
		"var(--text-3)",
	];
	const largestPosition =
		positions
			.filter(
				(position) =>
					position.market_value_usd !== null &&
					Number.isFinite(Number(position.market_value_usd)),
			)
			.sort((a, b) => Number(b.market_value_usd) - Number(a.market_value_usd))[0] ?? null;
	const largestPct = (() => {
		if (!largestPosition || !largestPosition.market_value_usd || knownEquity === null) {
			return null;
		}
		const value = Number(largestPosition.market_value_usd);
		if (!Number.isFinite(value) || knownEquity === 0) return null;
		return (value / knownEquity) * 100;
	})();
	const dailyLossCap = limitRows?.max_daily_loss_usd ?? null;
	const realizedToday = performanceRead.ok ? performanceRead.data.realized_usd : null;
	const dailyLossUsed =
		realizedToday !== null && Number(realizedToday) < 0
			? formatUsd(String(Math.abs(Number(realizedToday))))
			: formatUsd("0");
	const moverRows = [...marketRows]
		.sort(
			(a, b) =>
				Math.abs(Number(b.price_change_h24 ?? 0)) -
				Math.abs(Number(a.price_change_h24 ?? 0)),
		)
		.slice(0, 4);
	const watchRows = marketRows.slice(0, 5);

	return (
		<AppShell active="dashboard">
			{snapshot.mode === "fixture" ? (
				<div className="note">
					<Badge tone="ghost">FIXTURE</Badge> Fixture preview — sample data; this page
					performs no API read.
				</div>
			) : null}
			<section className="summary" aria-label="Portfolio summary">
				<div>
					<span className="label">Portfolio value</span>
					<div className="row">
						<span className="v xl">{account?.equity_usd ? formatUsd(account.equity_usd) : "—"}</span>
						{seriesDelta !== null ? (
							<span className={`delta pill ${seriesDelta < 0 ? "down" : "up"}`}>
								<svg viewBox="0 0 8 8" width="8" height="8" aria-hidden="true">
									<path
										d={seriesDelta < 0 ? "M4 7 .5 1.5h7Z" : "M4 1 7.5 6.5h-7Z"}
										fill="currentColor"
									/>
								</svg>
								{money(String(seriesDelta), true)} · {activeRange}
							</span>
						) : null}
					</div>
					<small>
						{modeLabel} · cash {account ? money(account.cash_usd) : "—"}
						{unpricedCount > 0
							? ` · ${unpricedCount} holding${unpricedCount === 1 ? "" : "s"} unpriced`
							: ""}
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
					<small>
						{performanceRead.ok
							? `${performanceRead.data.trades ?? "—"} paper-filled exits`
							: "Performance unavailable"}
					</small>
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

			<div className="two">
				<div className="col">
					<div className="card pv">
						<div className="top2">
							<span className="label">Portfolio value</span>
							<div className="seg" style={{ marginLeft: "auto" }}>
								{RANGES.map((option) => (
									<Link
										key={option}
										href={{ pathname: "/", query: { ...(state ? { state } : {}), range: option } }}
										className={activeRange === option ? "on" : undefined}
										aria-current={activeRange === option ? "page" : undefined}
										data-range={option}
									>
										{option}
									</Link>
								))}
							</div>
						</div>
						<div style={{ display: "flex", alignItems: "baseline", gap: 12, flexWrap: "wrap" }}>
							<span className="big">{account?.equity_usd ? formatUsd(account.equity_usd) : "—"}</span>
							{seriesDelta !== null ? (
								<span className={`delta pill ${seriesDelta < 0 ? "down" : "up"}`}>
									<svg viewBox="0 0 8 8" width="8" height="8" aria-hidden="true">
										<path
											d={seriesDelta < 0 ? "M4 7 .5 1.5h7Z" : "M4 1 7.5 6.5h-7Z"}
											fill="currentColor"
										/>
									</svg>
									{money(String(seriesDelta), true)} · {activeRange}
								</span>
							) : null}
						</div>
						{seriesFailed ? (
							<div className="note err">
								<Badge tone="warn">{seriesError?.code ?? "UNAVAILABLE"}</Badge> {seriesError?.message}
							</div>
						) : rangedPoints.length === 0 ? (
							<div className="note">No equity points reported. No line is drawn from an empty series.</div>
						) : (
							<EquitySeries points={rangedPoints} />
						)}
					</div>

					<div className="card">
						<div className="card-hd">
							<h3>Holdings</h3>
							<span className="badge">{positions.length}</span>
							<span className="end">
								<Link className="btn sm ghost" href="/portfolio">
									Portfolio
								</Link>
							</span>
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
											<th className="num">5m</th>
											<th className="num">BSR</th>
											<th className="num">Exits</th>
										</tr>
									</thead>
									<tbody>
										{positions.map((position) => {
											const asset = account?.by_asset.find(
												(row) =>
													row.chain === position.chain &&
													row.token_address === position.token_address,
											);
											const market = marketFor(position);
											const share =
												asset?.share_pct == null ? null : Number(asset.share_pct);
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
														<Link
															className="row"
															href={`/tokens/${position.chain}/${position.token_address}`}
															style={{
																display: "inline-flex",
																alignItems: "center",
																gap: 8,
																textDecoration: "none",
																color: "inherit",
															}}
														>
															<TokenAvatar size="sm">{initials(position.symbol)}</TokenAvatar>
															<span>
																<span className="strong">{position.symbol}</span>
																<span className="sub" style={{ display: "block" }}>
																	{position.chain}
																</span>
															</span>
														</Link>
													</td>
													<td className="num mono">{position.quantity}</td>
													<td className="num mono">{money(position.market_value_usd)}</td>
													<td className="num mono">{money(position.avg_cost_usd)}</td>
													<td className="num mono">{money(position.mark_usd)}</td>
													<td className="num mono">
														{pnl === null ? (
															"—"
														) : (
															<span style={{ display: "grid", gap: 2, justifyItems: "end" }}>
																<span className={Number(pnl) < 0 ? "down" : "up"}>
																	{money(pnl, true)}
																</span>
																<span
																	className={pnlPct !== null && pnlPct < 0 ? "down" : "up"}
																	style={{ fontSize: 11 }}
																>
																	{pnlPct === null
																		? "—"
																		: `${pnlPct >= 0 ? "+" : ""}${pnlPct.toFixed(1)}%`}
																</span>
															</span>
														)}
													</td>
													<td className="num mono">
														{share === null ? (
															"—"
														) : (
															<span className="share-bar">
																<span className="b">
																	<i
																		style={{
																			width: `${Math.min(100, Math.max(0, share))}%`,
																		}}
																	/>
																</span>
																{asset?.share_pct}%
															</span>
														)}
													</td>
													<td className="num mono">
														{market?.liquidity_usd ? formatUsd(market.liquidity_usd) : "—"}
													</td>
													<td className={`num mono ${changeTone(market?.price_change_m5)}`}>
														{changeText(market?.price_change_m5)}
													</td>
													<td className="num mono">—</td>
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
				<div className="col side3">
					<div className="card">
						<div className="card-hd">
							<h3>Allocation</h3>
							<div className="seg" style={{ marginLeft: "auto" }}>
								<button type="button" className="on">By chain</button>
								<button type="button">By type</button>
							</div>
						</div>
						<div className="alloc">
							{allocationByChain.length === 0 ? (
								<div className="note">No priced holdings to allocate.</div>
							) : (
								<>
									<div className="stack" aria-label="Allocation by chain">
										{allocationByChain.map((row, index) => (
											<i
												key={row.key}
												style={{
													flex: `${row.value} 0 0`,
													background: row.cash
														? "var(--bg-4)"
														: allocationPalette[index % allocationPalette.length],
												}}
											/>
										))}
									</div>
									<div className="alist">
										{allocationByChain.map((row, index) => (
											<div className="r" key={row.key}>
												<span
													className="sw"
													style={{
														background: row.cash
															? "var(--bg-4)"
															: allocationPalette[index % allocationPalette.length],
													}}
												/>
												<span>{row.label}</span>
												<b>{formatUsd(String(row.value))}</b>
												<small>{row.pct === null ? "—" : `${row.pct.toFixed(1)}%`}</small>
											</div>
										))}
									</div>
								</>
							)}
						</div>
					</div>

					<div className="card">
						<div className="card-hd">
							<h3>Risk</h3>
						</div>
						<div className="riskc">
							<HomeKillSwitch initial={killSwitch} />
							<div className="rr2">
								<span className="ic">
									<svg className="ion" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
										<path d="M4 7h16M4 12h16M4 17h10" />
									</svg>
								</span>
								<span>
									<b>Daily spend</b>
									<span style={{ display: "block" }}>Not reported</span>
								</span>
								<span className="mono">—</span>
							</div>
							<div className="rr2">
								<span className="ic">
									<svg className="ion" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
										<path d="M4 19h16M7 16V9m5 7V5m5 11v-7" />
									</svg>
								</span>
								<span>
									<b>Largest position</b>
									<span style={{ display: "block" }}>
										{largestPosition
											? `${largestPosition.symbol} · ${largestPosition.chain}`
											: "No position"}
									</span>
								</span>
								<span className="mono">
									{largestPct === null ? "—" : `${largestPct.toFixed(1)}%`}
								</span>
							</div>
							<div className="rr2">
								<span className={`ic ${realizedToday !== null && Number(realizedToday) < 0 ? "warn" : "ok"}`}>
									<svg className="ion" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
										<path d="M12 8v5l3 2" />
										<circle cx="12" cy="12" r="8" />
									</svg>
								</span>
								<span>
									<b>Daily loss stop</b>
									<span style={{ display: "block" }}>
										{dailyLossCap ? `${dailyLossUsed} used today` : "Limit not reported"}
									</span>
								</span>
								<span className="mono">{dailyLossCap ? formatUsd(dailyLossCap) : "—"}</span>
							</div>
						</div>
					</div>

					<div className="card">
						<div className="card-hd">
							<h3>Today</h3>
							<span className="badge" style={{ marginLeft: "auto" }}>
								{alertRows.length}
							</span>
						</div>
						<div className="today">
							{alertRows.length === 0 ? (
								<div className="note">
									No alerts. Reconciliation, marks and rejected orders are clean.
								</div>
							) : (
								alertRows.slice(0, 4).map((alert) => (
									<div className="toast" key={alert.id} style={{ width: "auto", boxShadow: "none", animation: "none" }}>
										<span className={`ic ${alert.severity === "critical" || alert.severity === "warning" ? "warn" : "ok"}`}>
											<svg className="ion" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8">
												<path d="M12 8v5" />
												<circle cx="12" cy="16" r=".8" fill="currentColor" stroke="none" />
												<circle cx="12" cy="12" r="8" />
											</svg>
										</span>
										<div>
											<b>{alert.title}</b>
											<small>{alert.detail}</small>
										</div>
									</div>
								))
							)}
						</div>
					</div>
				</div>
			</div>

			<section>
				<div className="sec-hd">
					<h3>Movers · 24h</h3>
					<span className="end">
						<Link className="btn sm ghost" href="/markets">
							Markets
						</Link>
					</span>
				</div>
				{moverRows.length === 0 ? (
					<div className="note">
						{marketsOutcome.ok ? "No market rows reported." : "Markets unavailable."}
					</div>
				) : (
					<div className="grid4">
						{moverRows.map((row) => {
							const change = Number(row.price_change_h24 ?? 0);
							return (
								<Link
									className="mv"
									key={`${row.chain}:${row.pair_address}`}
									href={`/tokens/${row.chain}/${row.base_token}`}
									style={{ textDecoration: "none", color: "inherit" }}
								>
									<div className="hd">
										<TokenAvatar size="sm">{initials(row.symbol)}</TokenAvatar>
										<span>
											<b>{row.symbol}</b>
											<small>{row.chain}</small>
										</span>
										<span className={`delta pill ${change < 0 ? "down" : "up"}`}>
											{changeText(row.price_change_h24)}
										</span>
									</div>
									<div className="ft">
										<span className="px">{formatUsdPrice(row.price_usd)}</span>
									</div>
									<div className="mm">
										<div className="mcell">
											Liquidity
											<b>{row.liquidity_usd ? formatUsd(row.liquidity_usd) : "—"}</b>
										</div>
										<div className="mcell">
											BSR
											<b>—</b>
										</div>
										<div className="mcell">
											Vol 24h
											<b>{row.volume_24h_usd ? formatUsd(row.volume_24h_usd) : "—"}</b>
										</div>
									</div>
								</Link>
							);
						})}
					</div>
				)}
			</section>

			<section>
				<div className="sec-hd">
					<h3>Watchlist</h3>
					<span className="end">
						<Link className="btn sm ghost" href="/watchlist">
							Open watchlist
						</Link>
					</span>
				</div>
				<div className="card">
					{watchRows.length === 0 ? (
						<div className="note">
							{marketsOutcome.ok ? "No market rows reported." : "Markets unavailable."}
						</div>
					) : (
						<div className="tw">
							<table className="tbl" aria-label="Watchlist">
								<thead>
									<tr>
										<th>Asset</th>
										<th className="num">Price</th>
										<th className="num">1h</th>
										<th className="num">24h</th>
										<th className="num">Liquidity</th>
										<th className="num">BSR</th>
										<th className="num">Checks</th>
										<th></th>
									</tr>
								</thead>
								<tbody>
									{watchRows.map((row) => (
										<tr key={`${row.chain}:${row.pair_address}`}>
											<td>
												<Link
													className="row"
													href={`/tokens/${row.chain}/${row.base_token}`}
													style={{
														display: "inline-flex",
														alignItems: "center",
														gap: 8,
														textDecoration: "none",
														color: "inherit",
													}}
												>
													<TokenAvatar size="sm">{initials(row.symbol)}</TokenAvatar>
													<span>
														<span className="strong">{row.symbol}</span>
														<span className="sub" style={{ display: "block" }}>
															{row.name}
														</span>
													</span>
												</Link>
											</td>
											<td className="num mono">{formatUsdPrice(row.price_usd)}</td>
											<td className={`num mono ${changeTone(row.price_change_h1)}`}>
												{changeText(row.price_change_h1)}
											</td>
											<td className={`num mono ${changeTone(row.price_change_h24)}`}>
												{changeText(row.price_change_h24)}
											</td>
											<td className="num mono">
												{row.liquidity_usd ? formatUsd(row.liquidity_usd) : "—"}
											</td>
											<td className="num mono">—</td>
											<td className="num mono">—</td>
											<td className="num">
												<Link
													className="btn sm ghost"
													href={`/trade?chain=${row.chain}&token=${row.base_token}`}
												>
													Trade
												</Link>
											</td>
										</tr>
									))}
								</tbody>
							</table>
						</div>
					)}
				</div>
			</section>
		</AppShell>
	);
}
