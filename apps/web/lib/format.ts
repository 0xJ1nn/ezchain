// SPDX-License-Identifier: AGPL-3.0-or-later
// Shared display formatters for fixture view models. Money is already computed by the
// server view model; these functions only format it. Unknown values are passed as null
// by the caller and must never become zero.

export const MINUS = "\u2212";

export function usd(n: number) {
	return `${n < 0 ? MINUS : ""}$${Math.abs(n).toLocaleString("en-US", {
		minimumFractionDigits: 2,
		maximumFractionDigits: 2,
	})}`;
}

export function signedUsd(n: number) {
	return `${n >= 0 ? "+" : MINUS}$${Math.abs(n).toLocaleString("en-US", {
		minimumFractionDigits: 2,
		maximumFractionDigits: 2,
	})}`;
}

export function usd0(n: number) {
	return `${n < 0 ? MINUS : ""}$${Math.abs(n).toLocaleString("en-US", {
		maximumFractionDigits: 0,
	})}`;
}

export function pct(n: number) {
	return `${n >= 0 ? "+" : MINUS}${Math.abs(n).toFixed(1)}%`;
}

export function signedNumber(n: number, digits = 2) {
	return `${n >= 0 ? "+" : MINUS}${Math.abs(n).toFixed(digits)}`;
}

/**
 * A token size in the board's compact form for a position line: 2.4M, 18.5K.
 *
 * Below a thousand the exact value is kept, so a small position never prints as a
 * false zero.
 */
export function compactAmount(n: number): string {
	if (Math.abs(n) >= 1000) {
		return n.toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 1 });
	}
	return n.toLocaleString("en-US", { maximumFractionDigits: 20 });
}

/**
 * The board's price precision for a position line: three significant digits and no
 * currency sign, so 0.00003142 reads 0.0000314.
 */
export function significantPrice(n: number): string {
	return n.toLocaleString("en-US", {
		minimumSignificantDigits: 3,
		maximumSignificantDigits: 3,
	});
}
