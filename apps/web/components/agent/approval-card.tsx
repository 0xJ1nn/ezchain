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
 * no second hold implementation.
 */
export function ApprovalCard({
	title = "Approve this order?",
	headline = null,
	facts = [
		{ label: "Order", value: "Market" },
		{ label: "Stop", value: "−6% · $3,301.45" },
		{ label: "Quote", value: "Coinbase · 1 s" },
		{ label: "Worst case", value: "−$30.00", tone: "down" as const },
		{ label: "Book after", value: "4.8% ETH" },
		{ label: "Budget left", value: "$1,500" },
	],
	reasons = [],
	warnings = [],
	expiresAt = null,
	agentWords = "The agent asked for this action in Ask mode.",
	note = null,
	state,
	locked = false,
	testId,
	onApprove,
	onReject,
	onCancel,
}: {
	title?: string;
	headline?: ApprovalHeadline | null;
	facts?: readonly ApprovalFact[];
	reasons?: readonly WarningReason[];
	warnings?: readonly WarningReason[];
	expiresAt?: string | null;
	agentWords?: string | null;
	note?: string | null;
	state?: ApprovalState;
	locked?: boolean;
	testId?: string;
	onApprove?: () => void;
	onReject?: (note: string) => void;
	onCancel?: () => void;
}) {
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
			testId={testId}
			onApprove={onApprove}
			onReject={onReject}
			onCancel={onCancel}
			hold={({ disabled, onConfirm }) => (
				<ConfirmButton
					label="Approve buy"
					variant="buy"
					block={false}
					testId="approval-confirm"
					disabled={disabled}
					onConfirm={onConfirm}
				/>
			)}
		/>
	);
}
