// SPDX-License-Identifier: AGPL-3.0-or-later
import { Unavailable } from "@/components/ops";
import { Badge, Panel } from "@/components/ui";
import { formatUsd } from "@/lib/live-format";
import type { LiveRead, SignerState } from "@/lib/live-book";

function stateLabel(signer: SignerState): { text: string; tone: "ok" | "warn" | "ghost" } {
	if (!signer.configured) return { text: "not set up", tone: "ghost" };
	if (!signer.reachable) return { text: "not running", tone: "warn" };
	return signer.unlocked ? { text: "unlocked", tone: "ok" } : { text: "locked", tone: "warn" };
}

/** The local signer's public facts, read only. No field here takes or shows a secret. */
export function SignerPanel({ read }: { read: LiveRead<SignerState> }) {
	const signer = read.ok ? read.data : null;
	const label = signer ? stateLabel(signer) : null;
	return (
		<Panel
			title="Trading wallet"
			sub="the signer on this machine"
			className="mt-16"
			action={label ? <Badge tone={label.tone}>{label.text}</Badge> : undefined}
			footer="Keys are imported, unlocked and locked with the ezchain-vault command on the host. This page never asks for a key or a passphrase."
		>
			{!read.ok ? (
				<Unavailable title="Signer state unavailable" code={read.error.code} message={read.error.message}>
					The wallet is treated as locked until the signer answers.
				</Unavailable>
			) : (
				<div className="stack-sm" data-testid="signer-panel">
					{[
						["Key", signer?.handle_id],
						["Address", signer?.address],
						["Fingerprint", signer?.fingerprint],
						["Reason", signer?.reason],
					].map(([name, value]) =>
						name === "Reason" && !value ? null : (
							<div className="row small" key={name}>
								<span>{name}</span>
								<span className="grow mono muted" style={{ overflowWrap: "anywhere" }}>{value ?? "—"}</span>
							</div>
						),
					)}
					<span className="title">What it may sign while you are away</span>
					{signer?.scopes.length === 0 ? (
						<p className="small muted">
							Nothing. Automations and exits cannot send a live order until limits are set on the host.
						</p>
					) : (
						signer?.scopes.map((scope) => (
							<div className="list-row" key={`${scope.owner}:${scope.chain}`} data-testid="signer-scope">
								<span className="grow">
									<span className="title">
										{scope.chain} · up to {formatUsd(scope.max_per_trade_usd)} a trade, {formatUsd(scope.max_per_day_usd)} a day
									</span>
									<span className="sub mono" style={{ overflowWrap: "anywhere" }}>
										{scope.token_allowlist.join(", ")}
									</span>
									<span className="sub">Ends {scope.expires_at.slice(0, 16).replace("T", " ")} UTC</span>
								</span>
							</div>
						))
					)}
				</div>
			)}
		</Panel>
	);
}
