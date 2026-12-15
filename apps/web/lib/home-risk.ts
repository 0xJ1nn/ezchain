// SPDX-License-Identifier: AGPL-3.0-or-later
// The Home Risk card's daily-loss line. A failed read is unknown, never zero: without a
// realized figure the line is an em dash with its reason, never "$0.00 used today".
import { formatUsd } from "./live-format";

/**
 * The realized figure for the server's current UTC day.
 *
 * The performance read groups realized PnL by the day of each order group's first ledger
 * stamp, which is exactly the window `paper.daily_realized_pnl` applies to the daily-loss
 * check (both use UTC midnight). A successful read with no row for today means no group
 * booked today, so the figure is a known zero; only a failed read is unknown.
 */
export function realizedToday(
	asOf: string,
	daily: { date: string; realized_usd: string }[],
): string {
	const day = asOf.slice(0, 10);
	return daily.find((row) => row.date === day)?.realized_usd ?? "0";
}

export function dailyLossLabel(cap: string | null, realizedToday: string | null): string {
	if (!cap) return "The limit read is unavailable";
	if (realizedToday === null) return "Used today: — · performance read unavailable";
	const used =
		Number(realizedToday) < 0
			? formatUsd(String(Math.abs(Number(realizedToday))))
			: formatUsd("0");
	return `${used} used today`;
}
