// SPDX-License-Identifier: AGPL-3.0-or-later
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

test("the browser gate is compiled with the boundary and labels its mode", async ({ page }) => {
	await page.goto("/");
	await expect(page.locator("html")).toHaveAttribute("data-fixture-boundary", "compiled");
	await expect(page.locator("html")).toHaveAttribute("data-mode", "fixture");
});
