// SPDX-License-Identifier: AGPL-3.0-or-later
/** Node-native unit tests for the Trade exits payload builder (#870).

 * Run with `node --test --experimental-strip-types e2e/trade-exits.nodetest.ts`.
 * The golden payload in fixtures/trade-exits-save.json is the same file the
 * API tests feed to the server's validate_arm, so builder and server cannot
 * drift apart.
 */

import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import {
	armedExitSeeds,
	buildTradeExitsArms,
	fractionToPercent,
	nextArmedBaseline,
	percentToFraction,
} from "../lib/trade-exits.ts";

const fixture = JSON.parse(
	readFileSync(new URL("./fixtures/trade-exits-save.json", import.meta.url), "utf8"),
) as { arms: unknown };

test("buildTradeExitsArms builds the golden payload the server validates", () => {
	const arms = buildTradeExitsArms({
		stop: 90,
		targets: [110, 120, 130],
		sizes: ["40", "35", "25"],
		trailDistance: "1.5",
		trailStart: 106,
	});
	assert.deepEqual(arms, fixture.arms);
});

test("without a trailing distance no trailing arm is built", () => {
	const arms = buildTradeExitsArms({
		stop: 90,
		targets: [],
		sizes: [],
		trailDistance: "",
		trailStart: 106,
	});
	assert.deepEqual(arms, [{ kind: "stop_loss", params: { price_usd: "90" } }]);
});

test("percentToFraction moves the decimal point in the text, exactly", () => {
	assert.equal(percentToFraction("40"), "0.4");
	assert.equal(percentToFraction("35"), "0.35");
	assert.equal(percentToFraction("100"), "1");
	assert.equal(percentToFraction("12.5"), "0.125");
	assert.equal(percentToFraction("0.5"), "0.005");
	assert.equal(percentToFraction("33.333"), "0.33333");
	assert.equal(percentToFraction("2.50"), "0.025");
	assert.equal(percentToFraction("0"), "0");
	assert.throws(() => percentToFraction("abc"), /decimal number/);
	assert.throws(() => percentToFraction(""), /decimal number/);
});

test("nextArmedBaseline keeps the exits a save left untouched", () => {
	const foreign = {
		id: "arm-foreign",
		kind: "take_profit",
		params: { levels: [{ price_usd: "0.00005", fraction: "1" }] },
	};
	const stale = { id: "arm-stale", kind: "stop_loss", params: { price_usd: "0.00001" } };
	const next = nextArmedBaseline(
		{
			arms: [
				{ id: "arm-stop", kind: "stop_loss", status: "armed", params: { price_usd: "0.00002" } },
				{ id: "arm-old-stop", kind: "stop_loss", status: "cancelled", params: { price_usd: "0.00003" } },
			],
			untouched_arm_ids: ["arm-foreign"],
		},
		[foreign, stale],
	);
	assert.deepEqual(next, [
		{ id: "arm-stop", kind: "stop_loss", params: { price_usd: "0.00002" } },
		foreign,
	]);
});

test("fractionToPercent moves the decimal point in the text, exactly", () => {
	assert.equal(fractionToPercent("0.4"), "40");
	assert.equal(fractionToPercent("0.35"), "35");
	assert.equal(fractionToPercent("0.333"), "33.3");
	assert.equal(fractionToPercent("1"), "100");
	assert.equal(percentToFraction(fractionToPercent("0.125")), "0.125");
	assert.throws(() => fractionToPercent("0,4"));
});

test("armedExitSeeds seeds the panel from the exits the server holds", () => {
	const seeds = armedExitSeeds([
		{ id: "stop", kind: "stop_loss", params: { price_usd: "100" } },
		{
			id: "tp",
			kind: "take_profit",
			params: {
				levels: [
					{ price_usd: "110", fraction: "0.4" },
					{ price_usd: "120", fraction: "0.35" },
					{ price_usd: "130", fraction: "0.25" },
				],
			},
		},
		{
			id: "trail",
			kind: "trailing_stop",
			params: { trailing_pct: "1.5", activation_price_usd: "108" },
		},
	]);
	assert.equal(seeds.stop, 100);
	assert.deepEqual(seeds.targets, [110, 120, 130]);
	assert.deepEqual(seeds.sizes, ["40", "35", "25"]);
	assert.deepEqual(seeds.trailing, { distance: "1.5", start: 108 });
});

test("armedExitSeeds leaves a panel with no armed exits on its profile defaults", () => {
	assert.deepEqual(armedExitSeeds([]), {
		stop: null,
		targets: [],
		sizes: [],
		trailing: null,
	});
});
