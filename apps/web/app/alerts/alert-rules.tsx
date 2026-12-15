// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useCallback, useEffect, useState } from "react";
import {
	AlertApiError,
	METRIC_LABELS,
	PERCENT_WINDOWS,
	createAlertRule,
	deleteAlertRule,
	listAlertHistory,
	listAlertRules,
	updateAlertRule,
	type AlertEvent,
	type AlertMetric,
	type AlertOperator,
	type AlertRule,
	type AlertRuleInput,
} from "@/lib/alerts-api";

interface Draft {
	chain: string;
	token_address: string;
	metric: AlertMetric;
	operator: AlertOperator;
	threshold: string;
	window_seconds: number;
	enabled: boolean;
	cooldown_seconds: number;
}

function emptyDraft(chain: string): Draft {
	return {
		chain,
		token_address: "",
		metric: "price_usd",
		operator: "above",
		threshold: "",
		window_seconds: 300,
		enabled: true,
		cooldown_seconds: 0,
	};
}

function draftFrom(rule: AlertRule): Draft {
	return {
		chain: rule.chain,
		token_address: rule.token_address,
		metric: rule.metric,
		operator: rule.operator,
		threshold: rule.threshold,
		window_seconds: rule.window_seconds ?? 300,
		enabled: rule.enabled,
		cooldown_seconds: rule.cooldown_seconds,
	};
}

function toInput(draft: Draft): AlertRuleInput {
	return {
		chain: draft.chain.trim(),
		token_address: draft.token_address.trim(),
		metric: draft.metric,
		operator: draft.operator,
		threshold: draft.threshold.trim(),
		window_seconds: draft.metric === "price_change_pct" ? draft.window_seconds : null,
		enabled: draft.enabled,
		cooldown_seconds: draft.cooldown_seconds,
	};
}

function asError(error: unknown): { code: string; message: string } {
	if (error instanceof AlertApiError) return { code: error.code, message: error.message };
	if (error instanceof Error) return { code: "ALERT_REQUEST_FAILED", message: error.message };
	return { code: "ALERT_REQUEST_FAILED", message: "the alert request failed" };
}

function windowLabel(seconds: number | null): string {
	if (seconds === null) return "";
	return PERCENT_WINDOWS.find((entry) => entry.seconds === seconds)?.label ?? `${seconds}s`;
}

function shortToken(address: string): string {
	return address.length > 16 ? `${address.slice(0, 8)}…${address.slice(-6)}` : address;
}

/** The board's sentence for a saved rule: asset, field, direction and amount. */
function ruleSentence(rule: AlertRule): string {
	const field = METRIC_LABELS[rule.metric].toLowerCase();
	const direction = rule.operator === "above" ? "rises above" : "drops below";
	const amount =
		rule.metric === "price_change_pct"
			? `${direction.replace(" above", "").replace(" below", "")} by ${rule.threshold}% in ${windowLabel(rule.window_seconds)}`
			: `${direction} ${rule.threshold}`;
	return `When ${shortToken(rule.token_address)} on ${rule.chain} ${field} ${amount}`;
}

function eventTime(event: AlertEvent): string {
	if (!event.created_at) return "";
	const then = new Date(event.created_at).getTime();
	if (!Number.isFinite(then)) return "";
	const minutes = Math.max(0, Math.round((Date.now() - then) / 60_000));
	if (minutes < 1) return "just now";
	if (minutes < 60) return `${minutes}m ago`;
	const hours = Math.round(minutes / 60);
	if (hours < 48) return `${hours}h ago`;
	return `${Math.round(hours / 24)}d ago`;
}

/** The board's mono status line: in-app delivery, then the latest outcome. */
function statusLine(rule: AlertRule, latest: AlertEvent | undefined): string {
	if (!latest) return `In-app · ${rule.enabled ? "armed, waiting" : "paused"}`;
	const outcome =
		latest.status === "triggered" ? "fired" : latest.status === "failed" ? "failed" : "skipped";
	const reason = latest.reason_code ? ` ${latest.reason_code}` : "";
	const when = eventTime(latest);
	return `In-app · ${outcome}${reason}${when ? ` · ${when}` : ""}`;
}

