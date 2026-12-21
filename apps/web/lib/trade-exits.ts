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
	kind: string;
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
		arms: { id: string; kind: string; status: string; params: Record<string, unknown> }[];
		untouched_arm_ids: string[];
	},
	previous: ArmedBaseline[],
): ArmedBaseline[] {
	const leftAlone = new Set(saved.untouched_arm_ids);
	return [
		...saved.arms
			.filter((arm) => arm.status === "armed")
			.map((arm) => ({ id: arm.id, kind: arm.kind, params: arm.params })),
		...previous.filter((arm) => leftAlone.has(arm.id)),
	];
}

/**
 * Fraction text back to percent text, by moving the decimal point exactly:
 * "0.4" is "40", "0.333" is "33.3". No float ever touches the value, so a
 * ladder read back from the server adds up to the 100 percent a save requires.
 */
export function fractionToPercent(fraction: string): string {
	const text = fraction.trim();
	if (!/^\d+(\.\d+)?$/.test(text)) {
		throw new Error(`fraction must be a decimal number, got ${JSON.stringify(fraction)}`);
	}
	const [whole, frac = ""] = text.split(".");
	const digits = `${whole}${frac}`;
	const point = whole.length + 2;
	let intPart: string;
	let fracPart: string;
	if (point >= digits.length) {
		intPart = digits.padEnd(point, "0");
		fracPart = "";
	} else {
		intPart = digits.slice(0, point);
		fracPart = digits.slice(point);
	}
	intPart = intPart.replace(/^0+(?=\d)/, "");
	fracPart = fracPart.replace(/0+$/, "");
	return fracPart === "" ? intPart : `${intPart}.${fracPart}`;
}

function numeric(value: unknown): number | null {
	const text =
		typeof value === "string" && value.trim() !== ""
			? value.trim()
			: typeof value === "number" && Number.isFinite(value)
				? String(value)
				: null;
	if (text === null) return null;
	const number = Number(text);
	return Number.isFinite(number) && number > 0 ? number : null;
}

function stepText(value: unknown): string | null {
	if (typeof value === "string" && value.trim() !== "") return value.trim();
	if (typeof value === "number" && Number.isFinite(value) && value > 0) return String(value);
	return null;
}

export interface ArmedExitSeeds {
	stop: number | null;
	targets: number[];
	sizes: string[];
	trailing: { distance: string; start: number | null } | null;
}

/**
 * The panel's fields, seeded from the exits the server says are armed (#877).
 *
 * A reload must not show the profile's older stop while the engine holds a
 * raised one: the person would arm the lower price without ever seeing the
 * armed exit. The fields the panel already has carry the armed numbers, so a
 * save can only move a stop the person has actually seen.
 */
export function armedExitSeeds(armed: ArmedBaseline[]): ArmedExitSeeds {
	const seeds: ArmedExitSeeds = { stop: null, targets: [], sizes: [], trailing: null };
	for (const arm of armed) {
		const params = arm.params ?? {};
		if (arm.kind === "stop_loss") {
			const price = numeric(params.price_usd);
			if (price !== null) seeds.stop = price;
		} else if (arm.kind === "take_profit") {
			const levels = Array.isArray(params.levels) ? params.levels : [];
			const ladder = levels.flatMap((level) => {
				if (level === null || typeof level !== "object") return [];
				const record = level as Record<string, unknown>;
				const price = numeric(record.price_usd);
				const fraction = stepText(record.fraction);
				if (price === null || fraction === null) return [];
				try {
					return [{ price, size: fractionToPercent(fraction) }];
				} catch {
					return [];
				}
			});
			if (ladder.length > 0) {
				seeds.targets = ladder.map((rung) => rung.price);
				seeds.sizes = ladder.map((rung) => rung.size);
			}
		} else if (arm.kind === "trailing_stop") {
			const distance = stepText(params.trailing_pct);
			if (distance !== null) {
				seeds.trailing = { distance, start: numeric(params.activation_price_usd) };
			}
		}
	}
	return seeds;
}
