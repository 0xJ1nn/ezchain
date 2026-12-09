// SPDX-License-Identifier: AGPL-3.0-or-later
// Shared UI components and tokens.
//
// The package owns the presentational layer only: components receive typed view
// models, render them, and never fetch, compute money or read a key.
export { Badge, LiveDot, type Tone } from "./primitives";
export {
	MarketDelta,
	MarketMovers,
	MarketSpark,
	MarketTable,
	MoverSpark,
	Unknown,
	type LinkRenderer,
	type MarketRowView,
	type MoverView,
} from "./market";
export const UI_PACKAGE = "@ezchain/ui";
