// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge } from "@/components/ui";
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
	name: string;
	chain: string;
	token_address: string;
	metric: AlertMetric;
	operator: AlertOperator;
	threshold: string;
	window_seconds: number;
	cooldown_seconds: string;
	enabled: boolean;
}

function emptyDraft(chain: string): Draft {
	return {
		name: "",
		chain,
		token_address: "",
		metric: "price_usd",
		operator: "above",
		threshold: "",
		window_seconds: 300,
		cooldown_seconds: "0",
		enabled: true,
	};
}

function draftFrom(rule: AlertRule): Draft {
	return {
		name: rule.name ?? "",
		chain: rule.chain,
		token_address: rule.token_address,
		metric: rule.metric,
		operator: rule.operator,
		threshold: rule.threshold,
		window_seconds: rule.window_seconds ?? 300,
		cooldown_seconds: String(rule.cooldown_seconds),
		enabled: rule.enabled,
	};
}

function toInput(draft: Draft): AlertRuleInput {
	return {
		name: draft.name.trim() || null,
		chain: draft.chain.trim(),
		token_address: draft.token_address.trim(),
		metric: draft.metric,
		operator: draft.operator,
		threshold: draft.threshold.trim(),
		window_seconds: draft.metric === "price_change_pct" ? draft.window_seconds : null,
		enabled: draft.enabled,
		cooldown_seconds: Number(draft.cooldown_seconds || "0"),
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

function ruleLine(rule: AlertRule): string {
	const parts = [
		`${rule.chain}:${rule.token_address}`,
		`${METRIC_LABELS[rule.metric]} ${rule.operator} ${rule.threshold}`,
	];
	if (rule.metric === "price_change_pct") parts.push(`over ${windowLabel(rule.window_seconds)}`);
	if (rule.cooldown_seconds > 0) parts.push(`${rule.cooldown_seconds}s cooldown`);
	return parts.join(" · ");
}

function ruleLabel(rule: AlertRule): string {
	return rule.name ?? `${METRIC_LABELS[rule.metric]} ${rule.operator} ${rule.threshold}`;
}

// The board's Automate → Alerts frame: a sentence builder over the real rule
// fields, then your rules, then the delivery history. The API validates every
// rule and records reason-coded events; this component only renders them.
export function AlertRules({ chains }: { chains: string[] }) {
	const [rules, setRules] = useState<AlertRule[] | null>(null);
	const [history, setHistory] = useState<AlertEvent[] | null>(null);
	const [readError, setReadError] = useState<{ code: string; message: string } | null>(null);
	const [historyRule, setHistoryRule] = useState("");
	const [draft, setDraft] = useState<Draft>(() => emptyDraft(chains[0] ?? "solana"));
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

	async function loadHistory(ruleId: string) {
		setHistoryRule(ruleId);
		try {
			const rows = await listAlertHistory(ruleId || undefined);
			setHistory(rows);
			setReadError(null);
		} catch (error) {
			setReadError(asError(error));
		}
	}

	function reset() {
		setEditing(null);
		setDraft(emptyDraft(chains[0] ?? "solana"));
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
				setNotice(`Saved ${ruleLabel(updated)}.`);
			} else {
				const created = await createAlertRule(input);
				setRules((rows) => [created, ...(rows ?? [])]);
				setNotice(`Created ${ruleLabel(created)}.`);
			}
			reset();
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
			setNotice(`Deleted ${ruleLabel(rule)}.`);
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

	const ruleOptions = rules ?? [];

	return (
		<section className="rules" aria-label="Alert rules">
			<h4>{editing ? "Edit alert" : "New alert"}</h4>
			<div className="rule">
				When
				<select
					className="slot"
					aria-label="Chain"
					value={draft.chain}
					onChange={(event) => setDraft({ ...draft, chain: event.target.value })}
				>
					{chains.map((chain) => (
						<option key={chain} value={chain}>
							{chain}
						</option>
					))}
				</select>
				<input
					className="slot"
					aria-label="Token address"
					placeholder="token address"
					value={draft.token_address}
					onChange={(event) => setDraft({ ...draft, token_address: event.target.value })}
				/>
				<select
					className="slot"
					aria-label="Metric"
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
					aria-label="Operator"
					value={draft.operator}
					onChange={(event) =>
						setDraft({ ...draft, operator: event.target.value as AlertOperator })
					}
				>
					<option value="above">rises above</option>
					<option value="below">drops below</option>
				</select>
				<input
					className="slot m"
					aria-label="Threshold"
					inputMode="decimal"
					placeholder="threshold"
					value={draft.threshold}
					onChange={(event) => setDraft({ ...draft, threshold: event.target.value })}
				/>
				{draft.metric === "price_change_pct" && (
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
				)}
			</div>
			<div className="rule then">
				then tell me
				<span className="slot v">in app</span>
				again after
				<input
					className="slot m"
					aria-label="Cooldown seconds"
					type="number"
					min="0"
					max="2592000"
					value={draft.cooldown_seconds}
					onChange={(event) => setDraft({ ...draft, cooldown_seconds: event.target.value })}
					style={{ width: 90 }}
				/>
				seconds
				<label className="slot" style={{ cursor: "pointer" }}>
					<input
						type="checkbox"
						checked={draft.enabled}
						onChange={(event) => setDraft({ ...draft, enabled: event.target.checked })}
					/>
					{enabledWord(draft.enabled)}
				</label>
				<input
					className="slot"
					aria-label="Rule name"
					placeholder="name (optional)"
					value={draft.name}
					onChange={(event) => setDraft({ ...draft, name: event.target.value })}
				/>
			</div>
			<div className="foot">
				<span className="note">
					Alerts are evaluated on the server against the latest market snapshot. Missing
					data is a reason-coded failure, never a trigger. Delivery stays in the app.
				</span>
				<button className="btn primary" type="button" onClick={submit} disabled={pending}>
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
								<b>{ruleLabel(rule)}</b>
								<small>{ruleLine(rule)}</small>
							</span>
							<Badge tone={rule.enabled ? "ok" : "ghost"}>
								{rule.enabled ? "ARMED" : "PAUSED"}
							</Badge>
							<span style={{ display: "inline-flex", gap: 6 }}>
								<button className="btn sm ghost" type="button" onClick={() => edit(rule)}>
									Edit
								</button>
								<button
									className="btn sm danger"
									type="button"
									onClick={() => remove(rule)}
									disabled={pending}
								>
									{confirming === rule.id ? "Confirm delete" : "Delete"}
								</button>
							</span>
						</div>
					))
				)}
			</div>

			<h4 style={{ marginTop: 6 }}>Delivery history</h4>
			<div style={{ display: "flex", gap: 8, alignItems: "center" }}>
				<select
					className="slot"
					aria-label="History rule"
					value={historyRule}
					onChange={(event) => void loadHistory(event.target.value)}
				>
					<option value="">All rules</option>
					{ruleOptions.map((rule) => (
						<option key={rule.id} value={rule.id}>
							{ruleLabel(rule)}
						</option>
					))}
				</select>
				<button
					className="btn sm ghost"
					type="button"
					onClick={() => void loadHistory(historyRule)}
				>
					Refresh
				</button>
				<span className="note" style={{ marginLeft: "auto" }}>
					In-app delivery only; there is no channel to send anywhere else.
				</span>
			</div>
			{history === null ? (
				<div className="note">
					{readError ? `${readError.code}: ${readError.message}` : "Reading history…"}
				</div>
			) : history.length === 0 ? (
				<div className="note">No delivery events yet. An empty history is not a pass.</div>
			) : (
				<div className="table-wrap">
					<table className="table compact">
						<thead>
							<tr>
								<th>Time</th>
								<th>Rule</th>
								<th>Result</th>
								<th>Reason</th>
								<th className="num">Observed</th>
								<th>Message</th>
							</tr>
						</thead>
						<tbody>
							{history.map((event) => {
								const rule = ruleOptions.find((row) => row.id === event.rule_id);
								return (
									<tr key={event.id}>
										<td className="mono small">
											{event.created_at ? event.created_at.slice(0, 19) : "—"}
										</td>
										<td className="small">
											{rule ? ruleLabel(rule) : event.rule_id.slice(0, 8)}
										</td>
										<td>
											<Badge
												tone={
													event.status === "triggered"
														? "ok"
														: event.status === "failed"
															? "err"
															: "ghost"
												}
											>
												{event.status}
											</Badge>
										</td>
										<td className="small mono">
											{event.reason_code ?? "—"}
										</td>
										<td className="num small">
											{event.observed_value ?? "unknown"}
										</td>
										<td className="small muted">{event.message}</td>
									</tr>
								);
							})}
						</tbody>
					</table>
				</div>
			)}
		</section>
	);
}

function enabledWord(enabled: boolean): string {
	return enabled ? "armed" : "paused";
}
