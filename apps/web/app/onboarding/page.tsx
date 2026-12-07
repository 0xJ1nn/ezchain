// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { Badge, Panel } from "@/components/ui";

// Structural match for wireframe 02. Every control is disabled: this build has
// no vault or custody API in the browser, so setup cannot collect an address,
// key or credential here.
const steps = ["Vault", "Wallet", "Chains", "Risk profile"];
const options = [
	{ label: "Watch-only", note: "Public address only. Full balances, positions and alerts. Cannot sign.", tag: "Recommended" },
	{ label: "Local hot wallet", note: "Generated and encrypted in the local vault. Can trade within limits.", tag: "Signs" },
	{ label: "Hardware wallet", note: "Every signature is confirmed on the device screen.", tag: "Device approval" },
	{ label: "Exchange · read only", note: "Read scope only. No trade or withdraw permission accepted.", tag: "Scoped" },
];

export default function OnboardingPage() {
	return (
		<AppShell active="settings">
			<header className="ph">
				<h1>Set up your workspace</h1>
				<div className="ctl"><Badge tone="warn">Setup unavailable</Badge></div>
			</header>
			<div className="tabs" aria-label="Setup steps">
				{steps.map((label, index) => (
					<span className={index === 1 ? "on" : undefined} key={label}>{index + 1}. {label}</span>
				))}
			</div>
			<Panel title="Add a wallet" sub="choose custody first">
				<div className="grid2">
					{options.map((option) => (
						<div className="card" key={option.label}>
							<b>{option.label}</b>
							<Badge tone="ghost">{option.tag}</Badge>
							<p className="small muted">{option.note}</p>
						</div>
					))}
				</div>
				<p className="note mt-12">
					Onboarding writes to the vault and custody services. Those endpoints are not available to the
					browser in this build, so no field is active and no address or key is collected.
				</p>
				<Link className="btn mt-12" href="/">Exit setup</Link>
			</Panel>
		</AppShell>
	);
}
