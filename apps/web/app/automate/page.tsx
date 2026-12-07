// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { Badge, Panel } from "@/components/ui";
import { getPaperAlerts } from "@/lib/account-api";
import { getBacktests } from "@/lib/backtest-api";
import { ageLabel } from "@/lib/live-format";
import { getAllStrategyRuns, getStrategies } from "@/lib/paper-api";

export const dynamic = "force-dynamic";

const tabs = [
	{ id: "strategies", label: "Strategies", href: "/automate" },
	{ id: "backtests", label: "Backtests", href: "/automate?tab=backtests" },
	{ id: "alerts", label: "Alerts", href: "/automate?tab=alerts" },
];

export default async function AutomatePage({
	searchParams,
}: {
	searchParams: Promise<{ tab?: string }>;
}) {
	const { tab: raw } = await searchParams;
	const tab = tabs.some((item) => item.id === raw) ? raw! : "strategies";
	const [strategies, runs, backtests, alerts] = await Promise.all([
		getStrategies(),
		getAllStrategyRuns(),
		getBacktests(),
		getPaperAlerts(),
	]);

	return (
		<AppShell active="automate">
			<header className="ph">
				<h1>Automate</h1>
				<div className="ctl"><Badge tone="warn">At your own risk</Badge></div>
			</header>
			<div className="tabs" role="tablist" aria-label="Automate sections">
				{tabs.map((item) => (
					<Link key={item.id} href={item.href} role="tab" aria-selected={tab === item.id} className={tab === item.id ? "on" : undefined}>
						{item.label}
					</Link>
				))}
			</div>

			{tab === "strategies" && (
				<Panel title="Strategies" sub={strategies.ok ? "external plugins; no strategy code in this repository" : strategies.error.message} flush>
					<table className="table">
						<thead><tr><th>Strategy</th><th>Type</th><th>Status</th><th>Chain</th><th>Last action</th></tr></thead>
						<tbody>
							{(strategies.ok ? strategies.data : []).map((strategy) => (
								<tr key={strategy.id}>
									<td><Link href={`/strategies/${strategy.id}`}>{strategy.name}</Link></td>
									<td>{strategy.kind ?? "—"}</td>
									<td>{strategy.status ?? "—"}</td>
									<td>{strategy.chain ?? "—"}</td>
									<td className="small">{ageLabel(strategy.last_run_at ?? null)}</td>
								</tr>
							))}
						</tbody>
					</table>
					{!strategies.ok && <p className="note err">{strategies.error.message}</p>}
					{runs.ok && runs.data.length > 0 && <p className="note">{runs.data.length} recorded runs from the engine.</p>}
				</Panel>
			)}

			{tab === "backtests" && (
				<Panel title="Backtests" sub={backtests.ok ? "recorded runs; fees and fill model come from the API" : backtests.error.message} flush>
					<table className="table">
						<thead><tr><th>Run</th><th className="num">Return</th><th className="num">Drawdown</th><th className="num">Win rate</th><th>Fill model</th></tr></thead>
						<tbody>
							{(backtests.ok ? backtests.data : []).map((run) => (
								<tr key={run.id}>
									<td className="mono">{run.id.slice(0, 8)}</td>
									<td className="num">{run.metrics.return_pct}</td>
									<td className="num">{run.metrics.max_drawdown_pct}</td>
									<td className="num">{run.metrics.win_rate_pct ?? "—"}</td>
									<td>{run.fill_model}</td>
								</tr>
							))}
						</tbody>
					</table>
				</Panel>
			)}

			{tab === "alerts" && (
				<Panel title="Alerts" sub={alerts.ok ? "paper alerts from the API" : alerts.message}>
					{alerts.ok ? (
						<>
							<p className="muted">Price and metadata alerts are recorded by the API. Metadata rules for liquidity, holders and dev holdings need an endpoint that is not on this API yet.</p>
							<pre className="mono small">{JSON.stringify(alerts.data, null, 2)}</pre>
						</>
					) : (
						<p className="note err">{alerts.message}</p>
					)}
				</Panel>
			)}
		</AppShell>
	);
}
