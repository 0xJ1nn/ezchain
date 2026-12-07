// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useId, useState } from "react";
import { HoldButton } from "@/components/ui-hold";
import { Icon } from "@/components/brand/icon";
import { approveAgentOrder, rejectAgentOrder } from "@/lib/agent-stream";
import type { AgentApproval } from "@/lib/agent-types";

function money(value: string): string {
	// The API sends a decimal string; the card prints it with a unit. No arithmetic.
	return `$${value}`;
}

function shortAddress(address: string): string {
	return address.length <= 12 ? address : `${address.slice(0, 6)}…${address.slice(-4)}`;
}

function expiry(at: string | null | undefined): string | null {
	if (!at) return null;
	const date = new Date(at);
	if (Number.isNaN(date.getTime())) return at;
	return date.toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit", hour12: false });
}

/**
 * The board's approval card filled from one real ApprovalOut.
 *
 * Every field is the server's: the stored intent, the risk decision and its
 * reason codes. No field is editable, and the decision is a 650 ms hold
 * (pointer or Space/Enter) or a rejection that must carry a reason. A decided
 * card keeps its record instead of disappearing.
 */
export function AgentApprovalCard({
	approval,
	disabled,
	disabledReason,
	onDecided,
}: {
	approval: AgentApproval;
	disabled: boolean;
	disabledReason?: string;
	onDecided: (next: AgentApproval) => void;
}) {
	const reasonId = useId();
	const [row, setRow] = useState(approval);
	const [rejecting, setRejecting] = useState(false);
	const [reason, setReason] = useState("");
	const [pending, setPending] = useState(false);
	const [error, setError] = useState<{ code: string; message: string } | null>(null);
	const [announcement, setAnnouncement] = useState("");

	const pendingDecision = row.status === "pending" && row.next_action === "approve_or_reject";
	const locked = disabled || !pendingDecision || pending;
	const warnings = row.risk_decision.warnings ?? [];
	const reasons = row.risk_decision.reasons ?? [];
	const expires = expiry(row.expires_at);

	async function approve() {
		if (locked) return;
		setPending(true);
		setError(null);
		try {
			const next = await approveAgentOrder(row.id);
			setRow(next);
			setAnnouncement(`Approved · ${next.status}`);
			onDecided(next);
		} catch (caught) {
			const typed = caught as { code?: string; message?: string };
			setError({ code: typed.code ?? "APPROVAL_FAILED", message: typed.message ?? "the approval failed" });
		} finally {
			setPending(false);
		}
	}

	async function reject(event: React.FormEvent<HTMLFormElement>) {
		event.preventDefault();
		if (locked) return;
		if (!reason.trim()) {
			setError({ code: "NOTE_REQUIRED", message: "A rejection needs your reason." });
			return;
		}
		setPending(true);
		setError(null);
		try {
			const next = await rejectAgentOrder(row.id, reason.trim());
			setRow(next);
			setRejecting(false);
			setAnnouncement(`Rejected · ${next.status}`);
			onDecided(next);
		} catch (caught) {
			const typed = caught as { code?: string; message?: string };
			setError({ code: typed.code ?? "APPROVAL_FAILED", message: typed.message ?? "the rejection failed" });
		} finally {
			setPending(false);
		}
	}

	return (
		<article
			className="approve"
			data-testid="agent-approval"
			data-approval-id={row.id}
			data-status={row.status}
			aria-label={`Approval: ${row.intent.side} ${money(row.intent.amount_usd)} on ${row.intent.chain}`}
		>
			<header className="hd">
				<span className="dot" aria-hidden="true" />
				<b>
					{row.intent.side} {money(row.intent.amount_usd)}
				</b>
				{expires && pendingDecision && (
					<span className="exp">
						<Icon name="time" size={16} />
						by {expires}
					</span>
				)}
				{!pendingDecision && <span className="badge">{row.status}</span>}
			</header>
			<div className="bd">
				<div className="order">
					<div>
						<div className="amt num">{money(row.intent.amount_usd)}</div>
						<div className="q">
							{row.intent.side} · {row.intent.chain} · {shortAddress(row.intent.token_address)}
						</div>
					</div>
					<span className="badge ghost">{row.mode}</span>
				</div>
				<dl className="facts">
					<div>
						<dt>Order</dt>
						<dd>{row.order_id}</dd>
					</div>
					<div>
						<dt>Reduce only</dt>
						<dd>{row.intent.reduce_only ? "yes" : "no"}</dd>
					</div>
					<div>
						<dt>Strategy</dt>
						<dd>{row.intent.strategy_id ?? "none"}</dd>
					</div>
					<div>
						<dt>Raised</dt>
						<dd>{row.created_at}</dd>
					</div>
				</dl>
				{(warnings.length > 0 || reasons.length > 0) && (
					<div className="risk" data-testid="approval-risk">
						<b>Server risk</b>
						{reasons.map((entry) => (
							<div key={`r-${entry.code}`}>
								<code>{entry.code}</code>
								{entry.message}
							</div>
						))}
						{warnings.map((entry) => (
							<div key={`w-${entry.code}`}>
								<code>{entry.code}</code>
								{entry.message}
							</div>
						))}
					</div>
				)}
				{row.execution_reason && (
					<div className="risk">
						<b>Execution</b>
						<div>{row.execution_reason}</div>
					</div>
				)}
				{row.decision_note && (
					<div className="why">
						<span className="label">Your note</span>
						<p>{row.decision_note}</p>
					</div>
				)}
				{rejecting && (
					<form className="reject" onSubmit={reject}>
						<label htmlFor={reasonId}>Reason for rejecting</label>
						<input
							id={reasonId}
							autoFocus
							value={reason}
							maxLength={1000}
							onChange={(event) => setReason(event.target.value)}
							onKeyDown={(event) => {
								if (event.key === "Escape") {
									event.preventDefault();
									setRejecting(false);
									setError(null);
								}
							}}
							disabled={pending}
						/>
						<div className="row">
							<button
								type="button"
								className="btn sm"
								onClick={() => {
									setRejecting(false);
									setError(null);
								}}
								disabled={pending}
							>
								Cancel
							</button>
							<button type="submit" className="btn sm sell" disabled={pending}>
								Reject order
							</button>
						</div>
					</form>
				)}
			</div>
			{error && (
				<p className="note err" role="alert">
					{error.code}: {error.message}
				</p>
			)}
			{disabled && disabledReason && <p className="pnote">{disabledReason}</p>}
			<footer className="acts">
				<button
					type="button"
					className="btn"
					disabled={locked || rejecting}
					onClick={() => {
						setRejecting(true);
						setError(null);
					}}
				>
					Reject
				</button>
				<HoldButton
					variant="agent"
					size="lg"
					disabled={locked || rejecting}
					onConfirm={approve}
				>
					Hold to approve
				</HoldButton>
			</footer>
			<p className="sr-only" role="status" aria-live="polite">
				{announcement}
			</p>
		</article>
	);
}
