// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useId, useRef, useState } from "react";
import { AgentPinDialog } from "@/components/agent-pin-dialog";
import { ConfirmButton } from "@/components/confirm/confirm-button";
import {
	agentReason,
	getPermissionMode,
	getPinStatus,
	getRiskRails,
	setPermissionMode,
	type AgentModeState,
	type RiskRails,
} from "@/lib/agent-api";
import { usd0 } from "@/lib/format";
import { setAgentBucketCap } from "@/lib/agent-stream";
import type {
	AgentBuckets,
	AgentCapabilities,
	AgentModels,
	AgentPermission,
	ProviderKey,
} from "@/lib/agent-types";

// The permission mode is #359's control (the same Ask / Auto · smart / Bypass
// segment, notes and PIN hold as the docked panel), not a second mode system.
const MODES: Array<{ id: "ask" | "auto" | "bypass"; label: string }> = [
	{ id: "ask", label: "Ask" },
	{ id: "auto", label: "Auto · smart" },
	{ id: "bypass", label: "Bypass" },
];

function railMoney(value: string | null | undefined): string | null {
	if (!value) return null;
	const number = Number(value);
	return Number.isFinite(number) && number > 0 ? usd0(number) : null;
}

function bypassBody(rails: RiskRails | null, orderCap: string | null | undefined): string {
	const cap = railMoney(rails?.maxOrderUsd ?? orderCap);
	const daily = railMoney(rails?.maxDailyLossUsd);
	const capPhrase = cap ? `a ${cap} order cap` : "an unknown order cap";
	const dailyPhrase = daily ? `the ${daily} daily loss stop` : "the unknown daily loss stop";
	return `The agent stops asking. It still cannot pass the hard risk rails: ${capPhrase}, ${dailyPhrase} and your largest-position limit. The kill switch stops it at once.`;
}

function settledReason<T>(result: PromiseSettledResult<T>): unknown {
	return result.status === "rejected" ? result.reason : null;
}

function noteFor(permission: AgentModeState | null): string | null {
	if (!permission) return "The permission read did not answer; the mode is unknown.";
	if (permission.mode === "ask") {
		return "Ask: asks before every change. Reading every screen is free.";
	}
	if (permission.mode === "auto") {
		const limit = Number(permission.max_order_usd);
		const cap =
			permission.max_order_usd && Number.isFinite(limit) ? `, orders up to ${usd0(limit)}` : "";
		return `Auto · smart: acts inside your limits${cap}. Asks for anything new, paid or above the cap.`;
	}
	if (permission.mode === "bypass") {
		return "Bypass: never asks. The hard risk rails still hold, and the kill switch stops it.";
	}
	return "Read only: the agent cannot configure or trade.";
}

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
}: {
	initialPermission: AgentPermission | null;
	initialModels: AgentModels | null;
	initialBuckets: AgentBuckets | null;
	initialCapabilities: AgentCapabilities | null;
	initialProviderKeys: ProviderKey[];
}) {
	const modeId = useId();
	const [permission, setPermission] = useState<AgentModeState | null>(
		initialPermission
			? {
					user_id: initialPermission.user_id,
					mode: initialPermission.mode,
					max_order_usd: initialPermission.max_order_usd,
				}
			: null,
	);
	const [pinSet, setPinSet] = useState(false);
	const [asking, setAsking] = useState(false);
	const [rails, setRails] = useState<RiskRails | null>(null);
	// A GET already in flight when a write succeeded must not paint the old
	// mode back over the server's new answer.
	const wrote = useRef(false);
	const [buckets, setBuckets] = useState(initialBuckets);
	const [capDraft, setCapDraft] = useState<Record<string, string>>({});
	const [error, setError] = useState<string | null>(null);
	const [notice, setNotice] = useState<string | null>(null);
	const [modePending, setModePending] = useState(false);

	useEffect(() => {
		let live = true;
		Promise.allSettled([getPermissionMode(), getPinStatus()]).then(
			([modeResult, pinResult]) => {
				if (!live || wrote.current) return;
				const modeState = modeResult.status === "fulfilled" ? modeResult.value : null;
				const pinState = pinResult.status === "fulfilled" ? pinResult.value : null;
				if (modeState) setPermission(modeState);
				if (typeof modeState?.pin_set === "boolean") {
					setPinSet(modeState.pin_set);
				} else if (pinState) {
					setPinSet(pinState.set);
				}
				const failed = !modeState
					? settledReason(modeResult)
					: !pinState && typeof modeState.pin_set !== "boolean"
						? settledReason(pinResult)
						: null;
				if (failed) {
					const reason = agentReason(failed);
					setError(`${reason.code}: ${reason.message}`);
				}
			},
		);
		return () => {
			live = false;
		};
	}, []);

	useEffect(() => {
		if (!asking) return;
		let live = true;
		void getRiskRails().then((next) => {
			if (live) setRails(next);
		});
		return () => {
			live = false;
		};
	}, [asking]);

	function applyMode(state: AgentModeState) {
		setPermission(state);
		if (typeof state.pin_set === "boolean") setPinSet(state.pin_set);
	}

	async function chooseMode(next: "ask" | "auto") {
		if (modePending) return;
		setModePending(true);
		setError(null);
		try {
			applyMode(await setPermissionMode(next));
			wrote.current = true;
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
			</div>

			<div className="settings-grid">
				<div className="setting">
					<h3>Permission mode</h3>
					<div className="seg" role="group" aria-label="Agent permission mode">
						{MODES.map((item) => (
							<button
								key={item.id}
								type="button"
								className={permission?.mode === item.id ? "on" : undefined}
								data-m={item.id}
								aria-pressed={permission?.mode === item.id}
								disabled={modePending}
								onClick={() => (item.id === "bypass" ? setAsking(true) : chooseMode(item.id))}
							>
								{item.label}
							</button>
						))}
					</div>
					<p className="muted" id={modeId}>
						{noteFor(permission)}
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
								<ConfirmButton
									label="Hold to save cap"
									variant="agent"
									size="sm"
									block={false}
									testId={`save-cap-${bucket.agent_id}`}
									onConfirm={() => saveCap(bucket.agent_id, bucket.cap_usd)}
								/>
							</div>
						</div>
					))}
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
			{asking && (
				<AgentPinDialog
					title="Turn on Bypass?"
					warn
					intro={<p>{bypassBody(rails, permission?.max_order_usd)}</p>}
					pinLabel="Enter your PIN"
					showPinLabel
					action="Hold to turn on Bypass"
					variant="sell"
					showPin={pinSet}
					onConfirm={async (pin) => {
						try {
							applyMode(await setPermissionMode("bypass", pin || undefined));
							wrote.current = true;
							setAsking(false);
							return null;
						} catch (caught) {
							return agentReason(caught);
						}
					}}
					onClose={() => setAsking(false)}
				/>
			)}
		</section>
	);
}
