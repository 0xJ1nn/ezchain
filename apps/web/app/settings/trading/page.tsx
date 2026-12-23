// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { ModeBadge, Unavailable } from "@/components/ops";
import { SignerPanel } from "@/components/live/signer-panel";
import { Badge, Panel } from "@/components/ui";
import { getSignerState } from "@/lib/live-book";
import { webMode } from "@/lib/runtime";
import { getLiveReadiness } from "./live-api";
import { LiveModePanel } from "./live-mode-panel";
import { TradingForm } from "./trading-form";

export const dynamic = "force-dynamic";

export default async function TradingSettingsPage() {
	const [readiness, signer] = await Promise.all([getLiveReadiness(), getSignerState()]);
	return (
		<AppShell active="settings">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">
						<Link href="/settings">Settings</Link> / Trading
					</div>
					<h1>Trading</h1>
					<p className="sub">
						The quick-buy amounts, slippage, priority fee and default exits shown on the trade ticket.
						These are choices in this browser: they shape the controls, never an amount,
						a quote or a risk decision.
					</p>
				</div>
				<div className="page-actions">
					<ModeBadge mode={webMode()} />
					<Link className="btn" href="/settings">
						Settings
					</Link>
				</div>
			</header>

			<div className="grid cols-2">
				<Panel
					title="Trade ticket"
					sub="stored in this browser"
					action={<Badge tone="ghost">local choice</Badge>}
					footer="The ticket reads these values after the page loads. Changing them never sends an order and never changes the quote returned by the API."
				>
					<TradingForm />
				</Panel>

				<Panel title="Where this applies" sub="honest boundary" className="mt-16">
					<p className="small muted">
						Quick-buy chips set the USD amount in the trade ticket. Slippage and priority
						fee are shown on the ticket and apply to a real venue after the live gate;
						paper fills use the mark and ignore both. The API keeps its own limits on the{" "}
						<Link href="/settings/trade-policy">trade policy page</Link>.
					</p>
					<p className="note mt-12">
						There is no settings write endpoint, so these preferences live in local browser
						storage. A new browser starts from the documented defaults.
					</p>
				</Panel>
			</div>

			<Panel
				title="Live mode"
				sub="readiness and the paper/live switch"
				className="mt-16"
				footer="The switch reads every check on the server and names the first one that fails. This build never enables live trading: the executor is not shipped until the owner gates it."
			>
				{!readiness.ok ? (
					<Unavailable
						title="Live readiness unavailable"
						code={readiness.error.code}
						message={readiness.error.message}
					>
						This panel renders only the checks the API reports. It never assumes one passed.
					</Unavailable>
				) : (
					<LiveModePanel initial={readiness.data} />
				)}
			</Panel>

			<SignerPanel read={signer} />
		</AppShell>
	);
}
