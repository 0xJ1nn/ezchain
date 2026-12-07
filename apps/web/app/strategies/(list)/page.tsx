// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { Badge, Panel } from "@/components/ui";
import { getAllStrategyRuns, getStrategies, webMode } from "@/lib/paper-api";
import { AutomationsView } from "../automations-view";
import { StrategiesClient } from "../strategies-client";
import styles from "../strategies.module.css";

export const dynamic = "force-dynamic";

const TABS = [
	{ id: "strategies", href: "/strategies", label: "Strategies" },
	{ id: "automations", href: "/strategies?view=automations", label: "Automations" },
];

export default async function StrategiesPage({
	searchParams,
}: {
	searchParams: Promise<{ view?: string; state?: string }>;
}) {
	const { view, state } = await searchParams;
	// One surface, two views: `?view=automations` is the scheduler view of the same
	// strategies, and /automations redirects here instead of existing as a second copy.
	const automations = view === "automations";
	const mode = webMode();

	return (
		<AppShell active="strategies">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">Automate / {automations ? "Automations" : "Strategies"}</div>
					<h1>{automations ? "Automations" : "Strategies"}</h1>
					<p className="sub">
						{automations ? (
							<>
								Installed strategies are the automations this build actually schedules. Each
								row shows its persisted status, its configured interval and the last run
								timestamp the API returned. There is no separate automation builder in this
								branch.
							</>
						) : (
							<>
								User-defined strategies are declarative configuration: a chain, a token, a
								kind and numeric params. There is no strategy code in ezCHAIN and nothing is
								bundled by default. Every decision is evaluated by the engine and logged
								with its reason; this build&apos;s live executor is inert, so orders settle
								in <strong>paper</strong>.
							</>
						)}
					</p>
				</div>
				<div className="page-actions">
					<Badge tone={mode === "fixture" ? "ghost" : "info"} title="Data source">
						{mode === "fixture" ? "FIXTURE" : "LIVE API"}
					</Badge>
					<Link className="btn" href="/backtests">
						Backtests
					</Link>
					<Link className="btn" href="/strategies/builder">
						New visual strategy
					</Link>
					{!automations && (
						<a className="btn primary" href="#new-strategy">
							New strategy
						</a>
					)}
				</div>
			</header>

			<div className="tabs mb-12" role="group" aria-label="Strategy views">
				{TABS.map((tab) => {
					const on = tab.id === (automations ? "automations" : "strategies");
					return (
						<Link
							key={tab.id}
							className={`tab${on ? " on" : ""}`}
							href={tab.href}
							aria-current={on ? "page" : undefined}
						>
							{tab.label}
						</Link>
					);
				})}
			</div>

			{automations ? <AutomationsView demo={state} /> : <StrategiesListView />}
		</AppShell>
	);
}

async function StrategiesListView() {
	const mode = webMode();
	const [strategies, runs] = await Promise.all([getStrategies(), getAllStrategyRuns()]);

	return (
		<>
			{!strategies.ok ? (
				<Panel
					className={styles.statePanel}
					title="Strategies unavailable"
					action={<Badge tone="err">{strategies.error.code}</Badge>}
				>
					<div className={styles.empty}>
						<strong>Nothing is being guessed.</strong>
						{strategies.error.message} The list, create form and run log stay hidden until
						the API answers. No demo strategy is ever inserted to fill the gap.
						<div className="row mt-12" style={{ justifyContent: "center" }}>
							<Link className="btn" href="/strategies">
								Retry
							</Link>
							{mode === "fixture" && (
								<span className="small muted">
									Fixture mode reads <span className="mono">lib/paper-api.ts</span>
								</span>
							)}
						</div>
					</div>
				</Panel>
			) : (
				<>
					{!runs.ok && (
						<div className={`${styles.notice} err mb-12`} role="alert">
							Run log unavailable ({runs.error.code}): {runs.error.message}
						</div>
					)}
					<StrategiesClient
						mode={mode}
						initialStrategies={strategies.data}
						initialRuns={runs.ok ? runs.data : []}
					/>
					<div className="annotation mt-16">
						<b>Paper and live are two first-class modes of one pipeline.</b> A strategy
						proposes intents; the order service and risk policy decide whether they become
						orders. Live is off by default: the owner signs the live gate record for this
						build and switches live on, and this release&apos;s live executor is inert, so
						no live order is executed. The web never signs, routes or prices an order.
						Fixture mode uses sample decisions in this browser session; the API mode calls{" "}
						<span className="mono">/api/v1/strategies</span>.
					</div>
				</>
			)}
		</>
	);
}
