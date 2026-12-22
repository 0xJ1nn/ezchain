// SPDX-License-Identifier: AGPL-3.0-or-later
// Formatting for the performance read model. The API computes every stat from the
// ledger; this module only maps its decimal strings to labels. A stat the ledger
// cannot define arrives as the literal `insufficient_data` and is shown in words,
// never as zero. It imports nothing so it runs unchanged in the app and in Node's
// type-stripping test runner.

export const STAT_INSUFFICIENT = "insufficient_data";

/** The API's value, or the words for a stat it could not define. */
export function statText(value: string | null | undefined): string {
	if (value === null || value === undefined || value === "") return "—";
	return value === STAT_INSUFFICIENT ? "insufficient data" : value;
}

export function percentStat(value: string | null | undefined): string {
	const text = statText(value);
	return text === "insufficient data" || text === "—" ? text : `${text}%`;
}

/** Seconds as the API counts them, printed as a duration; unknown stays unknown. */
export function holdTimeStat(value: string | null | undefined): string {
	const text = statText(value);
	if (text === "insufficient data" || text === "—") return text;
	const total = Number(text);
	if (!Number.isFinite(total) || total < 0) return "insufficient data";
	const seconds = Math.round(total);
	const hours = Math.floor(seconds / 3600);
	const minutes = Math.floor((seconds % 3600) / 60);
	const rest = seconds % 60;
	if (hours > 0) return `${hours}h ${minutes}m`;
	if (minutes > 0) return `${minutes}m ${rest}s`;
	return `${rest}s`;
}

/** True when the API could not define a stat. Used to mark a card, never to fill it. */
export function isInsufficient(value: string | null | undefined): boolean {
	return value === STAT_INSUFFICIENT || value === null || value === undefined || value === "";
}
