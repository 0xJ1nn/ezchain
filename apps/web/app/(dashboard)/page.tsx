import Link from "next/link";

import { Icon } from "@/components/brand/icon";
import { AppShell } from "@/components/shell";
import { Badge, TokenAvatar } from "@/components/ui";
import {
	getPaperAlerts,
	getPaperLimits,
	getPaperPerformance,
} from "@/lib/account-api";
import { asApiError, getCandles, getChains, getMarkets } from "@/lib/api";
import { pct as formatPct } from "@/lib/format";
import { getExecutionMode } from "@/lib/system-api";
import {
	changeText,
	formatUsd,
	formatUsdPrice,
	initials,
	parseDecimal,
} from "@/lib/live-format";
import {
	armSummary,
	getProtectionArms,
	type ProtectionArm,
} from "@/lib/protection-api";
import { fixtureEquitySeries } from "@/lib/dashboard-fixtures";
import { HomeAllocation, type AllocRow } from "./home-allocation";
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

/* The board's Home chart geometry (design/brand/app.html calls ezChart with h 200,
   volume/ath/legend off): a 76 px right axis, a 22 px time strip and an 8 px top pad. */
const CHART_W = 714;
const CHART_H = 200;
const CHART_AX = 76;
const CHART_BT = 22;
const CHART_T = 8;
const CHART_PH = CHART_H - CHART_BT - CHART_T;

/** The board's Home axis formatter: "$" + the value in thousands with one decimal. */
function axisMoney(value: number): string {
	return `$${(value / 1000).toFixed(1)}K`;
}

function dayLabel(iso: string): string {
	const date = new Date(iso);
	if (!Number.isFinite(date.getTime())) return "";
	return date.toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });
}

/** The board's Today rows end in a short clock. An unparseable time prints nothing. */
function clockLabel(iso: string | null): string {
	if (!iso) return "";
	const date = new Date(iso);
	if (!Number.isFinite(date.getTime())) return "";
	return date.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
}

/**
 * Plots only points the caller supplied with a numeric value; a null point is skipped.
 * The shape is the board's area chart: six gridlines with the price axis on the right,
 * short date ticks, the green fill and the last-value tag, all at the board's geometry.
 */
