// SPDX-License-Identifier: AGPL-3.0-or-later
import { changeText, parseDecimal } from "@/lib/live-format";

/** The board's compact number rule (app.html cmp): T/B/M at two decimals, K at one. */
function compactNumber(value: number): string {
	const abs = Math.abs(value);
	if (abs >= 1e12) return `${(value / 1e12).toFixed(2)}T`;
	if (abs >= 1e9) return `${(value / 1e9).toFixed(2)}B`;
	if (abs >= 1e6) return `${(value / 1e6).toFixed(2)}M`;
	if (abs >= 1e3) return `${(value / 1e3).toFixed(1)}K`;
	return value.toFixed(0);
}

export function compactUsd(value: string | number | null | undefined): string {
	const n = typeof value === "number" ? value : parseDecimal(value);
	return n === null ? "—" : `$${compactNumber(n)}`;
}

/** The board's UNK: an em dash that carries its reason, never a zero. */
export function unknown(why: string) {
	return (
		<span className="unk" title={why}>
			—
		</span>
	);
}

/** The board's P(): a signed one-decimal change in green or red, or an em dash. */
export function ChangeCell({ value }: { value: string | null }) {
	const n = parseDecimal(value);
	if (n === null) return unknown("Not enough trades in this window");
	return <span className={n >= 0 ? "up" : "down"}>{changeText(value)}</span>;
}
