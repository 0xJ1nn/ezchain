// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// Settings -> Display lists every section's shown fields and resets them. The values are
// the same browser-local keys each section's Customize writes, so this spec seeds them
// directly and reads them back after a reset.

test("Display lists each section's shown fields and resets one section", async ({ page }) => {
	await page.goto("/settings");
	await page.evaluate(() => {
		localStorage.setItem("ez-fields:watchlist", JSON.stringify(["price", "mc"]));
		localStorage.setItem("ez-sort:watchlist", JSON.stringify({ key: "liq", direction: "asc" }));
		localStorage.setItem("ez-filters:watchlist", JSON.stringify([{ field: "liq", op: "gte", value: "25000" }]));
	});
	await page.goto("/settings/display");

	const watchlist = page.getByTestId("display-watchlist");
	await expect(watchlist).toContainText("Watchlist");
	await expect(watchlist).toContainText("Price, Market cap");
	await expect(watchlist.getByRole("link", { name: "Customize" })).toHaveAttribute(
		"href",
		"/watchlist",
	);

	await watchlist.getByRole("button", { name: "Reset" }).click();
	await expect(watchlist).toContainText("Price, 1h, 24h, Liquidity, BSR 24h, Checks");
	expect(await page.evaluate(() => localStorage.getItem("ez-fields:watchlist"))).toBeNull();
	expect(await page.evaluate(() => localStorage.getItem("ez-sort:watchlist"))).toBeNull();
	expect(await page.evaluate(() => localStorage.getItem("ez-filters:watchlist"))).toBeNull();
});

test("Reset all clears every section's choice", async ({ page }) => {
	await page.goto("/settings");
	await page.evaluate(() => {
		localStorage.setItem("ez-fields:watchlist", JSON.stringify(["price"]));
		localStorage.setItem("ez-fields:holdings", JSON.stringify(["val"]));
	});
	await page.goto("/settings/display");
	await page.getByRole("button", { name: "Reset all" }).click();
	expect(await page.evaluate(() => localStorage.getItem("ez-fields:watchlist"))).toBeNull();
	expect(await page.evaluate(() => localStorage.getItem("ez-fields:holdings"))).toBeNull();
	await expect(page.getByTestId("display-holdings")).toContainText(
		"Value, P&L $ and %, Share of book, Liquidity, Exits",
	);
});
