// SPDX-License-Identifier: AGPL-3.0-or-later
// The one table that maps a watchlist column key to the field name the alerts API
// serves (`apps/api/src/ezchain_api/services/alerts/evaluate.py` FIELDS). The dialog
// offers only the columns listed here; a column with no served name is left out rather
// than sent under its column key, which the server refuses (METADATA_ALERT_INVALID_RULE).
//
// Left out on purpose:
// - `checks` (a count of passed safety checks) has no served field.
// - `vol` (24h volume) has none either: the server serves buy and sell volume per
//   window separately, never their sum, so one rule cannot carry the column's value.

export type AlertWindow = "5m" | "1h" | "6h" | "24h";

export const ALERT_WINDOWS: readonly AlertWindow[] = ["5m", "1h", "6h", "24h"];

/** Column key -> served field name for the chosen window. */
export const ALERT_FIELD_BY_COLUMN: Readonly<Record<string, (window: AlertWindow) => string>> = {
	price: () => "market.price_usd",
	c5: (window) => `windows.${window}.price_change_pct`,
	c1: (window) => `windows.${window}.price_change_pct`,
	c24: (window) => `windows.${window}.price_change_pct`,
	liq: () => "market.liquidity_usd",
	mc: () => "market.market_cap_usd",
	fdv: () => "market.fdv_usd",
	hold: () => "holders.count",
	top10: () => "holders.top_10_pct",
	dev: () => "holders.dev_holdings_pct",
	txns: (window) => `windows.${window}.buys`,
	makers: (window) => `windows.${window}.buying_makers`,
	bsr: (window) => `windows.${window}.bsr`,
	age: () => "pair_age_seconds",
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
	"txns",
	"makers",
	"bsr",
	"age",
];

/** The served name for a column key and window, or undefined when the column has none. */
export function alertFieldName(columnKey: string, window: AlertWindow): string | undefined {
	return ALERT_FIELD_BY_COLUMN[columnKey]?.(window);
}

// The change columns carry their window in the key (c5 is the 5m change, and so on),
// so a served windows.*.price_change_pct name reads back as that column, not the first.
const INHERENT_WINDOW: Readonly<Record<string, AlertWindow>> = {
	c5: "5m",
	c1: "1h",
	c24: "24h",
};

/** The column key a served field name came from, or null when no column maps to it. */
export function alertColumnForField(field: string): string | null {
	const windowed = /^windows\.([^.]+)\.(.+)$/.exec(field);
	if (windowed) {
		const [, window, suffix] = windowed;
		const matches = ALERT_COLUMN_KEYS.filter(
			(key) => alertFieldName(key, window as AlertWindow) === field,
		);
		if (matches.length === 0) return null;
		if (suffix === "price_change_pct") {
			const inherent = matches.find((key) => INHERENT_WINDOW[key] === window);
			if (inherent) return inherent;
		}
		return matches[0]!;
	}
	return ALERT_COLUMN_KEYS.find((key) => alertFieldName(key, "5m") === field) ?? null;
}
