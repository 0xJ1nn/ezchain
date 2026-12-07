// SPDX-License-Identifier: AGPL-3.0-or-later
import Link from "next/link";
import { AppShell } from "@/components/shell";
import { ModeBadge, Unavailable } from "@/components/ops";
import { Badge, Panel } from "@/components/ui";
import { webMode } from "@/lib/runtime";
import { getSigningIdentities } from "./custody-api";

export const dynamic = "force-dynamic";

export default async function CustodyPage() {
	const mode = webMode();
	const result = await getSigningIdentities();

	return (
		<AppShell active="settings">
			<header className="page-head">
				<div className="titles">
					<div className="crumbs">System / Settings / Accounts and custody</div>
					<h1>Accounts and custody</h1>
					<p className="sub">
						Which public key signs for you, on which chain, and inside which policy. The key
						itself stays in the executor&apos;s vault; this page renders only handles, addresses,
						fingerprints and the policy caps the API reports.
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
				<Panel title="Accounts" sub="the board's custody pane">
					<div className="list">
						<div className="list-row">
							<Badge tone="ok">Active</Badge>
							<span className="grow">
								<span className="title">Paper ledger</span>
								<span className="sub">Simulated balance and fills · no keys, nothing sent</span>
							</span>
						</div>
						<div className="list-row">
							<Link className="btn sm" href="/wallets">
								Add address
							</Link>
							<span className="grow">
								<span className="title">Watch-only wallet</span>
								<span className="sub">Follow your own address without any key</span>
							</span>
						</div>
						<div className="list-row">
							<Badge>Not available yet</Badge>
							<span className="grow">
								<span className="title">Hardware signer</span>
								<span className="sub">
									Real trading signs on your device · after the real-mode gate
								</span>
							</span>
						</div>
						<div className="list-row">
							<Badge>Not available yet</Badge>
							<span className="grow">
								<span className="title">Local hot wallet</span>
								<span className="sub">
									Keys stay on this machine · after the real-mode gate
								</span>
							</span>
						</div>
					</div>
				</Panel>

				<Panel
					title="Signing identities"
					sub="which key signs what"
					footer="One wallet can hold several identities per chain. Each policy caps what that identity may sign; the executor refuses a trade outside every policy rather than guessing which key you meant."
				>
					{!result.ok ? (
						<Unavailable
							title="Signing identities unavailable"
							code={result.error.code}
							message={result.error.message}
						>
							This page renders only the identities the API reports. It never invents a key or
							a policy.
						</Unavailable>
					) : result.data.length === 0 ? (
						<p className="small muted">
							No signing identity is registered for this owner yet. An identity is a public
							handle and a policy; it appears here when the executor registers one.
						</p>
					) : (
						<div className="stack-sm">
							{result.data.map((identity) => (
								<div className="list-row" key={identity.handle_id}>
									<Badge tone={identity.policy.enabled ? "ok" : "warn"}>
										{identity.policy.enabled ? "enabled" : "disabled"}
									</Badge>
									<span className="grow">
										<span className="title">
											{identity.policy.label} · {identity.chain} · {identity.custody}
										</span>
										<span className="sub mono">{identity.address}</span>
										<span className="sub mono">fingerprint {identity.fingerprint}</span>
										<span className="sub">
											{identity.policy.max_per_trade_usd} USD a trade ·{" "}
											{identity.policy.max_per_day_usd} USD a day ·{" "}
											{identity.policy.token_allowlist.length === 0
												? "any token"
												: `${identity.policy.token_allowlist.length} allowed token(s)`}
										</span>
									</span>
								</div>
							))}
						</div>
					)}
				</Panel>
			</div>
		</AppShell>
	);
}
