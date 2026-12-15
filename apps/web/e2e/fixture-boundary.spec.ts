// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "./test";
import { resolveWebMode } from "../lib/api";

// Fixture data is a demo surface, not a data source. It may be selected only in a build
// compiled with the fixture boundary (EZCHAIN_WEB_FIXTURES=1 at build time); a live build
// has no runtime switch that can turn it on.
test("fixture mode is a build-time boundary, not a runtime switch", () => {
	expect(resolveWebMode(undefined, false)).toBe("live");
	expect(resolveWebMode("", false)).toBe("live");
	expect(resolveWebMode("live", false)).toBe("live");
	expect(() => resolveWebMode("fixture", false)).toThrow(/no fixture boundary/);
	expect(resolveWebMode("fixture", true)).toBe("fixture");
	expect(() => resolveWebMode("nope", true)).toThrow(/must be "fixture" or "live"/);
});

// The boundary has exactly one reader of the switch. A module that reads
// EZCHAIN_WEB_MODE itself can still select fixtures when a live build is started with
// EZCHAIN_WEB_MODE=fixture, which is the one thing the boundary must make impossible.
test("no shipped module selects a data mode without the fixture boundary", () => {
	const root = join(__dirname, "..");
	const offenders: string[] = [];
	const walk = (dir: string) => {
		for (const entry of readdirSync(dir, { withFileTypes: true })) {
			const path = join(dir, entry.name);
			if (entry.isDirectory()) {
				walk(path);
			} else if (/\.(ts|tsx)$/.test(entry.name) && readFileSync(path, "utf8").includes("process.env.EZCHAIN_WEB_MODE")) {
				offenders.push(path.slice(root.length + 1));
			}
		}
	};
	for (const dir of ["app", "components", "lib"]) walk(join(root, dir));
	expect(offenders).toEqual(["lib/api.ts"]);
});

test("the browser gate is compiled with the boundary and labels its mode", async ({ page }) => {
	await page.goto("/");
	await expect(page.locator("html")).toHaveAttribute("data-fixture-boundary", "compiled");
	await expect(page.locator("html")).toHaveAttribute("data-mode", "fixture");
});
