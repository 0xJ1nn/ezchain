// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const css = readFileSync(join(here, "../src/orb.css"), "utf8");
const tsx = readFileSync(join(here, "../src/orb.tsx"), "utf8");

const BOARD_STATES = [
	"idle",
	"listening",
	"speaking",
	"thinking",
	"working",
	"approval",
	"done",
	"stopped",
	"killed",
	"error",
	"budget",
	"unavailable",
];

test("no invented literal colour: literals are the board's own values only", () => {
	// The board's approval/budget frames carry literal hexes (orb.css in
	// design/brand); every other colour is a token or a mix of tokens, and the
	// only rgb() literals are the board's white highlights.
	const boardHexes = new Set(["#ffd27a", "#ff9f6b", "#7a5a12"]);
	for (const hex of css.match(/#[0-9a-f]{3,8}\b/gi) ?? []) {
		assert.ok(boardHexes.has(hex.toLowerCase()), `invented hex literal ${hex}`);
	}
	for (const rgb of css.match(/rgb\([^)]+\)/gi) ?? []) {
		assert.match(rgb, /^rgb\(255 255 255 \/ [\d.]+\)$/i, `invented rgb literal ${rgb}`);
	}
});

test("every board state keeps its drawn frame", () => {
	// idle is the base frame; the other eleven are state rules.
	for (const state of BOARD_STATES.filter((state) => state !== "idle")) {
		assert.ok(css.includes(`data-state="${state}"`), `${state} has a frame`);
	}
	assert.ok(css.includes(".orb .core"), "idle is the base frame");
});

test("the panel's two extra states reuse a drawn frame instead of inventing one", () => {
	assert.match(tsx, /streaming: "speaking"/);
	assert.match(tsx, /blocked: "killed"/);
	// No thirteenth frame is written for them.
	assert.doesNotMatch(css, /data-state="streaming"/);
	assert.doesNotMatch(css, /data-state="blocked"/);
	// Every panel state resolves through the one mapping.
	for (const state of [
		"idle",
		"streaming",
		"approval",
		"error",
		"budget",
		"unavailable",
		"blocked",
	]) {
		assert.match(tsx, new RegExp(`${state}:`), `${state} is mapped`);
	}
});

test("reduced motion stops the loops but keeps the state styles", () => {
	assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);
	assert.match(css, /animation: none !important/);
	// The state rules live outside the media query, so colour and shape survive it.
	const media = css.indexOf("@media (prefers-reduced-motion: reduce)");
	assert.ok(media > css.indexOf('[data-state="killed"]'));
});

test("the small-size behaviour is kept", () => {
	assert.match(css, /\.orb\.sm \.ticks/);
	assert.match(css, /\.orb\.sm \.a1/);
});
