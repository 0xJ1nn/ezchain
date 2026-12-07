// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { notFound } from "next/navigation";
import { AppShell } from "@/components/shell";
import { Badge, Panel } from "@/components/ui";
import { getChains } from "@/lib/api";
import { Fact } from "@/components/ops";
import { getExecutionMode, getLiveness, getReadiness } from "@/lib/system-api";
import { getKillSwitch } from "@/lib/paper-api";

export const dynamic = "force-dynamic";

const sections: Record<string, { title: string; body: string }> = {
	"general": { title: "General", body: "Theme, hold-to-confirm timing, motion and currency live in this build only as the controls already shipped in the shell. Deployment values are read on the server." },
	"display": { title: "Display", body: "Field choices are stored per section by the existing screens. There is no server-side display profile yet, so nothing here writes a preference." },
	"trading": { title: "Trading", body: "Quick-buy presets, slippage and priority fee are shown on the Trade ticket. The API owns the trade policy; this page does not duplicate it." },
	"accounts-and-custody": { title: "Accounts and custody", body: "Custody and vault operations are not exposed to the browser. No key, address or credential is collected here." },
	"risk-limits": { title: "Risk limits", body: "Limits are server-configured and read-only by design. The kill switch and paper limits are shown below." },
	"chains": { title: "Chains and RPC", body: "The chain registry below comes from the API. RPC health is an operator concern and is not editable here." },
	"integrations": { title: "Integrations", body: "Connections are server-side. No credential field is rendered in the browser." },
	"security": { title: "Security", body: "Sessions, two-step sign-in and the vault are operator-surface flows. Sign-in structure is shown on the sign-in route." },
	"models-and-keys": { title: "Models and keys", body: "Provider keys stay in the operator surface. No key value is ever sent to this page or the browser bundle." },
	"agent-permissions": { title: "Agent permissions", body: "Ask, Auto · smart and held Bypass are available in the docked panel. No browser session stream or signing capability exists in this build." },
	"memory-and-instructions": { title: "Memory and instructions", body: "Agent memory has no browser API in this build. Nothing is stored here." },
	"connected-agents": { title: "Connected agents", body: "Bring-your-own agent support is not exposed to the browser. No endpoint or token is offered here." },
	"developer": { title: "Developer", body: "Reference galleries are reachable from the gallery route. Build facts are read from the API." },
	"operations": { title: "Operations", body: "Liveness and readiness below are direct API probes, not cached browser state." },
	"workspace": { title: "Workspace", body: "Members, roles and invites need a multi-user API that is not on this build. No local imitation is rendered." },
	"risk": { title: "Risk notice", body: "Paper mode only: orders, fills and balances are simulated and never reach a venue. Strategies are external plugins and run at your own risk." },
};

export default async function SettingsSectionPage({
	params,
}: {
	params: Promise<{ section: string }>;
}) {
	const { section } = await params;
	const meta = sections[section];
	if (!meta) notFound();

	const [chains, execution, kill, live, ready] = await Promise.all([
		getChains().catch(() => []),
		getExecutionMode().catch(() => ({ ok: false as const, error: { code: "UNAVAILABLE", message: "not read" }, mode: "live" as const })),
		getKillSwitch().catch(() => null),
		getLiveness().catch(() => null),
		getReadiness().catch(() => null),
	]);

	return (
		<AppShell active="settings">
			<header className="ph">
				<h1>{meta.title}</h1>
				<div className="ctl">
					<Badge tone="ghost">Settings</Badge>
					<Link className="btn sm" href="/settings">All settings</Link>
				</div>
			</header>
			<Panel title={meta.title} sub="server-owned configuration">
				<p className="muted">{meta.body}</p>
				<div className="grid2 mt-12">
					<Fact label="Execution mode" value={<span className="mono">{execution.ok ? execution.data : "—"}</span>} />
					<Fact label="Kill switch" value={<span className="mono">{kill?.ok ? (kill.data.active ? "ARMED" : "RELEASED") : "—"}</span>} />
					<Fact label="Chains" value={<span className="mono">{chains.length}</span>} />
					<Fact label="Liveness" value={<span className="mono">{live?.ok ? live.data.status : "—"}</span>} />
					<Fact label="Readiness" value={<span className="mono">{ready?.ok ? ready.data.status : "—"}</span>} />
				</div>
			</Panel>
		</AppShell>
	);
}
