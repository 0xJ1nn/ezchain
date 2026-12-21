// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AlertRules } from "./alert-rules";
import { AppShell } from "@/components/shell";
import { AutomationsTable } from "@/components/automations-table";
import { Badge, Panel } from "@/components/ui";
import { getPaperAlerts } from "@/lib/account-api";
import {
	fixtureAlertEvents,
	fixtureAlertRules,
	listAlertEvents,
	listAlertRules,
	type AlertEvent,
	type AlertRule,
} from "@/lib/alert-api";
import { getBacktests } from "@/lib/backtest-api";
import { ageLabel } from "@/lib/live-format";
import { getAllStrategyRuns, getStrategies, webMode } from "@/lib/paper-api";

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
	const mode = webMode();
	const [strategies, runs, backtests, paperAlerts, rulesResult, eventsResult] =
		await Promise.all([
			getStrategies(),
			getAllStrategyRuns(),
			getBacktests(),
			getPaperAlerts(),
			listAlertRules(),
			listAlertEvents(),
		]);

	// Fixture mode has labelled sample rules; live mode shows what the API returned.
	const rules: AlertRule[] = rulesResult.ok
		? rulesResult.data
		: mode === "fixture"
			? fixtureAlertRules
			: [];
	const events: AlertEvent[] = eventsResult.ok
		? eventsResult.data
		: mode === "fixture"
			? fixtureAlertEvents
			: [];
	const alertsError = rulesResult.ok
		? null
		: mode === "fixture"
			? null
			: { code: rulesResult.code, message: rulesResult.message };
	const strategyCount = strategies.ok ? strategies.data.length : null;

	function countFor(id: string): number | null {
		if (id === "strategies") return strategyCount;
		if (id === "alerts") return rules.length;
		return null;
	}

	return (
		<AppShell active="automate">
			<header className="ph">
				<h1>Automate</h1>
				<nav className="tabs" role="tablist" aria-label="Automate sections">
					{tabs.map((item) => (
						<Link
							key={item.id}
							href={item.href}
							role="tab"
							aria-selected={tab === item.id}
							className={tab === item.id ? "on" : undefined}
						>
							{item.label}
							{countFor(item.id) !== null ? (
								<span className="n">{countFor(item.id)}</span>
							) : null}
						</Link>
					))}
				</nav>
				<div className="ctl">
					<Link className="btn primary sm" href="/strategies#new-strategy">
						New strategy
					</Link>
				</div>
			</header>

			{tab === "strategies" && (
				<Panel
					flush
					title="Strategies"
					sub={
						strategies.ok
							? "external plugins; no strategy code in this repository"
							: strategies.error.message
					}
					action={mode === "fixture" ? <Badge tone="ghost">FIXTURE</Badge> : undefined}
					footer="A strategy proposes intents; the order service and risk policy decide whether they become orders. A paused strategy is skipped by the scheduler until you resume it."
				>
					{strategies.ok ? (
						<AutomationsTable
							mode={mode}
							initialStrategies={strategies.data}
							initialRuns={runs.ok ? runs.data : []}
						/>
					) : (
						<div className="panel-body">
							<p className="note err">{strategies.error.message}</p>
						</div>
					)}
				</Panel>
			)}

			{tab === "backtests" && (
				<Panel
					flush
					title="Backtests"
					sub={
						backtests.ok
							? "recorded runs; fees and fill model come from the API"
							: "unavailable"
					}
					action={mode === "fixture" ? <Badge tone="ghost">FIXTURE</Badge> : undefined}
				>
					{backtests.ok && backtests.data.length > 0 ? (
						<div className="table-wrap" tabIndex={0} role="region" aria-label="Backtests table">
							<table className="table">
								<caption className="sr-only">Recorded backtests</caption>
								<thead>
									<tr>
										<th scope="col">Strategy</th>
										<th scope="col">Period</th>
										<th scope="col">Return</th>
										<th scope="col">Max drawdown</th>
										<th scope="col">Win rate</th>
										<th scope="col">Trades</th>
										<th scope="col">Status</th>
									</tr>
								</thead>
								<tbody>
									{backtests.data.map((run) => (
										<tr key={run.id}>
											<td>
												<span className="strong">
													{String(run.request.strategy_id ?? run.request.label ?? run.id.slice(0, 8))}
												</span>
												<span className="sub" style={{ display: "block" }}>
													{run.data_source}
												</span>
											</td>
											<td className="small muted">
												{run.created_at.slice(0, 16).replace("T", " ")}Z
											</td>
											<td>{run.metrics.return_pct}</td>
											<td className="err">{run.metrics.max_drawdown_pct}</td>
											<td>{run.metrics.win_rate_pct ?? "—"}</td>
											<td className="num">{run.metrics.trades}</td>
											<td>
												<Badge tone="ok" title={`fill model: ${run.fill_model}`}>
													Done
												</Badge>
											</td>
										</tr>
									))}
								</tbody>
							</table>
						</div>
					) : (
						<div className="panel-body">
							<p className="note">{backtests.ok ? "No backtest is recorded." : backtests.error.message}</p>
						</div>
					)}
				</Panel>
			)}

			{tab === "alerts" && (
				<>
					{alertsError && (
						<div className="mb-12">
							<div className="note err" role="alert">
								Alert rules unavailable ({alertsError.code}): {alertsError.message}
							</div>
						</div>
					)}
					<AlertRules mode={mode} initialRules={rules} initialEvents={events} />
					<Panel
						className="mt-16"
						title="Server alerts"
						sub={
							paperAlerts.ok
								? `${paperAlerts.data.alerts.length} derived from the paper read models · as of ${ageLabel(paperAlerts.data.as_of)} ago`
								: paperAlerts.message
						}
					>
						{paperAlerts.ok ? (
							paperAlerts.data.alerts.length === 0 ? (
								<p className="small muted">The paper read models report no alert.</p>
							) : (
								<div className="list">
									{paperAlerts.data.alerts.map((alert) => (
										<div className="list-row" key={alert.id}>
											<Badge tone={alert.severity === "critical" ? "err" : alert.severity === "warning" ? "warn" : "ghost"}>
												{alert.severity}
											</Badge>
											<span className="grow">
												<span className="title">{alert.title}</span>
												<span className="sub">{alert.detail}</span>
											</span>
											<span className="small muted">{alert.code}</span>
										</div>
									))}
								</div>
							)
						) : (
							<p className="note err">{paperAlerts.message}</p>
						)}
					</Panel>
				</>
			)}
		</AppShell>
	);
}
