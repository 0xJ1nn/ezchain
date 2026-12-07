// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useId, useState } from "react";
import { HoldButton } from "@/components/ui-hold";
import { setAgentBucketCap, setAgentPermissionMode } from "@/lib/agent-stream";
import type {
	AgentBuckets,
	AgentCapabilities,
	AgentModels,
	AgentPermission,
	ProviderKey,
} from "@/lib/agent-types";

const PERMISSION_LABELS: Record<string, string> = {
	ask: "Ask",
	auto: "Auto",
	read_only: "Read-only",
};

const PERMISSION_NOTES: Record<string, string> = {
	ask: "Every order waits for you.",
	auto: "Orders inside the limit go through; larger ones wait for you.",
	read_only: "The agent proposes, never writes.",
};

function typo(caught: unknown, fallback: string): string {
	const typed = caught as { code?: string; message?: string };
	return `${typed.code ?? fallback}: ${typed.message ?? "the request failed"}`;
}

export function AgentSettings({
	initialPermission,
	initialModels,
	initialBuckets,
	initialCapabilities,
	initialProviderKeys,
	armed,
}: {
	initialPermission: AgentPermission | null;
	initialModels: AgentModels | null;
	initialBuckets: AgentBuckets | null;
	initialCapabilities: AgentCapabilities | null;
	initialProviderKeys: ProviderKey[];
	armed: boolean;
}) {
	const modeId = useId();
	const [permission, setPermission] = useState(initialPermission);
	const [buckets, setBuckets] = useState(initialBuckets);
	const [capDraft, setCapDraft] = useState<Record<string, string>>({});
	const [error, setError] = useState<string | null>(null);
	const [notice, setNotice] = useState<string | null>(null);
	const [modePending, setModePending] = useState(false);

	async function chooseMode(next: "ask" | "auto" | "read_only") {
		if (armed || modePending || permission?.mode === next) return;
		setModePending(true);
		setError(null);
		try {
			setPermission(await setAgentPermissionMode(next));
			setNotice(`Permission mode is now ${PERMISSION_LABELS[next]}.`);
		} catch (caught) {
			setError(typo(caught, "PERMISSION_FAILED"));
		} finally {
			setModePending(false);
		}
	}

	async function saveCap(agentId: string, current: string | null) {
		const value = (capDraft[agentId] ?? current ?? "").trim();
		if (!value) {
			setError("Enter a cap first: an empty field is not zero.");
			return;
		}
		setError(null);
		try {
			const updated = await setAgentBucketCap(agentId, value);
			setBuckets((rows) =>
				rows === null
					? rows
					: {
							...rows,
							buckets: rows.buckets.map((bucket) =>
								bucket.agent_id === agentId ? { ...bucket, ...updated } : bucket,
							),
						},
			);
			setNotice(`Cap for ${agentId} is now $${updated.cap_usd ?? "uncapped"}.`);
		} catch (caught) {
			setError(typo(caught, "BUCKET_FAILED"));
		}
	}

	const models = initialModels?.models ?? [];

	return (
		<section className="card settings-card" aria-label="Agent settings">
			<div className="card-hd">
				<b>Settings</b>
				<span className="muted end">from the API, never from the browser</span>
			</div>

			<div className="settings-grid">
				<div className="setting">
					<h3>Permission mode</h3>
					<div className="seg" role="group" aria-label="Agent permission mode">
						{(["ask", "auto", "read_only"] as const).map((value) => (
							<button
								key={value}
								type="button"
								className={permission?.mode === value ? "on" : undefined}
								aria-pressed={permission?.mode === value}
								disabled={armed || modePending}
								onClick={() => chooseMode(value)}
							>
								{PERMISSION_LABELS[value]}
							</button>
						))}
					</div>
					<p className="muted" id={modeId}>
						{permission
							? PERMISSION_NOTES[permission.mode]
							: "The permission read did not answer; the mode is unknown."}
						{permission?.max_order_usd ? ` Auto limit: $${permission.max_order_usd}.` : ""}
					</p>
				</div>

				<div className="setting">
					<h3>Provider and model</h3>
					{models.length === 0 && <p className="muted">The model catalog did not answer.</p>}
					{models.length > 0 && (
						<ul className="plain-list">
							{models.map((model) => (
								<li key={model.id}>
									<span className="mono">{model.provider ?? "provider"}</span>
									<span>{model.label ?? model.id}</span>
									<span className={`badge ${model.available ? "green" : "amber"}`}>
										{model.available ? "available" : "billing gateway off"}
									</span>
									<span className="badge ghost">
										{model.keyless ? "keyless" : model.has_key ? "key stored" : "no key"}
									</span>
								</li>
							))}
						</ul>
					)}
					<ul className="plain-list">
						{initialProviderKeys.map((key) => (
							<li key={key.id}>
								<span className="mono">{key.provider}</span>
								<span>{key.label ?? "provider key"}</span>
								<span className="mono muted">{key.fingerprint.slice(0, 12)}…</span>
								<span className={`badge ${key.revoked_at ? "red" : "green"}`}>
									{key.revoked_at ? "revoked" : "active"}
								</span>
							</li>
						))}
					</ul>
					<p className="muted">
						The web never holds a provider key. Add or revoke one through the operator API;
						this page shows the fingerprint only.
					</p>
				</div>

				<div className="setting">
					<h3>Budget and bucket</h3>
					{!buckets && <p className="muted">The bucket read did not answer.</p>}
					{buckets?.buckets.length === 0 && <p className="muted">No agent has a cap yet.</p>}
					{buckets?.buckets.map((bucket) => (
						<div className="bucket" key={bucket.agent_id}>
							<div className="row">
								<b className="mono">{bucket.agent_id}</b>
								<span className="muted end">{bucket.owner ?? "owner unknown"}</span>
							</div>
							<dl className="facts three">
								<div>
									<dt>Cap</dt>
									<dd>{bucket.cap_usd ?? "uncapped"}</dd>
								</div>
								<div>
									<dt>Deployed</dt>
									<dd>{bucket.deployed_usd}</dd>
								</div>
								<div>
									<dt>Available</dt>
									<dd>{bucket.available_usd ?? "uncapped"}</dd>
								</div>
							</dl>
							<div className="row">
								<label className="sr-only" htmlFor={`cap-${bucket.agent_id}`}>
									Cap for {bucket.agent_id} in USD
								</label>
								<input
									id={`cap-${bucket.agent_id}`}
									inputMode="decimal"
									placeholder={bucket.cap_usd ?? "Cap in USD"}
									value={capDraft[bucket.agent_id] ?? ""}
									onChange={(event) =>
										setCapDraft((current) => ({
											...current,
											[bucket.agent_id]: event.target.value,
										}))
									}
									maxLength={40}
								/>
								<HoldButton
									variant="agent"
									size="sm"
									onConfirm={() => saveCap(bucket.agent_id, bucket.cap_usd)}
								>
									Hold to save cap
								</HoldButton>
							</div>
						</div>
					))}
					<p className="muted">
						The cap is the most net cash the agent may deploy. Spent, cap and available are the
						server&apos;s strings; this page never recomputes them.
					</p>
				</div>

				<div className="setting">
					<h3>Tool allowlist</h3>
					{!initialCapabilities && <p className="muted">The capabilities read did not answer.</p>}
					{initialCapabilities && (
						<>
							<div className="row wrap">
								<span className="label">Read</span>
								{initialCapabilities.tools.read.map((tool) => (
									<span className="fact" key={tool}>
										{tool}
									</span>
								))}
							</div>
							<div className="row wrap">
								<span className="label">Write</span>
								{initialCapabilities.tools.write.map((tool) => (
									<span className="fact" key={tool}>
										{tool}
									</span>
								))}
							</div>
							<p className="muted">
								This is the deployment&apos;s declared surface; a key can be confined
								further with its allowed resources. Writes are refused unless the
								deployment enables them ({initialCapabilities.auth.mcp_write_default}).
							</p>
						</>
					)}
				</div>
			</div>

			{error && (
				<p className="note err" role="alert">
					{error}
				</p>
			)}
			{notice && !error && (
				<p className="note" role="status">
					{notice}
				</p>
			)}
		</section>
	);
}
