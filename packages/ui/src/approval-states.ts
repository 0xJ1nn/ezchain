// SPDX-License-Identifier: AGPL-3.0-or-later
// The approval lifecycle and its declared state set. This module carries no
// "use client", so a server component (the gallery) can read the list; the card
// that renders it is in approval.tsx.

export type ApprovalState =
	| "pending"
	| "executing"
	| "executed"
	| "rejected"
	| "expired"
	| "superseded"
	| "failed"
	| "risk-blocked";

export const APPROVAL_STATES: readonly ApprovalState[] = [
	"pending",
	"executing",
	"executed",
	"rejected",
	"expired",
	"superseded",
	"failed",
	"risk-blocked",
];
