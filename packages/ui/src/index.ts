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
export {
	PositionTile,
	TILE_STATES,
	TILE_STATE_LABELS,
	type PositionTileView,
	type TileChart,
	type TileLevel,
	type TileMarketCell,
	type TileMoneyCell,
	type TileState,
	type TileStep,
	type TileTone,
} from "./position-tile";
export const UI_PACKAGE = "@ezchain/ui";

export { Warning, WarningList, type WarningReason } from "./warning";

export { ApprovalCard, type ApprovalFact, type ApprovalHeadline } from "./approval";
export { APPROVAL_STATES, type ApprovalState } from "./approval-states";
