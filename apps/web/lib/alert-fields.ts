// SPDX-License-Identifier: AGPL-3.0-or-later
// The one table that maps a watchlist column key to the field name the alerts API
// serves (`apps/api/src/ezchain_api/services/alerts/evaluate.py` FIELDS). The dialog
// offers only the columns listed here; a column with no served name is left out rather
// than sent under its column key, which the server refuses (METADATA_ALERT_INVALID_RULE).
//
// The map is one to one: a column always means the same served field. The rule's
// window is separate - it is only how far back the server compares two readings of
// that field, so `c5` is always `windows.5m.price_change_pct` whatever window the
// rule carries.
//
// Left out on purpose:
// - `checks` (a count of passed safety checks) has no served field.
// - `vol` (24h volume) has none either: the server serves buy and sell volume per
//   window separately, never their sum, so one rule cannot carry the column's value.
// - `txns` and `makers` show buys and sells together for the same reason: the server
//   serves only the halves (`buys`, `buying_makers`), never their sum.

export type AlertWindow = "5m" | "1h" | "6h" | "24h";

export const ALERT_WINDOWS: readonly AlertWindow[] = ["5m", "1h", "6h", "24h"];

/** Column key -> served field name. One column, one field. */
export const ALERT_FIELD_BY_COLUMN: Readonly<Record<string, string>> = {
	price: "market.price_usd",
	c5: "windows.5m.price_change_pct",
	c1: "windows.1h.price_change_pct",
	c24: "windows.24h.price_change_pct",
	liq: "market.liquidity_usd",
	mc: "market.market_cap_usd",
	fdv: "market.fdv_usd",
	hold: "holders.count",
	top10: "holders.top_10_pct",
	dev: "holders.dev_holdings_pct",
	bsr: "windows.24h.bsr",
	age: "pair_age_seconds",
};

/** The column keys the alert dialog may offer, in the watchlist's board order. */
export const ALERT_COLUMN_KEYS: readonly string[] = [
	"price",
	"c5",
	"c1",
	"c24",
	"liq",
	"mc",
	"fdv",
	"hold",
	"top10",
	"dev",
	"bsr",
	"age",
];

/** The served name for a column key, or undefined when the column has none. */
export function alertFieldName(columnKey: string): string | undefined {
	return ALERT_FIELD_BY_COLUMN[columnKey];
}

/** The column key a served field name came from, or null when no column maps to it. */
export function alertColumnForField(field: string): string | null {
	return ALERT_COLUMN_KEYS.find((key) => alertFieldName(key) === field) ?? null;
}
