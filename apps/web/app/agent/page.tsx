// SPDX-License-Identifier: AGPL-3.0-or-later
import { AppShell } from "@/components/shell";
import { Badge } from "@/components/ui";
import {
	getAgentApprovals,
	getAgentBuckets,
	getAgentCapabilities,
	getAgentKeys,
	getAgentModels,
	getAgentPermission,
	getAgentState,
	getProviderKeys,
} from "@/lib/agent-api";
import { executionModeLabel } from "@/lib/agent-state";
import { fixtureAgentTrace } from "@/lib/agent-fixtures";
import { webMode } from "@/lib/runtime";
import { AgentSurface } from "./agent-surface";

export const dynamic = "force-dynamic";

// The full-size agent surface: the session tail, the approval queue across
// agents, the trace, the kill switch and the settings the API exposes. Every
// section is a real read; a failed read says so instead of showing fixture rows.
export default async function AgentPage({
	searchParams,
}: {
	searchParams: Promise<{ session?: string }>;
}) {
	const { session } = await searchParams;
	const [state, approvals, permission, models, keys, buckets, capabilities, providers] =
		await Promise.all([
			getAgentState(),
			getAgentApprovals(),
			getAgentPermission(),
			getAgentModels(),
			getAgentKeys(),
			getAgentBuckets(),
			getAgentCapabilities(),
			getProviderKeys(),
		]);
	const mode =
		state.ok && state.data.mode.execution ? state.data.mode.execution : "unknown";
	const unavailable = !approvals.ok
		? approvals.error.message
		: !state.ok
			? state.error.message
			: null;
	const fixture = webMode() === "fixture";

	return (
		<AppShell active="agent">
			<header className="ph">
				<h1>Agent</h1>
				<div className="ctl">
					<Badge tone="ghost">{executionModeLabel(mode)}</Badge>
					<Badge tone={unavailable ? "warn" : "ok"}>
						{unavailable ? "API unavailable" : "read and decide"}
					</Badge>
				</div>
			</header>
			<AgentSurface
				fixture={fixture}
				fixtureTrace={fixture ? fixtureAgentTrace() : []}
				initialSession={session ?? null}
				initialApprovals={approvals.ok ? approvals.data : []}
				initialPermission={permission.ok ? permission.data : null}
				initialModels={models.ok ? models.data : null}
				initialKeys={keys.ok ? keys.data : []}
				initialBuckets={buckets.ok ? buckets.data : null}
				initialCapabilities={capabilities.ok ? capabilities.data : null}
				initialProviderKeys={providers.ok ? providers.data : []}
				killSwitch={state.ok ? state.data.kill_switch : null}
				killSwitchError={state.ok ? null : state.error.message}
				unavailable={unavailable}
			/>
		</AppShell>
	);
}
