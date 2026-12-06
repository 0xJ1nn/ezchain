// SPDX-License-Identifier: AGPL-3.0-or-later
// Shared UI primitives live here as the web app grows.
// Tokens are the first stable surface: design/tokens.json -> tokens.css.
// Components below are presentational only: they take formatted view models
// from a caller and hold no API or money logic.
export const UI_PACKAGE = "@ezchain/ui";

export { CostSheet, type CostLine } from "./components/cost-sheet";
export { PositionTile, type TileView } from "./components/position-tile";
export { MarketTable, type TableCell } from "./components/market-table";
export { LevelLines, type LevelLine } from "./components/level-lines";
