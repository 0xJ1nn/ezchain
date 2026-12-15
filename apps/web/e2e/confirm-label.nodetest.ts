// SPDX-License-Identifier: AGPL-3.0-or-later
/** Node-native unit tests for the confirm label mapping and the device store's reads.
 *
 * Run with `node --test --experimental-strip-types e2e/confirm-label.nodetest.ts`.
 * The `.nodetest.ts` name keeps it out of Playwright's spec match, and the module it
 * imports has no React or CSS so it loads in plain node.
 */

import test from "node:test";
import assert from "node:assert/strict";

const confirm = await import("../lib/confirm-mode.ts");

test("confirmText follows the board: hold, double tap, armed, slide, single tap", () => {
	const label = "Hold to buy BONK";
	assert.equal(confirm.confirmText(label, "hold"), label);
	assert.equal(confirm.confirmText(label, "double"), "Double-tap to buy BONK");
	assert.equal(confirm.confirmText(label, "double", true), "Tap again to buy BONK");
	assert.equal(confirm.confirmText(label, "slide"), "Slide to buy BONK");
	assert.equal(confirm.confirmText(label, "tap"), "Buy BONK");
	assert.equal(confirm.confirmText("Hold to sell BONK", "tap"), "Sell BONK");
});

test("a label not written as Hold to is left alone", () => {
	assert.equal(confirm.confirmText("Confirm paper order", "tap"), "Confirm paper order");
	assert.equal(confirm.confirmText("Confirm paper order", "slide"), "Confirm paper order");
	assert.equal(confirm.confirmText("", "tap"), "");
});

test("the board approval key arms as Tap again, and keeps its label otherwise", () => {
	assert.equal(confirm.confirmText("Approve buy", "double"), "Approve buy");
	assert.equal(confirm.confirmText("Approve buy", "hold"), "Approve buy");
	assert.equal(confirm.confirmText("Approve buy", "double", true), "Tap again to approve buy");
	assert.equal(confirm.confirmText("Approve", "double", true), "Tap again to approve");
	assert.equal(confirm.confirmText("Approve sell", "double", true), "Tap again to approve sell");
});

test("unknown modes read as hold and new writes stay canonical", () => {
	assert.equal(confirm.normalizeConfirmMode(null), "hold");
	assert.equal(confirm.normalizeConfirmMode(""), "hold");
	assert.equal(confirm.normalizeConfirmMode("HOLD"), "hold");
	assert.equal(confirm.normalizeConfirmMode("legacy"), "hold");
	for (const mode of confirm.CONFIRM_MODES) {
		assert.equal(confirm.normalizeConfirmMode(mode), mode);
	}
});

test("hold time is one of the board's three options", () => {
	assert.equal(confirm.normalizeHoldMs(null), 650);
	assert.equal(confirm.normalizeHoldMs("nope"), 650);
	assert.equal(confirm.normalizeHoldMs("0"), 650);
	assert.equal(confirm.normalizeHoldMs("400"), 400);
	assert.equal(confirm.normalizeHoldMs(900), 900);
});
