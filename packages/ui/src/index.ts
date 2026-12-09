// SPDX-License-Identifier: AGPL-3.0-or-later
// Shared UI primitives. Tokens are the first stable surface:
// design/tokens.json -> tokens.css. Components below are presentational only:
// they take formatted view models from a caller and hold no API or money logic.
export const UI_PACKAGE = "@ezchain/ui";

export { Warning, WarningList, type WarningReason } from "./warning";

export { ApprovalCard, type ApprovalFact, type ApprovalHeadline } from "./approval";
export { APPROVAL_STATES, type ApprovalState } from "./approval-states";
