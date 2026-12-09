// SPDX-License-Identifier: AGPL-3.0-or-later
// Shared UI components and tokens.
//
// The package owns the presentational layer only: components receive typed view
// models, render them, and never fetch, compute money or read a key.
export { Badge, LiveDot, type Tone } from "./primitives";
export { CostSheet, type CostSheetView } from "./cost-sheet";
export {
	QuickTradeBar,
	type QuickTradeFormatters,
	type QuickTradeOrder,
	type QuickTradeQuote,
	type QuickTradeReason,
	type QuickTradeResult,
	type QuickTradeSide,
} from "./quick-trade-bar";
export const UI_PACKAGE = "@ezchain/ui";
