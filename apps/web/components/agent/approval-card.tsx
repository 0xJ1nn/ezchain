// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { ApprovalCard as SharedApprovalCard } from "@ezchain/ui";
import type { ApprovalFact, ApprovalHeadline, ApprovalState } from "@ezchain/ui";

import { Orb } from "@/components/brand/orb";
import { ConfirmButton } from "@/components/confirm/confirm-button";
import type { WarningReason } from "@/components/warning";

/**
 * The app's approval card: the shared card from @ezchain/ui, with the board's orb
 * in its header slot and the product's one confirm key as its hold. Every field
 * is the server's; the key is the same ConfirmButton as the ticket, so there is
 * no second hold implementation. The key names the order's own side, and the facts
 * have no default: a missing fact must never be filled with a sample figure.
 * The key is the board's 40 px size (`md`), the same height as Reject, not the
 * ticket's 52 px `xl`.
 */
export function ApprovalCard({
	title = "Approve this order?",
	headline = null,
	facts,
	reasons = [],
	warnings = [],
	expiresAt = null,
	agentWords = null,
	note = null,
	state,
	locked = false,
	approveLocked,
	rejectLocked,
	testId,
	onApprove,
	onReject,
	onCancel,
}: {
	title?: string;
	headline?: ApprovalHeadline | null;
	facts: readonly ApprovalFact[];
	reasons?: readonly WarningReason[];
	warnings?: readonly WarningReason[];
	expiresAt?: string | null;
	agentWords?: string | null;
	note?: string | null;
	state?: ApprovalState;
	locked?: boolean;
	/** Only the approve hold disabled; defaults to `locked`. */
	approveLocked?: boolean;
	/** Only the Reject key disabled; defaults to `locked`. */
	rejectLocked?: boolean;
	testId?: string;
	onApprove?: () => void;
	onReject?: (note: string) => void;
	onCancel?: () => void;
}) {
	const sells = headline?.sideTone === "down";
	return (
		<SharedApprovalCard
			title={title}
			headline={headline}
			orb={<Orb state="approval" size={22} />}
			facts={facts}
			reasons={reasons}
			warnings={warnings}
			expiresAt={expiresAt}
			agentWords={agentWords}
			note={note}
			state={state}
			locked={locked}
			approveLocked={approveLocked}
			rejectLocked={rejectLocked}
			testId={testId}
			onApprove={onApprove}
			onReject={onReject}
			onCancel={onCancel}
			hold={({ disabled, onConfirm }) => (
				<ConfirmButton
					label={headline ? `Approve ${headline.side.toLowerCase()}` : "Approve"}
					variant={sells ? "sell" : "buy"}
					size="md"
					block={false}
					testId="approval-confirm"
					disabled={disabled}
					onConfirm={onConfirm}
				/>
			)}
		/>
	);
}
