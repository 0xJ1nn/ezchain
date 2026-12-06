// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import test from "node:test";

const root = join(dirname(fileURLToPath(import.meta.url)), "../../..");
const json = JSON.parse(readFileSync(join(root, "design/tokens.json"), "utf8"));
const css = readFileSync(join(root, "packages/ui/src/tokens.css"), "utf8");

test("the generated stylesheet is current", () => {
	execFileSync(process.execPath, [join(root, "tools/build-tokens.mjs"), "--check"], {
		cwd: root,
		stdio: "pipe",
	});
});

test("the board palette is the only token source", () => {
	assert.deepEqual(Object.keys(json).sort(), ["$schema", "brand", "name", "note"]);
	assert.equal(json.brand.base["bg-0"], "#05060b");
	assert.equal(json.brand.light["bg-0"], "#eef1f8");
	assert.ok(css.includes("--bg-0: #05060b;"));
	assert.ok(css.includes("--green: #2ee6a0;"));
	// Legacy names may survive only as aliases of the brand values, never as a
	// second palette with its own colour literals.
	assert.ok(css.includes("--color-text-inverse: var(--bg-0);"));
	assert.ok(css.includes("--elevation-2: var(--layer-2);"));
	assert.ok(!css.includes("#f2f2ef"));
	assert.ok(!css.includes("Inter"));
});

test("reduced motion is part of the generated stylesheet", () => {
	assert.match(css, /@media \(prefers-reduced-motion: reduce\)/);
	assert.match(css, /--t-4: 0ms/);
});

test("the AA gate passes the shipped brand tokens", () => {
	execFileSync(process.execPath, [join(root, "tools/check-contrast.mjs")], {
		cwd: root,
		stdio: "pipe",
	});
});

test("the AA gate rejects a token that falls below the minimum", () => {
	const broken = css.replace(
		"--text-2: rgb(236 239 255 / .80);",
		"--text-2: rgb(226 230 255 / .20);",
	);
	assert.notEqual(broken, css);
	assert.throws(() =>
		execFileSync(
			process.execPath,
			[join(root, "tools/check-contrast.mjs"), "--css", "/dev/stdin"],
			{ cwd: root, input: broken, stdio: ["pipe", "pipe", "pipe"] },
		),
	);
});
