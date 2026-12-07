// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

test("fixture mode marks rendered numbers with fixture origin", async ({ page }) => {
	await page.goto("/");
	await expect(page.locator("html")).toHaveAttribute("data-mode", "fixture");
	await expect(page.locator("body")).toHaveAttribute("data-fixture-origin", "fixture");

	// Numeric displays in fixture mode must carry an explicit fixture origin.
	const numeric = page.locator(".num, .mono, [data-num]");
	const count = await numeric.count();
	expect(count).toBeGreaterThan(0);
	for (let i = 0; i < count; i++) {
		const el = numeric.nth(i);
		const text = (await el.textContent())?.trim() ?? "";
		if (!/[$€£¥]?\d|\d%/.test(text)) continue;
		await expect(el).toHaveAttribute("data-fixture-origin", "fixture");
		// Every fixture number carries its mode, not just the page banner.
		await expect(el).toHaveAttribute("data-mode", "fixture");
	}
});