// The board's Automate → Alerts frame: a sentence builder over the real rule
// fields, then your rules with their delivery state. The API validates every
// rule and records reason-coded events; this component only renders them.
export function AlertRules({ chains }: { chains: string[] }) {
	const [rules, setRules] = useState<AlertRule[] | null>(null);
	const [history, setHistory] = useState<AlertEvent[] | null>(null);
	const [readError, setReadError] = useState<{ code: string; message: string } | null>(null);
	const [draft, setDraft] = useState<Draft>(() => emptyDraft(chains[0] ?? ""));
	const [editing, setEditing] = useState<AlertRule | null>(null);
	const [pending, setPending] = useState(false);
	const [formError, setFormError] = useState<{ code: string; message: string } | null>(null);
	const [notice, setNotice] = useState<string | null>(null);
	const [confirming, setConfirming] = useState<string | null>(null);

	const load = useCallback(async () => {
		try {
			const [nextRules, nextHistory] = await Promise.all([listAlertRules(), listAlertHistory()]);
			setRules(nextRules);
			setHistory(nextHistory);
			setReadError(null);
		} catch (error) {
			setReadError(asError(error));
		}
	}, []);

	useEffect(() => {
		void load();
	}, [load]);

	function reset() {
		setEditing(null);
		setDraft(emptyDraft(chains[0] ?? ""));
		setFormError(null);
	}

	async function submit() {
		if (pending) return;
		setPending(true);
		setFormError(null);
		setNotice(null);
		try {
			const input = toInput(draft);
			if (editing) {
				const updated = await updateAlertRule(editing.id, input);
				setRules((rows) => rows?.map((row) => (row.id === updated.id ? updated : row)) ?? [updated]);
				setNotice("Alert saved.");
			} else {
				const created = await createAlertRule(input);
				setRules((rows) => [created, ...(rows ?? [])]);
				setNotice("Alert created.");
			}
			reset();
		} catch (error) {
			setFormError(asError(error));
		} finally {
			setPending(false);
		}
	}

	async function toggle(rule: AlertRule) {
		setPending(true);
		setFormError(null);
		try {
			const updated = await updateAlertRule(rule.id, {
				chain: rule.chain,
				token_address: rule.token_address,
				metric: rule.metric,
				operator: rule.operator,
				threshold: rule.threshold,
				window_seconds: rule.window_seconds,
				enabled: !rule.enabled,
				cooldown_seconds: rule.cooldown_seconds,
			});
			setRules((rows) => rows?.map((row) => (row.id === updated.id ? updated : row)) ?? [updated]);
		} catch (error) {
			setFormError(asError(error));
		} finally {
			setPending(false);
		}
	}

	async function remove(rule: AlertRule) {
		if (confirming !== rule.id) {
			setConfirming(rule.id);
			setTimeout(() => setConfirming((current) => (current === rule.id ? null : current)), 4000);
			return;
		}
		setConfirming(null);
		setPending(true);
		setFormError(null);
		try {
			await deleteAlertRule(rule.id);
			setRules((rows) => rows?.filter((row) => row.id !== rule.id) ?? []);
			setHistory((rows) => rows?.filter((row) => row.rule_id !== rule.id) ?? []);
			if (editing?.id === rule.id) reset();
			setNotice("Alert deleted.");
		} catch (error) {
			setFormError(asError(error));
		} finally {
			setPending(false);
		}
	}

	function edit(rule: AlertRule) {
		setEditing(rule);
		setDraft(draftFrom(rule));
		setFormError(null);
		setNotice(null);
	}

	/** The latest event per rule, newest first, for the board's status line. */
	function latestEvent(rule: AlertRule): AlertEvent | undefined {
		return (history ?? [])
			.filter((event) => event.rule_id === rule.id)
			.sort((a, b) => (b.created_at ?? "").localeCompare(a.created_at ?? ""))[0];
	}

	const percent = draft.metric === "price_change_pct";

	return (
		<section className="rules" aria-label="Alert rules">
			<h4>{editing ? "Edit alert" : "New alert"}</h4>
			<div className="rule">
				When
				<input
					className="slot"
					aria-label="Token address"
					placeholder="token address"
					value={draft.token_address}
					onChange={(event) => setDraft({ ...draft, token_address: event.target.value })}
				/>
				on
				<select
					className="slot"
					aria-label="Chain"
					value={draft.chain}
					onChange={(event) => setDraft({ ...draft, chain: event.target.value })}
				>
					{chains.length === 0 && (
						<option value="" disabled>
							chain unread
						</option>
					)}
					{chains.map((chain) => (
						<option key={chain} value={chain}>
							{chain}
						</option>
					))}
				</select>
				<select
					className="slot"
					aria-label="Field"
					value={draft.metric}
					onChange={(event) =>
						setDraft({ ...draft, metric: event.target.value as AlertMetric })
					}
				>
					<option value="price_usd">price</option>
					<option value="price_change_pct">change</option>
					<option value="volume_usd">24h volume</option>
				</select>
				<select
					className="slot g"
					aria-label="Direction"
					value={draft.operator}
					onChange={(event) =>
						setDraft({ ...draft, operator: event.target.value as AlertOperator })
					}
				>
					<option value="above">{percent ? "rises" : "rises above"}</option>
					<option value="below">{percent ? "drops" : "drops below"}</option>
				</select>
				{percent && "by"}
				<input
					className="slot m"
					aria-label="Threshold"
					inputMode="decimal"
					placeholder="amount"
					value={draft.threshold}
					onChange={(event) => setDraft({ ...draft, threshold: event.target.value })}
				/>
				{percent && (
					<>
						in
						<select
							className="slot m"
							aria-label="Window"
							value={draft.window_seconds}
							onChange={(event) =>
								setDraft({ ...draft, window_seconds: Number(event.target.value) })
							}
						>
							{PERCENT_WINDOWS.map((entry) => (
								<option key={entry.seconds} value={entry.seconds}>
									{entry.label}
								</option>
							))}
						</select>
					</>
				)}
			</div>
			<div className="rule then">
				tell me by
				<span className="slot" aria-label="Channel">
					in app
				</span>
			</div>
			<div className="foot">
				<span className="note">
					Fields: price, change, 24h volume. Alerts are evaluated on the server against the
					latest market snapshot; delivery stays in the app. Missing data is a reason-coded
					failure, never a trigger.
				</span>
				<button className="btn primary" type="button" onClick={submit} disabled={pending || !draft.chain}>
					{editing ? "Save alert" : "Create alert"}
				</button>
				{editing && (
					<button className="btn ghost" type="button" onClick={reset} disabled={pending}>
						Cancel
					</button>
				)}
			</div>
			{formError && (
				<div className="note err" role="alert">
					{formError.code}: {formError.message}
				</div>
			)}
			{notice && (
				<div className="note" role="status">
					{notice}
				</div>
			)}

			<h4 style={{ marginTop: 6 }}>Your alerts</h4>
			<div className="myrules">
				{rules === null ? (
					<div className="note">
						{readError ? `${readError.code}: ${readError.message}` : "Reading rules…"}
					</div>
				) : rules.length === 0 ? (
					<div className="note">No alert rules yet. Nothing is invented for an empty list.</div>
				) : (
					rules.map((rule) => (
						<div className="r" key={rule.id}>
							<span>
								{ruleSentence(rule)}
								<br />
								<small>{statusLine(rule, latestEvent(rule))}</small>
							</span>
							<span className={`badge ${rule.enabled ? "green" : ""}`}>
								{rule.enabled ? "On" : "Paused"}
							</span>
							<button
								type="button"
								className={`toggle ${rule.enabled ? "on" : ""}`}
								role="switch"
								aria-checked={rule.enabled}
								aria-label={`${rule.enabled ? "Pause" : "Resume"} alert`}
								onClick={() => void toggle(rule)}
								disabled={pending}
							/>
							<span className="rule-actions">
								<button className="btn sm ghost" type="button" onClick={() => edit(rule)}>
									Edit
								</button>
								<button
									className="btn sm danger"
									type="button"
									onClick={() => void remove(rule)}
									disabled={pending}
								>
									{confirming === rule.id ? "Confirm delete" : "Delete"}
								</button>
							</span>
						</div>
					))
				)}
			</div>
		</section>
	);
}
