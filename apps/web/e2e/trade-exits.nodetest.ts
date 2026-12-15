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

import { buildTradeExitsArms, nextArmedBaseline, percentToFraction } from "../lib/trade-exits.ts";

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
	const foreign = { id: "arm-foreign", params: { levels: [{ price_usd: "0.00005", fraction: "1" }] } };
	const stale = { id: "arm-stale", params: { price_usd: "0.00001" } };
	const next = nextArmedBaseline(
		{
			arms: [
				{ id: "arm-stop", status: "armed", params: { price_usd: "0.00002" } },
				{ id: "arm-old-stop", status: "cancelled", params: { price_usd: "0.00003" } },
			],
			untouched_arm_ids: ["arm-foreign"],
		},
		[foreign, stale],
	);
	assert.deepEqual(next, [{ id: "arm-stop", params: { price_usd: "0.00002" } }, foreign]);
});
