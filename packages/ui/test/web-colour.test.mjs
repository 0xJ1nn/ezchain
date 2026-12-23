// SPDX-License-Identifier: AGPL-3.0-or-later
// The app must not carry a second palette. A colour literal in app CSS that
// equals a standalone brand token is a hard-coded copy of it: it does not follow
// the light theme and it drifts from the board. The token sheet is the only place
// a palette value is written; app styles refer to it by name.
//
// Artwork and one-off material values (for example an alpha used inside a
// gradient or a shadow) are not duplicates of a token, so they are not flagged.
// They are the board's own values, ported verbatim.
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const root = join(dirname(fileURLToPath(import.meta.url)), "../../..");
const tokensCss = readFileSync(join(root, "packages/ui/src/tokens.css"), "utf8");

const COLOUR = /#[0-9a-fA-F]{3,8}\b|(?:rgb|rgba|hsl|hsla)\([^)]*\)|(?<![\w-])(?:white|black)(?![\w-])/;

/** One spelling per colour: lower case, space syntax, no leading zero. */
function normalise(value) {
	let v = value.trim().toLowerCase();
	if (v === "white") return "#fff";
	if (v === "black") return "#000";
	v = v.replace(/,/g, " ").replace(/\s+/g, " ");
	v = v.replace(/rgba\(/, "rgb(").replace(/hsla\(/, "hsl(");
	v = v.replace(/(?<![\d.])0\.(\d+)/g, ".$1");
	return v.replace(/\s*\/\s*/g, "/");
}

/** token name -> normalised value, only where the whole value is one colour. */
function palette(css) {
	const found = new Map();
	for (const [, name, raw] of css.matchAll(/--([a-z0-9-]+):\s*([^;]+);/g)) {
		const value = raw.trim();
		if (!COLOUR.test(value)) continue;
		const only = value.match(new RegExp(`^(?:${COLOUR.source})$`));
		if (only) found.set(normalise(only[0]), name);
	}
	return found;
}

// Installed, built and recorded files, all ignored by git. A trace left by a stopped browser
// run holds copies of built CSS, which is not source and must not fail this check.
const GENERATED = new Set(["node_modules", ".next", "test-results", "playwright-report"]);

function cssFiles(dir) {
	const out = [];
	for (const name of readdirSync(dir)) {
		if (GENERATED.has(name)) continue;
		const file = join(dir, name);
		if (statSync(file).isDirectory()) out.push(...cssFiles(file));
		else if (name.endsWith(".css")) out.push(file);
	}
	return out;
}

test("app CSS has no hard-coded copy of a brand token", () => {
	const byValue = palette(tokensCss);
	assert.ok(byValue.size > 40, `only ${byValue.size} colour tokens found`);
	const found = [];
	for (const file of cssFiles(join(root, "apps/web"))) {
		const rel = file.slice(root.length + 1);
		readFileSync(file, "utf8")
			.split("\n")
			.forEach((line, index) => {
				for (const match of line.matchAll(new RegExp(COLOUR.source, "g"))) {
					const token = byValue.get(normalise(match[0]));
					if (token) found.push(`${rel}:${index + 1}: ${match[0]} is --${token}`);
				}
			});
	}
	assert.deepEqual(found, [], `use the token instead of its literal:\n${found.join("\n")}`);
});

test("app CSS sets no theme of its own: light and dark come from the token sheet", () => {
	const found = [];
	for (const file of cssFiles(join(root, "apps/web"))) {
		const rel = file.slice(root.length + 1);
		readFileSync(file, "utf8")
			.split("\n")
			.forEach((line, index) => {
				if (/\[data-theme=/.test(line)) found.push(`${rel}:${index + 1}`);
			});
	}
	assert.deepEqual(found, [], `theme overrides belong in the token sheet: ${found.join(", ")}`);
});
