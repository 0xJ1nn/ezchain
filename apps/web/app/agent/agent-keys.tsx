// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useId, useState } from "react";
import { Icon } from "@/components/brand/icon";
import { ConfirmButton } from "@/components/confirm/confirm-button";
import { createAgentKey, revokeAgentKey, type AgentKeyInput } from "@/lib/agent-stream";
import type { AgentCreatedKey, AgentKey } from "@/lib/agent-types";
import { copyText } from "@/lib/clipboard";

const SCOPES = ["read", "trade", "admin"] as const;

function typo(caught: unknown, fallback: string): string {
	const typed = caught as { code?: string; message?: string };
	return `${typed.code ?? fallback}: ${typed.message ?? "the request failed"}`;
}

/**
 * Scoped keys: the list, the mint form and the one showing of a new token.
 *
 * The token exists only in this component's state, only until the person says
 * they stored it. It is never written to storage, a URL or the DOM after that.
 */
export function AgentKeys({ initial }: { initial: AgentKey[] }) {
	const subjectId = useId();
	const labelId = useId();
	const expiresId = useId();
	const notionalId = useId();
	const rateId = useId();
	const resourcesId = useId();
	const [keys, setKeys] = useState(initial);
	const [subject, setSubject] = useState("");
	const [label, setLabel] = useState("");
	const [scopes, setScopes] = useState<Set<string>>(new Set(["read"]));
	const [expires, setExpires] = useState("");
	const [maxNotional, setMaxNotional] = useState("");
	const [writeRate, setWriteRate] = useState("");
	const [resources, setResources] = useState("");
	const [created, setCreated] = useState<AgentCreatedKey | null>(null);
	const [copied, setCopied] = useState(false);
	const [error, setError] = useState<string | null>(null);
	const [pending, setPending] = useState(false);
	const [revoking, setRevoking] = useState<string | null>(null);

	function toggleScope(scope: string) {
		setScopes((current) => {
			const next = new Set(current);
			if (next.has(scope)) next.delete(scope);
			else next.add(scope);
			return next;
		});
	}

	async function mint() {
		if (pending) return;
		if (!subject.trim()) {
			setError("A subject is required: it names the agent this key speaks for.");
			return;
		}
		if (scopes.size === 0) {
			setError("Pick at least one scope.");
			return;
		}
		setPending(true);
		setError(null);
		const input: AgentKeyInput = {
			subject: subject.trim(),
			scopes: [...scopes] as AgentKeyInput["scopes"],
		};
		if (label.trim()) input.label = label.trim();
		if (expires.trim()) input.expires_in_days = Number(expires);
		if (maxNotional.trim()) input.max_notional_usd = maxNotional.trim();
		if (writeRate.trim()) input.write_rate_limit_per_minute = Number(writeRate);
		const allowed = resources
			.split(",")
			.map((value) => value.trim())
			.filter(Boolean);
		if (allowed.length > 0) input.allowed_resources = allowed;
		try {
			const key = await createAgentKey(input);
			setCreated(key);
			setCopied(false);
			setKeys((current) => [key, ...current]);
			setSubject("");
			setLabel("");
			setScopes(new Set(["read"]));
			setExpires("");
			setMaxNotional("");
			setWriteRate("");
			setResources("");
		} catch (caught) {
			setError(typo(caught, "API_KEY_FAILED"));
		} finally {
			setPending(false);
		}
	}

	async function revoke(id: string) {
		setPending(true);
		setError(null);
		try {
			await revokeAgentKey(id);
			setKeys((current) => current.filter((key) => key.id !== id));
			setRevoking(null);
		} catch (caught) {
			setError(typo(caught, "API_KEY_FAILED"));
		} finally {
			setPending(false);
		}
	}

	return (
		<section className="card" aria-label="Scoped keys" data-testid="agent-keys">
			<div className="card-hd">
				<b>Scoped keys</b>
				<span className="muted end">{keys.length} in this workspace</span>
			</div>

			{keys.length === 0 && <p className="muted">No scoped key exists yet.</p>}
			{keys.length > 0 && (
				<div className="tbl-wrap">
					<table className="tbl keys">
					<thead>
						<tr>
							<th>Subject</th>
							<th>Scopes</th>
							<th>Label</th>
							<th>Expires</th>
							<th>Last used</th>
							<th />
						</tr>
					</thead>
					<tbody>
						{keys.map((key) => (
							<tr key={key.id}>
								<td>{key.subject}</td>
								<td className="mono">{key.scopes.join(", ") || "none"}</td>
								<td>{key.label ?? "—"}</td>
								<td className="mono">{key.expires_at ?? "never"}</td>
								<td className="mono">{key.last_used_at ?? "never"}</td>
								<td className="num">
									{revoking === key.id ? (
										<span className="row">
											<button type="button" className="btn sm" onClick={() => setRevoking(null)} disabled={pending}>
												Cancel
											</button>
											<button type="button" className="btn sm sell" onClick={() => revoke(key.id)} disabled={pending}>
												Confirm revoke
											</button>
										</span>
									) : (
										<button type="button" className="btn sm" onClick={() => setRevoking(key.id)}>
											Revoke
										</button>
									)}
								</td>
							</tr>
						))}
					</tbody>
					</table>
				</div>
			)}

			<form
				className="keyform"
				onSubmit={(event) => {
					event.preventDefault();
				}}
			>
				<div className="field">
					<label htmlFor={subjectId}>Subject</label>
					<input id={subjectId} value={subject} onChange={(event) => setSubject(event.target.value)} maxLength={120} placeholder="agent:research" />
				</div>
				<div className="field">
					<label htmlFor={labelId}>Label</label>
					<input id={labelId} value={label} onChange={(event) => setLabel(event.target.value)} maxLength={120} placeholder="research desk" />
				</div>
				<fieldset className="field">
					<legend>Scopes</legend>
					<div className="row wrap">
						{SCOPES.map((scope) => (
							<label key={scope} className="cbx-label">
								<input
									type="checkbox"
									className="cbx"
									checked={scopes.has(scope)}
									onChange={() => toggleScope(scope)}
								/>
								{scope}
							</label>
						))}
					</div>
				</fieldset>
				<div className="field">
					<label htmlFor={expiresId}>Expires in days</label>
					<input id={expiresId} inputMode="numeric" value={expires} onChange={(event) => setExpires(event.target.value)} placeholder="deployment default" />
				</div>
				<div className="field">
					<label htmlFor={notionalId}>Max notional (USD)</label>
					<input id={notionalId} inputMode="decimal" value={maxNotional} onChange={(event) => setMaxNotional(event.target.value)} placeholder="no key ceiling" />
				</div>
				<div className="field">
					<label htmlFor={rateId}>Write rate per minute</label>
					<input id={rateId} inputMode="numeric" value={writeRate} onChange={(event) => setWriteRate(event.target.value)} placeholder="deployment budget" />
				</div>
				<div className="field">
					<label htmlFor={resourcesId}>Allowed resources</label>
					<input id={resourcesId} value={resources} onChange={(event) => setResources(event.target.value)} placeholder="strategy:*, chain:solana" />
				</div>
				<div className="field">
					<ConfirmButton
						label="Hold to mint"
						variant="agent"
						size="lg"
						block={false}
						testId="mint-key"
						disabled={pending}
						onConfirm={mint}
					/>
				</div>
			</form>

			{error && (
				<p className="note err" role="alert">
					{error}
				</p>
			)}

			{created && (
				<div className="token-once" role="dialog" aria-modal="true" aria-label="New key token" data-testid="key-token">
					<div className="hd">
						<Icon name="lock-closed" size={18} />
						<b>Store this token now</b>
					</div>
					<p>
						It is shown once and cannot be recovered. Only its hash is stored, so a lost token
						means minting a new key.
					</p>
					<code>{created.token}</code>
					<div className="row">
						<button
							type="button"
							className="btn sm"
							onClick={async () => {
								setCopied(await copyText(created.token));
							}}
						>
							{copied ? "Copied" : "Copy token"}
						</button>
						<button
							type="button"
							className="btn sm primary"
							onClick={() => {
								setCreated(null);
								setCopied(false);
							}}
						>
							I stored it
						</button>
					</div>
				</div>
			)}
		</section>
	);
}
