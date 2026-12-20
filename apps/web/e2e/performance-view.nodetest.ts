// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Node-native unit tests for the performance formatter.
 *
 * Run with `node --test --experimental-strip-types e2e/performance-view.nodetest.ts`.
 * This file lives under `e2e` (excluded from the app's tsconfig) but is not a
 * Playwright spec: it opens no browser, contacts no API and holds no key. The
 * `.nodetest.ts` name keeps it out of Playwright's `*.spec.ts` match.
 */

import test from "node:test";
import assert from "node:assert/strict";

const view = await import("../lib/performance-view.ts");

test("an undefined stat is the API's words, never a zero", () => {
	assert.equal(view.statText("insufficient_data"), "insufficient data");
	assert.equal(view.statText("1.62"), "1.62");
	assert.equal(view.statText(null), "—");
	assert.equal(view.statText(undefined), "—");
	assert.equal(view.statText(""), "—");
	assert.equal(view.percentStat("insufficient_data"), "insufficient data");
	assert.equal(view.percentStat("44.4"), "44.4%");
	assert.equal(view.percentStat(null), "—");
});

test("a hold time is a duration and an unknown one stays unknown", () => {
	assert.equal(view.holdTimeStat("1872"), "31m 12s");
	assert.equal(view.holdTimeStat("1120"), "18m 40s");
	assert.equal(view.holdTimeStat("3725"), "1h 2m");
	assert.equal(view.holdTimeStat("42"), "42s");
	assert.equal(view.holdTimeStat("insufficient_data"), "insufficient data");
	assert.equal(view.holdTimeStat(null), "—");
	assert.equal(view.holdTimeStat("-5"), "insufficient data");
	assert.equal(view.holdTimeStat("not-a-number"), "insufficient data");
});

test("insufficiency is recognized for every shape the API can send", () => {
	assert.equal(view.isInsufficient("insufficient_data"), true);
	assert.equal(view.isInsufficient(null), true);
	assert.equal(view.isInsufficient(undefined), true);
	assert.equal(view.isInsufficient(""), true);
	assert.equal(view.isInsufficient("0"), false);
	assert.equal(view.isInsufficient("-7.2"), false);
});
