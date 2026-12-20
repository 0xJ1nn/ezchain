// SPDX-License-Identifier: AGPL-3.0-or-later
/** Node-native unit tests for the shared display formatters.

 * Run with `node --test --experimental-strip-types e2e/format.nodetest.ts`.
 * This file lives under `e2e` (excluded from the app's tsconfig) but is not a
 * Playwright spec: it opens no browser.
 */

import test from "node:test";
import assert from "node:assert/strict";

import { compactAmount, pct, significantPrice } from "../lib/format.ts";

test("compactAmount keeps a token size compact without losing small values", () => {
	assert.equal(compactAmount(2_400_000), "2.4M");
	assert.equal(compactAmount(3_182_686.19), "3.2M");
	assert.equal(compactAmount(18_500), "18.5K");
	assert.equal(compactAmount(999), "999");
	assert.equal(compactAmount(0.000419), "0.000419");
});

// The board's performance tiles print one signed decimal ("+24.8%", "−7.2%");
// a value under 0.1% rounds through this same shared formatter, never raw.
test("pct prints the board's one-decimal signed percent", () => {
	assert.equal(pct(24.8), "+24.8%");
	assert.equal(pct(-7.2), "−7.2%");
	assert.equal(pct(-0.0291), "−0.0%");
	assert.equal(pct(0), "+0.0%");
});

test("significantPrice keeps three significant digits and no currency sign", () => {
	assert.equal(significantPrice(0.0000296), "0.0000296");
	assert.equal(significantPrice(0.00003142), "0.0000314");
	assert.equal(significantPrice(123.456), "123");
	assert.equal(significantPrice(12345), "12,300");
});
