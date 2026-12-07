// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useMemo, useState } from "react";
import { Badge } from "@/components/ui";
import { ageLabel } from "@/lib/live-format";
import {
	createAlertRule,
	deleteAlertRule,
	evaluateAlertRule,
	updateAlertRule,
	type AlertEvent,
	type AlertMetric,
	type AlertOperator,
	type AlertRule,
} from "@/lib/alert-api";
import type { PaperApiMode } from "@/lib/paper-api";
import styles from "./automate.module.css";

// Metrics the board names. The API serves the first three; the metadata ones are
// offered so the gap is visible, and a rule for one cannot be saved.
type MetricId =
	| AlertMetric
	| "liquidity_usd"
	| "holders"
	| "top10_pct"
	| "dev_holding_pct"
	| "bsr";

const METRICS: { id: MetricId; label: string; phrase: string; supported: boolean }[] = [
	{ id: "price_usd", label: "price", phrase: "price is", supported: true },
	{ id: "price_change_pct", label: "% change", phrase: "price moves", supported: true },
	{ id: "volume_usd", label: "volume", phrase: "volume is", supported: true },
	{ id: "liquidity_usd", label: "liquidity", phrase: "liquidity is", supported: false },
	{ id: "holders", label: "holders", phrase: "holders are", supported: false },
	{ id: "top10_pct", label: "top 10", phrase: "top-10 share is", supported: false },
	{ id: "dev_holding_pct", label: "dev holdings", phrase: "dev holding is", supported: false },
	{ id: "bsr", label: "BSR", phrase: "buy/sell ratio is", supported: false },
];

const WINDOWS: Record<number, string> = {
	300: "5 minutes",
	3600: "1 hour",
	21600: "6 hours",
	86400: "24 hours",
};

function shortToken(address: string) {
	const value = address.trim();
	if (value.length <= 12) return value || "the token";
	return `${value.slice(0, 6)}…${value.slice(-4)}`;
}

function metricMeta(id: MetricId) {
	return METRICS.find((metric) => metric.id === id) ?? METRICS[0];
}

function ruleState(rule: AlertRule): { label: string; tone: "ok" | "warn" | "ghost" } {
	if (!rule.last_evaluated_at) return { label: "Saved · not evaluated yet", tone: "ghost" };
	if (rule.last_triggered_at) {
		return { label: `Last fired ${ageLabel(rule.last_triggered_at)} ago`, tone: "warn" };
	}
	return { label: `Checked ${ageLabel(rule.last_evaluated_at)} ago · not triggered`, tone: "ok" };
}

function eventLine(event: AlertEvent): string {
	const source = event.source ? `source ${event.source}` : "source not reported";
	const age = event.observed_at ? `observed ${ageLabel(event.observed_at)} ago` : "observation time not reported";
	return `${event.status} · ${event.message} · ${source} · ${age}`;
}

