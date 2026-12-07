// SPDX-License-Identifier: AGPL-3.0-or-later
"use client";

import { useState } from "react";
import { ConfirmButton } from "@/components/confirm/confirm-button";
import { WarningList, type WarningReason } from "@/components/warning";

// The approval card from agent.html. Every field is text a keyboard or screen
// reader user can reach; the irreversible action is a 650 ms hold that works
// with a pointer, Space or Enter.
export function ApprovalCard({
	title = "Approve a paper order",
	facts = ["Buy BONK", "$100 · paper"],
	risk = "Uses the paper account only. No key, no venue, no signature.",
	why = "The agent asked for this action in Ask mode.",
	warnings = [],
	onApprove,
}: {
	title?: string;
	facts?: readonly string[];
	risk?: string;
	why?: string;
	/** The server's choice findings. A person passes them with the same hold. */
	warnings?: readonly WarningReason[];
	onApprove?: () => void;
}) {
	const [state, setState] = useState<"pending" | "approved" | "cancelled">("pending");

	return (
		<article className="approve" data-testid="approval-card" aria-label={title}>
			<header className="hd">
				<span className="dot" aria-hidden="true" />
				<b>{title}</b>
			</header>
			<div className="bd">
				<dl className="facts">
					{facts.map((fact) => (
						<div key={fact}>
							<dt>Detail</dt>
							<dd className="mono">{fact}</dd>
						</div>
					))}
				</dl>
				<div className="risk">
					<b>Risk</b>
					<p>{risk}</p>
				</div>
				{warnings.length > 0 && (
					<div data-testid="approval-warnings">
						<WarningList reasons={[...warnings]} />
					</div>
				)}
				<div className="why">
					<b>Why</b>
					<p>{why}</p>
				</div>
			</div>
			<footer className="acts">
				<button
					type="button"
					className="btn"
					onClick={() => setState("cancelled")}
					disabled={state !== "pending"}
				>
					Cancel
				</button>
				<ConfirmButton
					label="Hold to approve"
					variant="agent"
					size="lg"
					block={false}
					testId="approval-confirm"
					disabled={state !== "pending"}
					onConfirm={() => {
						setState("approved");
						onApprove?.();
					}}
				/>
			</footer>
			<p className="sr-only" role="status" aria-live="polite">
				{state === "approved" ? "Approved" : state === "cancelled" ? "Cancelled" : ""}
			</p>
			{state !== "pending" && <span className="approval-state">{state === "approved" ? "Approved" : "Cancelled"}</span>}
		</article>
	);
}
