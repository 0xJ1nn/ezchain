// SPDX-License-Identifier: AGPL-3.0-or-later
// The Trade exits payload, built as one pure function of the panel's state.
//
// saveExits sends this exact shape to the server's arm-set endpoint. The
// contract with the server is pinned from both sides: the golden payload in
// e2e/fixtures/trade-exits-save.json is asserted here (trade-exits.nodetest.ts)
// and fed to the server's validate_arm in the API tests, so the page and the
// server cannot drift apart again (#870).

import type { ProtectionArmInput } from "./protection-api";

export type TradeExitArm = Pick<ProtectionArmInput, "kind" | "params">;

export interface TradeExitsValues {
	stop: number;
	targets: number[];
	sizes: string[];
	trailDistance: string;
	trailStart: number;
}

/** Trim a UI number to the decimal string the server stores. */
export function decNumber(value: number): string {
	if (!Number.isFinite(value)) return "0";
	const text = value.toFixed(8).replace(/0+$/, "").replace(/\.$/, "");
	return text === "" || text === "-0" ? "0" : text;
}

/**
 * Percent text to an exact 0..1 fraction string, by moving the decimal point
 * in the text itself. No floating point ever touches the value: "40" is
 * exactly "0.4", "33.333" is exactly "0.33333".
 */
export function percentToFraction(pct: string): string {
	const text = pct.trim();
	if (!/^\d+(\.\d+)?$/.test(text)) {
		throw new Error(`size percent must be a decimal number, got ${JSON.stringify(pct)}`);
	}
	const [whole, frac = ""] = text.split(".");
	const digits = `${whole}${frac}`;
	const point = whole.length - 2;
	let intPart: string;
	let fracPart: string;
	if (point >= digits.length) {
		intPart = digits.padEnd(point, "0");
		fracPart = "";
	} else if (point > 0) {
		intPart = digits.slice(0, point);
		fracPart = digits.slice(point);
	} else {
		intPart = "0";
		fracPart = "0".repeat(-point) + digits;
	}
	intPart = intPart.replace(/^0+(?=\d)/, "");
	fracPart = fracPart.replace(/0+$/, "");
	return fracPart === "" ? intPart : `${intPart}.${fracPart}`;
}

/**
 * The arms one Trade exits save stores: the stop, one laddered take-profit
 * (fractions made from the size text), and the trailing stop with its
 * activation price when a trailing distance is set.
 */
export function buildTradeExitsArms(values: TradeExitsValues): TradeExitArm[] {
	const arms: TradeExitArm[] = [
		{ kind: "stop_loss", params: { price_usd: decNumber(values.stop) } },
	];
	if (values.targets.length > 0) {
		arms.push({
			kind: "take_profit",
			params: {
				levels: values.targets.map((target, index) => ({
					price_usd: decNumber(target),
					fraction: percentToFraction(values.sizes[index] ?? "0"),
				})),
			},
		});
	}
	if (values.trailDistance.trim() !== "") {
		arms.push({
			kind: "trailing_stop",
			params: {
				trailing_pct: values.trailDistance.trim(),
				activation_price_usd: decNumber(values.trailStart),
			},
		});
	}
	return arms;
}

export interface ArmedBaseline {
	id: string;
	params: Record<string, unknown>;
}

/**
 * The armed set a save must recognise next time (#877 review).
 *
 * The rows this save armed are read back from the server. Exits the save left
 * untouched were armed before it and still are, so they stay in the baseline;
 * dropping them would make the panel refuse its own next save and tell the
 * person to reopen for a change nobody made.
 */
export function nextArmedBaseline(
	saved: {
		arms: { id: string; status: string; params: Record<string, unknown> }[];
		untouched_arm_ids: string[];
	},
	previous: ArmedBaseline[],
): ArmedBaseline[] {
	const leftAlone = new Set(saved.untouched_arm_ids);
	return [
		...saved.arms
			.filter((arm) => arm.status === "armed")
			.map((arm) => ({ id: arm.id, params: arm.params })),
		...previous.filter((arm) => leftAlone.has(arm.id)),
	];
}
