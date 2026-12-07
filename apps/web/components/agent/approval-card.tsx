// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { ApprovalCard as SharedApprovalCard } from "@ezchain/ui";
import type { ApprovalFact, ApprovalState } from "@ezchain/ui";

import { ConfirmButton } from "@/components/confirm/confirm-button";
import type { WarningReason } from "@/components/warning";

/**
 * The app's approval card: the shared card from @ezchain/ui, with the product's one
 * confirm key in its hold slot. Every field is the server's; the key is the same
 * ConfirmButton as the ticket, so there is no second hold implementation.
 */
export function ApprovalCard({
	title = "Approve a paper order",
	facts = [
		{ label: "Order", value: "Buy BONK · market" },
		{ label: "Amount", value: "$100.00 · paper" },
		{ label: "Quote", value: "paper mark · 1 s" },
		{ label: "Book after", value: "4.8% BONK" },
	],
	reasons = [],
	warnings = [],
	expiresAt = null,
	agentWords = "The agent asked for this action in Ask mode.",
	note = null,
	state,
	testId,
	onApprove,
	onReject,
	onCancel,
}: {
	title?: string;
	facts?: readonly ApprovalFact[];
	reasons?: readonly WarningReason[];
	warnings?: readonly WarningReason[];
	expiresAt?: string | null;
	agentWords?: string | null;
	note?: string | null;
	state?: ApprovalState;
	testId?: string;
	onApprove?: () => void;
	onReject?: (note: string) => void;
	onCancel?: () => void;
}) {
	return (
		<SharedApprovalCard
			title={title}
			facts={facts}
			reasons={reasons}
			warnings={warnings}
			expiresAt={expiresAt}
			agentWords={agentWords}
			note={note}
			state={state}
			testId={testId}
			onApprove={onApprove}
			onReject={onReject}
			onCancel={onCancel}
			hold={({ disabled, onConfirm }) => (
				<ConfirmButton
					label="Hold to approve"
					variant="agent"
					size="lg"
					block={false}
					testId="approval-confirm"
					disabled={disabled}
					onConfirm={onConfirm}
				/>
			)}
		/>
	);
}