function EquityChart({ points }: { points: { t: string; value: string | null }[] }) {
	const plotted = points
		.map((point, index) => ({ index, value: parseDecimal(point.value) }))
		.filter((point): point is { index: number; value: number } => point.value !== null);
	if (plotted.length < 2) {
		return <div className="note">No numeric point was returned; nothing is drawn.</div>;
	}
	const values = plotted.map((point) => point.value);
	const rawLo = Math.min(...values);
	const rawHi = Math.max(...values);
	const pad = (rawHi - rawLo || Math.abs(rawHi) || 1) * 0.08;
	const lo = rawLo - pad;
	const hi = rawHi + pad;
	const cw = (CHART_W - CHART_AX) / points.length;
	const x = (index: number) => index * cw + cw / 2;
	const y = (value: number) => CHART_T + (1 - (value - lo) / (hi - lo)) * CHART_PH;
	const line = plotted
		.map((point, i) => `${i ? "L" : "M"}${x(point.index).toFixed(1)} ${y(point.value).toFixed(1)}`)
		.join("");
	const area = `${line}L${x(plotted[plotted.length - 1].index).toFixed(1)} ${CHART_T + CHART_PH}L${x(plotted[0].index).toFixed(1)} ${CHART_T + CHART_PH}Z`;
	const ticks = Array.from({ length: 6 }, (_, i) => lo + ((hi - lo) * (i + 0.5)) / 6);
	const tickCount = Math.min(7, points.length);
	const timeIndexes = Array.from({ length: tickCount }, (_, i) =>
		Math.round(((i + 0.5) * (points.length - 1)) / tickCount),
	);
	const last = plotted[plotted.length - 1].value;
	const previous = plotted.length > 1 ? plotted[plotted.length - 2].value : last;
	const lastUp = last >= previous;
	return (
		<div className="ezc-wrap">
			<svg
				className="ezc"
				viewBox={`0 0 ${CHART_W} ${CHART_H}`}
				role="img"
				aria-label={`Equity history, ${plotted.length} of ${points.length} points plotted`}
			>
				<g className="grid">
					{ticks.map((tick) => (
						<line key={tick} x1={0} x2={CHART_W - CHART_AX} y1={y(tick)} y2={y(tick)} />
					))}
					{timeIndexes.map((_, i) => (
						<line
							key={i}
							y1={CHART_T}
							y2={CHART_H - CHART_BT}
							x1={((i + 0.5) * (CHART_W - CHART_AX)) / tickCount}
							x2={((i + 0.5) * (CHART_W - CHART_AX)) / tickCount}
						/>
					))}
				</g>
				<g className="axis">
					{ticks.map((tick) => (
						<text key={tick} x={CHART_W - CHART_AX + 10} y={y(tick) + 4}>
							{axisMoney(tick)}
						</text>
					))}
					{timeIndexes.map((index, i) => (
						<text
							key={i}
							x={((i + 0.5) * (CHART_W - CHART_AX)) / tickCount}
							y={CHART_H - 6}
							textAnchor="middle"
						>
							{dayLabel(points[index]?.t ?? "")}
						</text>
					))}
				</g>
				<g className="lineview">
					<defs>
						<linearGradient id="home-equity-fill" x1="0" x2="0" y1="0" y2="1">
							<stop offset="0" stopColor="currentColor" stopOpacity=".22" />
							<stop offset="1" stopColor="currentColor" stopOpacity="0" />
						</linearGradient>
					</defs>
					<path className="f" fill="url(#home-equity-fill)" d={area} />
					<path className="l" data-testid="equity-series" d={line} />
				</g>
				<g className={`lastp ${lastUp ? "u" : "d"}`}>
					<line x1={0} x2={CHART_W - CHART_AX} y1={y(last)} y2={y(last)} />
					<rect
						x={CHART_W - CHART_AX + 2}
						y={y(last) - 10}
						width={CHART_AX - 4}
						height={20}
						rx={5}
					/>
					<text x={CHART_W - CHART_AX + 10} y={y(last) + 4}>
						{axisMoney(last)}
					</text>
				</g>
			</svg>
		</div>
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

/** The board's compact number rule (app.html cmp): T/B/M at two decimals, K at one. */
function compactNumber(value: number): string {
	const abs = Math.abs(value);
	if (abs >= 1e12) return `${(value / 1e12).toFixed(2)}T`;
	if (abs >= 1e9) return `${(value / 1e9).toFixed(2)}B`;
	if (abs >= 1e6) return `${(value / 1e6).toFixed(2)}M`;
	if (abs >= 1e3) return `${(value / 1e3).toFixed(1)}K`;
	return value.toFixed(0);
}

function compactUsd(value: string | number | null | undefined): string {
	const n = typeof value === "number" ? value : parseDecimal(value);
	return n === null ? "—" : `$${compactNumber(n)}`;
}

/** The board's UNK: an em dash that carries its reason, never a zero. */
function unknown(why: string) {
	return (
		<span className="unk" title={why}>
			—
		</span>
	);
}

/** The board's delta pill (ezDelta): two decimals, an arrow, and a flat dash for unknown. */
function DeltaPill({ value }: { value: string | null }) {
	const n = parseDecimal(value);
	if (n === null) {
		return (
			<span className="delta flat pill" title="Not enough trades yet">
				—
			</span>
		);
	}
	const up = n >= 0;
	return (
		<span className={`delta ${up ? "up" : "down"} pill`}>
			<svg viewBox="0 0 8 8" width="8" height="8" aria-hidden="true">
				<path d={up ? "M4 1 7.5 6.5H.5Z" : "M4 7 .5 1.5h7Z"} fill="currentColor" />
			</svg>
			{`${up ? "+" : "−"}${Math.abs(n).toFixed(2)}%`}
		</span>
	);
}

/** The board's P(): a signed one-decimal change in green or red, or an em dash. */
function ChangeCell({ value }: { value: string | null }) {
	const n = parseDecimal(value);
	if (n === null) return unknown("Not enough trades in this window");
	return <span className={n >= 0 ? "up" : "down"}>{changeText(value)}</span>;
}

/** The board's 80 × 28 sparkline: a path over real values, green up and red down. */
function Spark({ values }: { values: number[] }) {
	if (values.length < 2) return null;
	const w = 80;
	const h = 28;
	const pad = 2;
	const min = Math.min(...values);
	const max = Math.max(...values);
	const span = max - min || 1;
	const d = values
		.map(
			(v, i) =>
				`${i ? "L" : "M"}${((i / (values.length - 1)) * w).toFixed(1)} ${(pad + (1 - (v - min) / span) * (h - pad * 2)).toFixed(1)}`,
		)
		.join("");
	const tone = values[values.length - 1] >= values[0] ? "var(--green)" : "var(--red)";
	return (
		<svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" aria-hidden="true">
			<path
				d={d}
				fill="none"
				stroke={tone}
				strokeWidth="1.5"
				strokeLinejoin="round"
				vectorEffect="non-scaling-stroke"
			/>
		</svg>
	);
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
		protection,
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
		getProtectionArms(),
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
	const armed: ProtectionArm[] = (protection.ok ? protection.data : []).filter(
		(arm) => arm.status === "armed",
	);
	const armsFor = (position: PaperPosition) =>
		armed.filter(
			(arm) =>
				arm.chain === position.chain && arm.token_address === position.token_address,
		);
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
	// The board's palette, in its order, and cash always its own neutral slice.
	const allocationPalette = [
		"var(--text-1)",
		"var(--blue)",
		"var(--violet)",
		"var(--green)",
		"var(--amber)",
		"var(--text-3)",
		"var(--agent-1)",
	];
	// The chain marks the app ships (apps/web/public/brand/chains). A chain without one
	// keeps its plain name instead of a broken image.
	const chainIconIds = new Set([
		"solana",
		"ethereum",
		"base",
		"bnb",
		"arbitrum",
		"polygon",
		"avalanche",
		"optimism",
		"tron",
		"sui",
		"ton",
		"bitcoin",
	]);
	const chainIcon = (chain: string) =>
		chainIconIds.has(chain) ? `/brand/chains/${chain}.svg` : null;
	const allocRows = (
		groups: { key: string; label: string; value: number; cash: boolean; icon: string | null }[],
	): AllocRow[] =>
		groups
			.sort((a, b) => b.value - a.value)
			.map((row, index) => ({
				...row,
				pct:
					knownEquity !== null && knownEquity > 0
						? (row.value / knownEquity) * 100
						: null,
				color: row.cash
					? "var(--bg-4)"
					: allocationPalette[index % allocationPalette.length],
			}));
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
			icon: chainIcon(chain),
		}));
		// The board's allocation always carries cash as its own slice, labelled with the
		// account it settles in.
		if (knownCash !== null) {
			rows.push({ key: "cash", label: "Cash · paper USD", value: knownCash, cash: true, icon: null });
		}
		return allocRows(rows);
	})();
	// "By type" groups the composition by what the row is: a position or the cash that
	// settles it. The server's by_asset rows already carry that kind.
	const allocationByType = (() => {
		const positionsValue = (account?.by_asset ?? []).reduce((total, row) => {
			if (row.kind !== "position" || row.market_value_usd == null) return total;
			const value = Number(row.market_value_usd);
			return Number.isFinite(value) ? total + value : total;
		}, 0);
		const rows = [
			{ key: "positions", label: "Positions", value: positionsValue, cash: false, icon: null },
		];
		if (knownCash !== null) {
			rows.push({ key: "cash", label: "Cash · paper USD", value: knownCash, cash: true, icon: null });
		}
		return allocRows(rows);
	})();
	const unpricedAllocation = (() => {
		const map = new Map<string, number>();
		for (const item of account?.unpriced_positions ?? []) {
			map.set(item.chain, (map.get(item.chain) ?? 0) + 1);
		}
		return [...map.entries()].map(([chain, count]) => ({
			chain,
			label: `${labelFor(chain)} · unpriced`,
			count,
			icon: chainIcon(chain),
		}));
	})();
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
	const maxPositionUsd = parseDecimal(limitRows?.max_position_usd);
	const largestUsd = largestPosition ? Number(largestPosition.market_value_usd) : null;
	const positionsWithStop = positions.filter((position) =>
		armsFor(position).some(
			(arm) => arm.kind === "stop_loss" || arm.kind === "trailing_stop",
		),
	);
	const positionsWithoutStop = positions.filter(
		(position) => !positionsWithStop.includes(position),
	);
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
	// The board's tiles carry a sparkline. It is drawn from the pair's own closed
	// candles; a pair whose candles cannot be read gets no line, never a made-up one.
	const moverSparks = await Promise.all(
		moverRows.map(async (row) => {
			try {
				const series = await getCandles(row.chain, row.base_token, {
					timeframe: "1h",
					limit: 32,
				});
				return series.candles
					.map((candle) => Number(candle.close))
					.filter((value) => Number.isFinite(value));
			} catch {
				return [];
			}
		}),
	);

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
							<EquityChart points={rangedPoints} />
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
											<th className="num">Value</th>
											<th className="num">P&amp;L</th>
											<th className="num">Share</th>
											<th className="num">Liquidity</th>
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
											const positionArms = armsFor(position);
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
													<td className="num mono">
														{position.market_value_usd === null
															? unknown("No mark yet: left out of the total")
															: money(position.market_value_usd)}
													</td>
													<td className="num mono">
														{pnl === null ? (
															unknown("No mark yet")
														) : (
															<span style={{ display: "grid", gap: 4, justifyItems: "end" }}>
																<span className={Number(pnl) < 0 ? "down" : "up"}>
																	{money(pnl, true)}
																</span>
																<span
																	className={pnlPct !== null && pnlPct < 0 ? "down" : "up"}
																	style={{ fontSize: 11.5 }}
																>
																	{pnlPct === null ? "—" : formatPct(pnlPct)}
																</span>
															</span>
														)}
													</td>
													<td className="num mono">
														{share === null ? (
															unknown("No mark yet")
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
														{market?.liquidity_usd ? (
															<span className="chg">{compactUsd(market.liquidity_usd)}</span>
														) : (
															unknown("No pool liquidity reported for this holding")
														)}
													</td>
													<td className="num">
														<span style={{ display: "inline-flex", gap: 4 }}>
															{positionArms.length === 0 ? (
																<Link className="btn sm" href="/exits">
																	Add exits
																</Link>
															) : (
																positionArms.map((arm) => (
																	<span
																		key={arm.id}
																		className={`badge ${
																			arm.kind === "stop_loss"
																				? "red"
																				: arm.kind === "take_profit"
																					? "green"
																					: "amber"
																		}`}
																	>
																		{arm.kind === "stop_loss"
																			? "SL"
																			: arm.kind === "take_profit"
																				? "TP"
																				: "Trail"}{" "}
																		{armSummary(arm)}
																	</span>
																))
															)}
														</span>
													</td>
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
					<HomeAllocation
						byChain={allocationByChain}
						byType={allocationByType}
						unpriced={unpricedAllocation}
					/>

					<div className="card">
						<div className="card-hd">
							<h3>Risk</h3>
						</div>
						<div className="riskc">
							<HomeKillSwitch initial={killSwitch} />
							<div className="rr2">
								<span className="ic warn">
									<Icon name="pie-chart" size={16} />
								</span>
								<div>
									<b>
										Largest position:{" "}
										{largestPosition
											? `${largestPosition.symbol} ${largestPct === null ? "—" : `${largestPct.toFixed(1)}%`}`
											: "none"}
									</b>
									{largestPosition
										? maxPositionUsd !== null && largestUsd !== null
											? largestUsd > maxPositionUsd
												? `Above your ${formatUsd(String(maxPositionUsd))} limit for one position`
												: `Within your ${formatUsd(String(maxPositionUsd))} limit for one position`
											: "Position limit not reported"
										: "No priced position to measure"}
								</div>
								{largestPosition ? (
									<Link className="btn sm" href="/trade">
										Trim
									</Link>
								) : null}
							</div>
							<div className="rr2">
								<span className={`ic ${positionsWithoutStop.length > 0 ? "warn" : "ok"}`}>
									<Icon name="warning" size={16} />
								</span>
								<div>
									<b>
										{positionsWithoutStop.length === 0
											? "Every position has a stop"
											: `${positionsWithoutStop.length} position${positionsWithoutStop.length === 1 ? "" : "s"} without a stop`}
									</b>
									{positionsWithoutStop.length === 0
										? "Each armed stop is listed under Exits"
										: `${positionsWithoutStop[0].symbol} on ${labelFor(positionsWithoutStop[0].chain)}`}
								</div>
								{positionsWithoutStop.length > 0 ? (
									<Link className="btn sm" href="/exits">
										Add exits
									</Link>
								) : null}
							</div>
							<div className="rr2">
								<span className="ic ok">
									<Icon name="shield-checkmark" size={16} />
								</span>
								<div>
									<b>
										{positionsWithStop.length} of {positions.length} positions have a stop
									</b>
									{positionsWithStop.length === positions.length
										? "Every position is covered"
										: "The rest rely on your exit order"}
								</div>
							</div>
							<div className="rr2">
								<span className="ic">
									<Icon name="time" size={16} />
								</span>
								<div>
									<b>
										Daily loss stop:{" "}
										{dailyLossCap ? formatUsd(dailyLossCap) : "not reported"}
									</b>
									{dailyLossCap ? `${dailyLossUsed} used today` : "The limit read is unavailable"}
								</div>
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
								alertRows.slice(0, 4).map((alert) => {
									const tone =
										alert.severity === "critical"
											? "err"
											: alert.severity === "warning"
												? "ask"
												: "ok";
									const icon =
										alert.severity === "critical"
											? "power"
											: alert.severity === "warning"
												? "alert-circle"
												: "checkmark";
									return (
										<div
											className={`toast ${tone}`}
											key={alert.id}
											style={{ width: "auto", boxShadow: "none", animation: "none" }}
										>
											<span className="ic">
												<Icon name={icon} size={15} />
											</span>
											<div>
												<b>{alert.title}</b>
												<span>{alert.detail}</span>
											</div>
											<span className="t">{clockLabel(alert.created_at)}</span>
										</div>
									);
								})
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
						{moverRows.map((row, index) => (
							<Link
								className="mv"
								key={`${row.chain}:${row.pair_address}`}
								href={`/tokens/${row.chain}/${row.base_token}`}
								style={{ textDecoration: "none", color: "inherit" }}
							>
								<div className="hd">
									<TokenAvatar size="sm">{initials(row.symbol)}</TokenAvatar>
									<span>
										<b>{row.name}</b>
										<small>
											{row.symbol} · {labelFor(row.chain)}
										</small>
									</span>
									<DeltaPill value={row.price_change_h24} />
								</div>
								<div className="ft">
									<span className="px">{formatUsdPrice(row.price_usd)}</span>
									<Spark values={moverSparks[index] ?? []} />
								</div>
								<div className="mm">
									<div className="mcell">
										Liquidity
										<b>
											{row.liquidity_usd ? (
												<span
													className="chg"
													style={{ font: "500 12px/1 var(--mono)", color: "var(--text-1)" }}
												>
													{compactUsd(row.liquidity_usd)}
												</span>
											) : (
												unknown("No pool liquidity reported")
											)}
										</b>
									</div>
									<div className="mcell">
										BSR
										<b>{unknown("Buy and sell counts are not reported for this market")}</b>
									</div>
									<div className="mcell">
										Vol 24h
										<b>{compactUsd(row.volume_24h_usd)}</b>
									</div>
								</div>
							</Link>
						))}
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
															{row.name} · {labelFor(row.chain)}
														</span>
													</span>
												</Link>
											</td>
											<td className="num mono">{formatUsdPrice(row.price_usd)}</td>
											<td className="num mono">
												<ChangeCell value={row.price_change_h1} />
											</td>
											<td className="num mono">
												<ChangeCell value={row.price_change_h24} />
											</td>
											<td className="num mono">
												{row.liquidity_usd ? (
													<span className="chg">{compactUsd(row.liquidity_usd)}</span>
												) : (
													unknown("No pool liquidity reported")
												)}
											</td>
											<td className="num mono">
												{unknown("Buy and sell counts are not reported for this market")}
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
