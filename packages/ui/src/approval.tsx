// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";

import { Warning, type WarningReason } from "./warning";
import type { ApprovalState } from "./approval-states";
import styles from "./approval.module.css";

/**
 * The approval card from design/brand (agent.html, kit.js ezApprove), with its one
 * declared lifecycle. The server owns every field: the facts, the reason codes, the
 * expiry and the state. The agent's words sit in their own labelled box, and nothing
 * here can edit the stored order the server executes.
 *
 * The hold is not re-implemented here. The caller passes the product's one confirm key
 * (ConfirmButton, #765) through `hold`, so this card and the ticket share the same
 * 650 ms gesture and the same Confirm-with setting.
 */

/** One server fact, already formatted by the server or its formatter. */
export interface ApprovalFact {
	label: string;
	value: string;
	/** A losing figure takes the board's down ink; an ordinary fact takes none. */
	tone?: "up" | "down";
}

/** The board card's headline order, already formatted by the server. */
export interface ApprovalHeadline {
	/** Token symbol when the server sends one; the disc shows its first letter. Without one there is no disc. */
	symbol?: string;
	/** The disc's colour, from the caller's token view model. */
	color?: string;
	side: string;
	sideTone?: "up" | "down";
	amount: string;
	quote?: string;
	mode?: string;
	/** The board's mode pill tone: a paper tint, or the live red fill. */
	modeTone?: "paper" | "live";
}

const STATUS: Record<ApprovalState, { text: string; tone: "muted" | "warn" | "ok" | "err" }> = {
	pending: { text: "", tone: "muted" },
	executing: { text: "Executing the stored order…", tone: "warn" },
	executed: { text: "Executed by the server.", tone: "ok" },
	rejected: { text: "Rejected.", tone: "err" },
	expired: { text: "Expired before a decision.", tone: "muted" },
	superseded: { text: "Superseded by a newer approval.", tone: "muted" },
	failed: { text: "Execution failed.", tone: "err" },
	"risk-blocked": { text: "Blocked by the server's risk check.", tone: "err" },
};

function clock(seconds: number): string {
	const safe = Math.max(0, Math.floor(seconds));
	return `${Math.floor(safe / 60)}:${String(safe % 60).padStart(2, "0")}`;
}

