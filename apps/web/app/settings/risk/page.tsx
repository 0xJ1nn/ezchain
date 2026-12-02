// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { ModeBadge, Unavailable } from "@/components/ops";
import { Badge, Panel } from "@/components/ui";
import { WarningList } from "@/components/warning";
import { webMode } from "@/lib/runtime";
import { getRiskChecks } from "./risk-api";

export const dynamic = "force-dynamic";

export default async function RiskLimitsPage() {
	const mode = webMode();
	const result = await getRiskChecks();

	return (
		<AppShell active="settings">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">System / Settings / Risk limits</div>
					<h1>Risk limits</h1>
					<p className="sub">
						Every limit on your own sizing shows what it does: warn, so you can pass it on the
						normal hold, or stop, so the order is refused. The same finding always stops the
						agent, a strategy and a plugin. Integrity checks are not settings; they refuse for
						everyone.
					</p>
				</div>
				<div className="page-actions">
					<ModeBadge mode={mode} />
					<Link className="btn" href="/settings">
						Settings
					</Link>
				</div>
			</header>

			<div className="grid cols-2">
				<Panel
					title="Choice limits"
					sub="warn for you · stop for the agent"
					footer="A warning is shown where you act. It needs no second dialog, typed phrase or waiting period: the 650 ms hold is the only confirmation a trade needs."
				>
					{!result.ok ? (
						<Unavailable
							title="Risk limits unavailable"
							code={result.error.code}
							message={result.error.message}
						>
							This page renders only the limits the API reports. It never writes a limit the
							order gate cannot enforce.
						</Unavailable>
					) : (
						<WarningList
							reasons={result.data.checks}
							asideFor={(check) => (
								<>
									<Badge tone={check.user_mode === "stop" ? "warn" : "ok"}>
										you: {check.user_mode}
									</Badge>{" "}
									<Badge tone="warn">agent: {check.agent_mode}</Badge>
								</>
							)}
						/>
					)}
				</Panel>

				<Panel
					title="What stays hard"
					sub="integrity, not preference"
					footer="The full inventory, with the reason code and the class of every check, is in docs/risk/checks.md."
				>
					<div className="stack-sm">
						<div className="list-row">
							<Badge tone="warn">NO OVERRIDE</Badge>
							<span className="grow">
								<span className="title">Unknown or stale data</span>
								<span className="sub">
									An unknown mark, a stale quote, a missing route or an unreadable approval
									refuses before money moves. Unknown is never zero.
								</span>
							</span>
						</div>
						<div className="list-row">
							<Badge tone="warn">NO OVERRIDE</Badge>
							<span className="grow">
								<span className="title">Reduce-only exits</span>
								<span className="sub">
									Entry gates never block a stop. A sell that reduces a held position still
									needs a fresh executable quote and a route.
								</span>
							</span>
						</div>
						<div className="list-row">
							<Badge tone="warn">NO OVERRIDE</Badge>
							<span className="grow">
								<span className="title">Limits on the agent</span>
								<span className="sub">
									An agent, strategy or plugin order at any choice limit is refused, not
									warned, whatever a person configures for themselves.
								</span>
							</span>
						</div>
					</div>
					<p className="note mt-12">
						Limit values come from deployment configuration. This page reports the effective
						mode for each check; it has no save control, because no settings mutation endpoint
						exists.
					</p>
				</Panel>
			</div>
		</AppShell>
	);
}