export function AlertRules({
	mode,
	initialRules,
	initialEvents,
}: {
	mode: PaperApiMode;
	initialRules: AlertRule[];
	initialEvents: AlertEvent[];
}) {
	const [rules, setRules] = useState(initialRules);
	const [events, setEvents] = useState(initialEvents);
	const [chain, setChain] = useState("solana");
	const [token, setToken] = useState("");
	const [metric, setMetric] = useState<MetricId>("price_usd");
	const [operator, setOperator] = useState<AlertOperator>("above");
	const [threshold, setThreshold] = useState("");
	const [windowSeconds, setWindowSeconds] = useState(3600);
	const [busy, setBusy] = useState<string | null>(null);
	const [notice, setNotice] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

	const meta = metricMeta(metric);
	const supported = meta.supported;

	const latestEvent = useMemo(() => {
		const map = new Map<string, AlertEvent>();
		for (const event of events) {
			if (!map.has(event.rule_id)) map.set(event.rule_id, event);
		}
		return map;
	}, [events]);

	const windowLabel = metric === "price_change_pct" ? ` over ${WINDOWS[windowSeconds]}` : "";

	async function save() {
		if (!supported || threshold.trim() === "" || token.trim().length < 2) return;
		setBusy("create");
		setNotice(null);
		const input = {
			chain: chain.trim(),
			token_address: token.trim(),
			metric: metric as AlertMetric,
			operator,
			threshold: threshold.trim(),
			window_seconds: metric === "price_change_pct" ? windowSeconds : null,
			enabled: true,
			cooldown_seconds: 0,
		};
		if (mode === "fixture") {
			// A labelled sample row: nothing was stored and nothing was evaluated.
			const now = new Date().toISOString();
			setRules((current) => [
				{
					id: `alert-fixture-${Date.now().toString(36)}`,
					name: null,
					...input,
					last_evaluated_at: null,
					last_triggered_at: null,
					created_at: now,
					updated_at: now,
				},
				...current,
			]);
			setNotice({
				tone: "ok",
				text: "Fixture session: the rule is shown here only; no API stored it and nothing was evaluated.",
			});
		} else {
			const result = await createAlertRule(input);
			if (!result.ok) {
				setNotice({ tone: "err", text: `${result.code}: ${result.message}` });
			} else {
				setRules((current) => [result.data, ...current]);
				setNotice({ tone: "ok", text: `Rule saved · ${ruleState(result.data).label}` });
			}
		}
		setBusy(null);
	}

	async function toggle(rule: AlertRule) {
		setBusy(`toggle:${rule.id}`);
		setNotice(null);
		if (mode === "fixture") {
			setRules((current) =>
				current.map((row) => (row.id === rule.id ? { ...row, enabled: !row.enabled } : row)),
			);
			setNotice({ tone: "ok", text: "Fixture session: the toggle is local to this page." });
		} else {
			const result = await updateAlertRule(rule.id, { enabled: !rule.enabled });
			if (!result.ok) {
				setNotice({ tone: "err", text: `${result.code}: ${result.message}` });
			} else {
				setRules((current) => current.map((row) => (row.id === rule.id ? result.data : row)));
			}
		}
		setBusy(null);
	}

	async function remove(rule: AlertRule) {
		setBusy(`delete:${rule.id}`);
		setNotice(null);
		if (mode === "fixture") {
			setRules((current) => current.filter((row) => row.id !== rule.id));
			setNotice({ tone: "ok", text: "Fixture session: the rule was removed from this page only." });
		} else {
			const result = await deleteAlertRule(rule.id);
			if (!result.ok) {
				setNotice({ tone: "err", text: `${result.code}: ${result.message}` });
			} else {
				setRules((current) => current.filter((row) => row.id !== rule.id));
				setEvents((current) => current.filter((event) => event.rule_id !== rule.id));
				setNotice({ tone: "ok", text: "Rule deleted." });
			}
		}
		setBusy(null);
	}

	async function checkNow(rule: AlertRule) {
		setBusy(`check:${rule.id}`);
		setNotice(null);
		if (mode === "fixture") {
			setNotice({
				tone: "ok",
				text: "Fixture session: evaluation runs on the server, not in this browser.",
			});
		} else {
			const result = await evaluateAlertRule(rule.id);
			if (!result.ok) {
				setNotice({ tone: "err", text: `${result.code}: ${result.message}` });
			} else {
				setEvents((current) => [...result.data.events, ...current]);
				setRules((current) =>
					current.map((row) =>
						row.id === rule.id
							? {
									...row,
									last_evaluated_at: new Date().toISOString(),
									last_triggered_at:
										result.data.triggered > 0
											? new Date().toISOString()
											: row.last_triggered_at,
								}
							: row,
					),
				);
				setNotice({
					tone: "ok",
					text: `Checked now: ${result.data.triggered} triggered, ${result.data.failed} failed of ${result.data.evaluated}.`,
				});
			}
		}
		setBusy(null);
	}

	return (
		<div className={styles.rules}>
			<h4>New alert</h4>
			<div className={styles.ruleLine}>
				When
				<input
					className={styles.slot}
					aria-label="Chain"
					value={chain}
					onChange={(event) => setChain(event.target.value)}
					placeholder="solana"
				/>
				<input
					className={`${styles.slot} ${styles.mono}`}
					aria-label="Token address"
					value={token}
					onChange={(event) => setToken(event.target.value)}
					placeholder="Token address"
					spellCheck={false}
				/>
				<select
					className={styles.slot}
					aria-label="Metric"
					value={metric}
					onChange={(event) => setMetric(event.target.value as MetricId)}
				>
					{METRICS.map((item) => (
						<option value={item.id} key={item.id}>
							{item.label}
							{item.supported ? "" : " · no API yet"}
						</option>
					))}
				</select>
				<select
					className={`${styles.slot} ${styles.green}`}
					aria-label="Operator"
					value={operator}
					onChange={(event) => setOperator(event.target.value as AlertOperator)}
				>
					<option value="above">rises above</option>
					<option value="below">drops below</option>
				</select>
				<input
					className={`${styles.slot} ${styles.mono}`}
					aria-label="Threshold"
					value={threshold}
					onChange={(event) => setThreshold(event.target.value)}
					placeholder="Threshold"
					inputMode="decimal"
				/>
				{metric === "price_change_pct" && (
					<select
						className={styles.slot}
						aria-label="Window"
						value={windowSeconds}
						onChange={(event) => setWindowSeconds(Number(event.target.value))}
					>
						{Object.entries(WINDOWS).map(([seconds, label]) => (
							<option value={seconds} key={seconds}>
								{label}
							</option>
						))}
					</select>
				)}
			</div>

			<div className={`${styles.ruleLine} ${styles.then}`}>
				tell me in the app
				<span className={styles.note}>
					· the server evaluates the rule; this build has no push channel
				</span>
			</div>

			<p className={styles.preview} aria-live="polite">
				When <b>{shortToken(token)}</b> on <b>{chain || "the chain"}</b> {meta.phrase}{" "}
				{operator === "above" ? "above" : "below"} <b>{threshold || "…"}</b>
				{windowLabel}.
			</p>

			{!supported && (
				<p className={styles.note}>
					The API serves no {meta.label} metric yet, so this rule cannot be stored. Price,
					% change and volume are served.
				</p>
			)}

			<div className={styles.foot}>
				<span className={styles.note}>
					A saved rule is not a fired alert: the history below is the server&apos;s own record.
				</span>
				<button
					type="button"
					className="btn primary"
					disabled={!supported || busy !== null || threshold.trim() === "" || token.trim().length < 2}
					onClick={() => void save()}
				>
					{busy === "create" ? "Saving…" : "Create alert"}
				</button>
			</div>

			{notice && (
				<div className={`notice ${notice.tone}`} role="status">
					{notice.text}
				</div>
			)}

			<h4>Your alerts</h4>
			{rules.length === 0 ? (
				<p className={styles.note}>No alert rule is stored.</p>
			) : (
				<div className={styles.myrules}>
					{rules.map((rule) => {
						const state = ruleState(rule);
						const event = latestEvent.get(rule.id);
						return (
							<div className={styles.row} key={rule.id}>
								<div>
									When <b>{shortToken(rule.token_address)}</b> on <b>{rule.chain}</b>{" "}
									{metricMeta(rule.metric as MetricId).label}{" "}
									{rule.operator === "above" ? "rises above" : "drops below"}{" "}
									<b>{rule.threshold}</b>
									{rule.window_seconds ? ` over ${WINDOWS[rule.window_seconds]}` : ""}
									<br />
									<small>
										{state.label}
										{event ? ` · ${eventLine(event)}` : ""}
									</small>
								</div>
								<Badge tone={rule.enabled ? "ok" : "ghost"}>
									{rule.enabled ? "On" : "Paused"}
								</Badge>
								<div className="row">
									<button
										type="button"
										className="btn sm"
										disabled={busy !== null}
										onClick={() => void checkNow(rule)}
									>
										{busy === `check:${rule.id}` ? "Checking…" : "Check now"}
									</button>
									<button
										type="button"
										className="btn sm ghost"
										disabled={busy !== null}
										onClick={() => void toggle(rule)}
									>
										{rule.enabled ? "Pause" : "Resume"}
									</button>
									<button
										type="button"
										className="btn sm ghost"
										disabled={busy !== null}
										onClick={() => void remove(rule)}
									>
										Delete
									</button>
								</div>
							</div>
						);
					})}
				</div>
			)}
		</div>
	);
}