export function ApprovalCard({
	title,
	headline = null,
	orb = null,
	locked = false,
	approveLocked,
	rejectLocked,
	facts,
	reasons = [],
	warnings = [],
	expiresAt = null,
	agentWords = null,
	note = null,
	state,
	hold,
	testId = "approval-card",
	onApprove,
	onReject,
	onCancel,
}: {
	title: string;
	/** The board's order headline: coin disc, side and amount, the ≈ quote line and the mode pill. */
	headline?: ApprovalHeadline | null;
	/** The caller's orb, in the header's first slot; the app passes its own Orb. */
	orb?: ReactNode;
	/** Both decision keys disabled (for example a kill switch is armed); the card stays pending. */
	locked?: boolean;
	/** Only the approve hold disabled; defaults to `locked`. A kill switch armed
	    still allows a reduce-only exit, so its approve key stays on. */
	approveLocked?: boolean;
	/** Only the Reject key disabled; defaults to `locked`. Rejecting stays
	    possible while a kill switch is armed. */
	rejectLocked?: boolean;
	facts: readonly ApprovalFact[];
	/** Refusals from the server. A person cannot pass these. */
	reasons?: readonly WarningReason[];
	/** Choice findings from the server. A person passes these with the same hold. */
	warnings?: readonly WarningReason[];
	/** ISO time from the server; the header counts it down. */
	expiresAt?: string | null;
	/** The agent's own words, always in their labelled box. */
	agentWords?: string | null;
	/** The server's note on a decision, never the agent's. */
	note?: string | null;
	/** Controlled state from the server. Omitted, the card keeps its own demo state. */
	state?: ApprovalState;
	/** The product's one confirm key, wired to `onConfirm`. */
	hold: (args: { disabled: boolean; onConfirm: () => void }) => ReactNode;
	testId?: string;
	onApprove?: () => void;
	onReject?: (note: string) => void;
	onCancel?: () => void;
}) {
	const headingId = useId();
	const noteId = `${headingId}-note`;
	const [local, setLocal] = useState<ApprovalState>("pending");
	const [announcement, setAnnouncement] = useState("");
	const [rejecting, setRejecting] = useState(false);
	const [rejectNote, setRejectNote] = useState("");
	const [now, setNow] = useState<number | null>(null);
	const noteRef = useRef<HTMLTextAreaElement>(null);

	useEffect(() => {
		if (rejecting) noteRef.current?.focus();
	}, [rejecting]);

	useEffect(() => {
		if (!expiresAt) return;
		setNow(Date.now());
		const timer = window.setInterval(() => setNow(Date.now()), 1000);
		return () => window.clearInterval(timer);
	}, [expiresAt]);

	const remaining = useMemo(() => {
		if (!expiresAt || now === null) return null;
		const end = Date.parse(expiresAt);
		return Number.isNaN(end) ? null : (end - now) / 1000;
	}, [expiresAt, now]);

	const current = state ?? local;
	const effective: ApprovalState =
		current === "pending" && remaining !== null && remaining <= 0 ? "expired" : current;
	const status = STATUS[effective];
	const decided = effective !== "pending";
	const busy = effective === "executing";
	const approveOff = approveLocked ?? locked;
	const rejectOff = rejectLocked ?? locked;

	function announce(text: string) {
		setAnnouncement(text);
	}

	function approve() {
		setLocal("executing");
		announce("Approved. The server is executing the stored order.");
		onApprove?.();
	}

	function reject() {
		const trimmed = rejectNote.trim();
		if (!trimmed) return;
		setLocal("rejected");
		setRejecting(false);
		announce("Rejected with your reason.");
		onReject?.(trimmed);
	}

	function cancel() {
		setRejecting(false);
		setRejectNote("");
		announce("Cancelled. Nothing was decided.");
		onCancel?.();
	}

	return (
		<article
			className={styles.approve}
			data-testid={testId}
			data-state={effective}
			aria-labelledby={headingId}
		>
			<header className={styles.hd}>
				{orb}
				<b id={headingId}>{title}</b>
				{expiresAt && effective === "pending" && remaining !== null && (
					<span className={styles.exp} data-testid="approval-expiry">
						<svg viewBox="0 0 20 20" width="16" height="16" aria-hidden="true">
							<circle cx="10" cy="10" r="8" fill="none" stroke="var(--amber-a)" strokeWidth="2" />
							<circle cx="10" cy="10" r="8" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeDasharray="50.3" strokeDashoffset="16" />
						</svg>
						{clock(remaining)}
					</span>
				)}
			</header>

			<div className={styles.bd}>
				{headline && (
					<div className={styles.order} data-testid="approval-headline">
						{headline.symbol && (
							<span
								className={styles.coin}
								style={{ ["--c" as string]: headline.color ?? "var(--text-2)" }}
								aria-hidden="true"
							>
								{headline.symbol.charAt(0).toUpperCase()}
							</span>
						)}
						<div>
							<div className={styles.amt}>
								<span className={headline.sideTone === "down" ? styles.down : styles.up}>
									{headline.side}
								</span>{" "}
								{headline.amount}
							</div>
							{headline.quote && <div className={styles.q}>{headline.quote}</div>}
						</div>
						{headline.mode && (
							<span className={headline.modeTone === "live" ? styles.modeLive : styles.modePaper}>
								<span className={styles.modeDot} />
								{headline.mode}
							</span>
						)}
					</div>
				)}

				<dl className={styles.facts} data-testid="approval-facts">
					{facts.map((fact) => (
						<div key={fact.label} className={styles.kv}>
							<dt>{fact.label}</dt>
							<dd
								className={
									fact.tone === "down" ? styles.down : fact.tone === "up" ? styles.up : undefined
								}
							>
								{fact.value}
							</dd>
						</div>
					))}
				</dl>

				{(reasons.length > 0 || warnings.length > 0) && (
					<div className={styles.risk}>
						{reasons.length > 0 && (
							<div className={styles.riskGroup} data-testid="approval-reasons">
								{reasons.map((reason) => (
									<Warning key={reason.code} reason={reason} />
								))}
							</div>
						)}
						{warnings.length > 0 && (
							<div className={styles.riskGroup} data-testid="approval-warnings">
								{warnings.map((reason) => (
									<Warning key={reason.code} reason={reason} />
								))}
							</div>
						)}
					</div>
				)}

				{agentWords && (
					<div className={styles.why} data-testid="approval-agent-words">
						<span className={styles.label}>The agent&apos;s words</span>
						{agentWords}
					</div>
				)}

				{note && (
					<div className={styles.why} data-testid="approval-note" style={{ borderStyle: "solid" }}>
						<span className={styles.label}>Server note</span>
						{note}
					</div>
				)}
			</div>

			{(status.text || effective !== "pending") && (
				<div className={styles.state} data-tone={status.tone} data-testid="approval-status">
					{busy && <span className={styles.spinner} aria-hidden="true" />}
					{status.text}
				</div>
			)}

			{effective === "pending" &&
				(rejecting ? (
					<div className={styles.noteField}>
						<label htmlFor={noteId}>Why reject this order?</label>
						<textarea
							id={noteId}
							ref={noteRef}
							value={rejectNote}
							onChange={(event) => setRejectNote(event.target.value)}
							maxLength={1000}
						/>
						<div className={styles.row}>
							<button type="button" className="btn" onClick={cancel}>
								Cancel
							</button>
							<button type="button" className="btn danger" onClick={reject} disabled={!rejectNote.trim()}>
								Reject order
							</button>
						</div>
					</div>
				) : (
					<footer className={styles.acts}>
						<button
							type="button"
							className="btn"
							disabled={rejectOff}
							onClick={() => setRejecting(true)}
						>
							Reject
						</button>
						{hold({ disabled: decided || approveOff, onConfirm: approve })}
					</footer>
				))}

			<p className={styles.srOnly} role="status" aria-live="polite" data-testid="approval-announcement">
				{announcement}
			</p>
		</article>
	);
}
