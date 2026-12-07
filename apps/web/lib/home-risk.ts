// SPDX-License-Identifier: AGPL-3.0-or-later
// The Home Risk card's daily-loss line. A failed read is unknown, never zero: without a
// realized figure the line is an em dash with its reason, never "$0.00 used today".
import { formatUsd } from "./live-format";

export function dailyLossLabel(cap: string | null, realizedToday: string | null): string {
	if (!cap) return "The limit read is unavailable";
	if (realizedToday === null) return "Used today: — · performance read unavailable";
	const used =
		Number(realizedToday) < 0
			? formatUsd(String(Math.abs(Number(realizedToday))))
			: formatUsd("0");
	return `${used} used today`;
}
