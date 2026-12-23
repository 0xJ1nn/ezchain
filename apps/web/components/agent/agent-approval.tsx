// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useEffect, useRef, useState } from "react";
import type { ApprovalFact, ApprovalHeadline, ApprovalState } from "@ezchain/ui";

import { ApprovalCard } from "@/components/agent/approval-card";
import { AgentPinDialog } from "@/components/agent-pin-dialog";
import { approveAgentOrder, rejectAgentOrder } from "@/lib/agent-stream";
import type { AgentApproval } from "@/lib/agent-types";

function money(value: string): string {
	// The API sends a decimal string; the card prints it with a unit. No arithmetic.
	return `$${value}`;
}

function shortAddress(address: string): string {
	return address.length <= 12 ? address : `${address.slice(0, 6)}…${address.slice(-4)}`;
}

function capitalise(side: string): string {
	return side.charAt(0).toUpperCase() + side.slice(1).toLowerCase();
}

function failure(caught: unknown): { code: string; message: string } {
	const typed = caught as { code?: string; message?: string };
	return {
		code: typed.code ?? "APPROVAL_FAILED",
		message: typed.message ?? "the approval failed",
	};
}

/** The approval lifecycle in the shared card's declared states. */
function cardState(approval: AgentApproval): ApprovalState {
	if (approval.status === "pending") {
		if (approval.risk_decision.allowed === false) return "risk-blocked";
		return approval.next_action === "execute" ? "executing" : "pending";
	}
	if (approval.status === "approved") return "executing";
	return approval.status;
}

function headline(approval: AgentApproval): ApprovalHeadline {
	const intent = approval.intent;
	const symbol = typeof intent.symbol === "string" && intent.symbol ? intent.symbol : undefined;
	return {
		symbol,
		side: capitalise(intent.side),
		sideTone: intent.side.toLowerCase() === "sell" ? "down" : "up",
		amount: money(intent.amount_usd),
		quote: `${intent.chain} · ${shortAddress(intent.token_address)}`,
		mode: approval.mode.toUpperCase(),
		modeTone: approval.mode.toLowerCase() === "live" ? "live" : "paper",
	};
}

/**
 * The board's two fact rows the server actually sends for this order. A limit
 * price means a limit order and its absence means a market order (the stored
 * intent's own rule); the stop row appears only when the intent carries one.
 */
function facts(approval: AgentApproval): ApprovalFact[] {
	const intent = approval.intent;
	const rows: ApprovalFact[] = [
		{
			label: "Order",
			value: intent.limit_price ? `Limit · ${money(intent.limit_price)}` : "Market",
		},
	];
	if (intent.stop_loss_pct) {
		rows.push({ label: "Stop", value: `−${intent.stop_loss_pct}%`, tone: "down" });
	}
	return rows;
}

/**
 * One real ApprovalOut on the shared card from @ezchain/ui (#848, the board)
 * card. The server owns every field; this adapter only formats the stored
 * intent, the risk reasons and warnings, and the expiry. No field is editable,
 * the decision is the shared card's hold or a rejection carrying a reason, and
 * a decided card keeps its record. The API sends no agent words, quote, book
 * share or budget for an approval, so those board rows stay out until it does.
 */
export function AgentApprovalCard({
	approval,
	disabled = false,
	approveDisabled,
	rejectDisabled,
	disabledReason,
	onDecided,
}: {
	approval: AgentApproval;
	/** Disables both keys; `approveDisabled`/`rejectDisabled` override per key. */
	disabled?: boolean;
	/** Only approving is off (an armed kill switch and a non-exit order). */
	approveDisabled?: boolean;
	/** Only rejecting is off. An armed kill switch never sets this. */
	rejectDisabled?: boolean;
	disabledReason?: string;
	onDecided: (next: AgentApproval) => void;
}) {
	const [row, setRow] = useState(approval);
	const [pending, setPending] = useState(false);
	const [error, setError] = useState<{ code: string; message: string } | null>(null);
	const [askingPin, setAskingPin] = useState(false);

	// A queue re-read can decide this order elsewhere; adopt that decision.
	// Keyed on the status alone, so a re-read that changes nothing the person
	// is doing never drops a hold in progress.
	const status = approval.status;
	const latest = useRef(approval);
	latest.current = approval;
	useEffect(() => {
		setRow(latest.current);
	}, [status]);

	const approveOff = pending || (approveDisabled ?? disabled);
	const rejectOff = pending || (rejectDisabled ?? disabled);
	const reasons = row.risk_decision.reasons ?? [];
	const warnings = row.risk_decision.warnings ?? [];

	async function approve() {
		if (approveOff) return;
		setPending(true);
		setError(null);
		try {
			const next = await approveAgentOrder(row.id);
			setRow(next);
			onDecided(next);
		} catch (caught) {
			const typed = failure(caught);
			// Nothing was approved yet: the API wants the person's PIN with this order.
			if (typed.code === "PERMISSION_PIN_REQUIRED") setAskingPin(true);
			else setError(typed);
		} finally {
			setPending(false);
		}
	}

	async function approveWithPin(pin: string) {
		try {
			const next = await approveAgentOrder(row.id, undefined, pin);
			setAskingPin(false);
			setRow(next);
			onDecided(next);
			return null;
		} catch (caught) {
			const typed = failure(caught);
			// A wrong or locked PIN can be retried in place. Any other answer is about the
			// order itself, so it belongs on the card.
			if (typed.code.startsWith("PERMISSION_PIN_")) return typed;
			setAskingPin(false);
			setError(typed);
			return null;
		}
	}

	async function reject(note: string) {
		if (rejectOff) return;
		setPending(true);
		setError(null);
		try {
			const next = await rejectAgentOrder(row.id, note);
			setRow(next);
			onDecided(next);
		} catch (caught) {
			const typed = caught as { code?: string; message?: string };
			setError({ code: typed.code ?? "APPROVAL_FAILED", message: typed.message ?? "the rejection failed" });
		} finally {
			setPending(false);
		}
	}

	return (
		<div data-testid="agent-approval" data-approval-id={row.id} data-status={row.status}>
			<ApprovalCard
				testId={`agent-approval-card-${row.id}`}
				headline={headline(row)}
				facts={facts(row)}
				reasons={reasons}
				warnings={warnings}
				expiresAt={row.expires_at ?? null}
				agentWords={null}
				state={cardState(row)}
				approveLocked={approveOff}
				rejectLocked={rejectOff}
				onApprove={() => void approve()}
				onReject={(note) => void reject(note)}
			/>
			{row.execution_reason && <p className="pnote">Execution: {row.execution_reason}</p>}
			{row.decision_note && <p className="pnote">Your note: {row.decision_note}</p>}
			{error && (
				<p className="note err" role="alert">
					{error.code}: {error.message}
				</p>
			)}
			{(approveOff || rejectOff) && disabledReason && <p className="pnote">{disabledReason}</p>}
			{askingPin && (
				<AgentPinDialog
					title="Approve this order?"
					intro={<p>Your PIN is set, so approving an order needs it.</p>}
					pinLabel="Enter your PIN"
					showPinLabel
					action="Hold to approve"
					onConfirm={approveWithPin}
					onClose={() => setAskingPin(false)}
				/>
			)}
		</div>
	);
}
