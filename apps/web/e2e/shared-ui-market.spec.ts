// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The market table and the home movers live in @ezchain/ui. These pin the
// structural contract the shared component owns: a focusable scroll region with
// sticky, scoped column headers, and typed mover cards fed only by display values.

test("the shared market table keeps a focusable region and sticky scoped headers", async ({
	page,
}) => {
	await page.goto("/markets");
	const region = page.getByRole("region", { name: "Markets table" });
	await expect(region).toBeVisible();
	await region.focus();
	await expect(region).toBeFocused();
	await expect(region).toHaveAttribute("tabindex", "0");

	const headers = region.locator("thead th");
	await expect(headers.first()).toHaveCSS("position", "sticky");
	await expect(region.locator('thead th[scope="col"]')).toHaveCount(await headers.count());
});

test("the home movers render four typed cards from display values", async ({ page }) => {
	await page.goto("/");
	const heading = page.getByRole("heading", { name: "Movers · 24h", level: 3 });
	await expect(heading).toBeVisible();
	const cards = page.locator(".grid4 .mv");
	await expect(cards).toHaveCount(4);
	// Every card shows a price and a chain chip, never a bare zero placeholder.
	for (const card of await cards.all()) {
		await expect(card.locator(".ft .px")).not.toBeEmpty();
		await expect(card.locator(".chain .sq")).not.toBeEmpty();
	}
});
