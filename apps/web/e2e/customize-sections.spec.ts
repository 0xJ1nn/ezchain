// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// Customize exists on every named section and its choice is per section (issues #353,
// #350, #361, #511). These cases pin the position tiles and the shared Holdings control;
// the Trade strip and the Watchlist have their own specs.

test("the tiles section hides a market cell and remembers it", async ({ page }) => {
	await page.goto("/portfolio");
	const tiles = page.locator('[data-view="tile"]');
	await expect(tiles.locator("article.tile")).toHaveCount(4);

	await page.getByRole("button", { name: "Customize" }).click();
	const menu = page.getByRole("menu", { name: "Position tiles fields" });
	await expect(menu).toBeVisible();
	await menu.getByLabel("Holders").uncheck();
	await expect(
		tiles.locator("article.tile").first().locator(".mcell").filter({ hasText: "Holders" }),
	).toHaveCount(0);

	// Stored under the section's own key; a reload reads it back.
	expect(
		JSON.parse(await page.evaluate(() => localStorage.getItem("ez-fields:tiles") ?? "[]")),
	).not.toContain("hold");
	await page.reload();
	await expect(
		page.locator('[data-view="tile"]').first().locator(".mcell").filter({ hasText: "Holders" }),
	).toHaveCount(0);

	await page.getByRole("button", { name: "Customize" }).click();
	await page.getByRole("menu", { name: "Position tiles fields" }).getByRole("button", { name: "Reset" }).click();
	await expect(
		page.locator('[data-view="tile"]').first().locator(".mcell").filter({ hasText: "Holders" }).first(),
	).toBeVisible();

	// A known tile value carries its metric's source and age as the cell's title
	// (main's TileMarketCell), not a line under it and not the word "metadata".
	const liquidityCell = page
		.locator('[data-view="tile"]')
		.locator("article.tile")
		.first()
		.locator(".mcell")
		.filter({ hasText: "Liquidity" });
	await expect(liquidityCell).toHaveAttribute("title", /ago/);
	await expect(liquidityCell).not.toHaveAttribute("title", /metadata/);
	// The Liquidity cell also carries its change with the arrow ("▲ 1.1%"), from
	// market.liquidity_change_pct through the one shared helper.
	await expect(liquidityCell.getByText(/[▲▼] \d+\.\d%/)).toBeVisible();
});

test("every named section has its board Customize control", async ({ page }) => {
	// The board's six data sections, the route that renders each, and the number of
	// fields its popover offers (design/brand/app.html FIELDS).
	const sections: [string, string, number][] = [
		["/", "Holdings fields", 10],
		["/portfolio", "Position tiles fields", 4],
		["/markets?tab=launches", "Launches fields", 10],
		["/markets?tab=trending", "Trending fields", 10],
		[
			"/trade?chain=solana&token=DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
			"Trade metadata strip fields",
			4,
		],
	];
	for (const [route, menuName, fieldCount] of sections) {
		await page.goto(route);
		const customize = page.getByRole("button", { name: /Customize/ }).first();
		await expect(customize, route).toBeVisible();
		await customize.click();
		const menu = page.getByRole("menu", { name: menuName });
		await expect(menu, route).toBeVisible();
		await expect(menu.getByRole("checkbox"), route).toHaveCount(fieldCount);
		await page.keyboard.press("Escape");
	}

	// The watchlist's Customize needs at least one starred row to have a table.
	await page.goto("/markets");
	await page.evaluate(() =>
		localStorage.setItem(
			"ezchain.watchlist.v1",
			JSON.stringify([
				{
					chain: "solana",
					base_token: "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
					symbol: "BONK",
					name: "Bonk",
					added_at: "2026-01-01T00:00:00.000Z",
				},
			]),
		),
	);
	await page.goto("/watchlist");
	await page.getByRole("button", { name: /Customize/ }).first().click();
	const watch = page.getByRole("menu", { name: "Watchlist fields" });
	await expect(watch).toBeVisible();
	await expect(watch.getByRole("checkbox")).toHaveCount(18);
});

test("a section choice is listed in Display and reset from there", async ({ page }) => {
	await page.goto("/");

	// The board's Holdings rows: a visible Exits header, the chain mark image beside
	// the chain name, and the board's "Add exits" button where a position has no arms.
	const holdingsTable = page.getByRole("table", { name: "Holdings" });
	await expect(holdingsTable.locator("thead")).toContainText("Exits");
	await expect(holdingsTable.locator('img[src^="/brand/chains/"]').first()).toBeVisible();
	const addExits = holdingsTable.getByRole("link", { name: "Add exits" }).first();
	await expect(addExits).toBeVisible();
	await expect(addExits).toHaveAttribute("href", "/exits");

	await page.getByRole("button", { name: "Customize" }).click();
	await page.getByRole("menu", { name: "Holdings fields" }).getByLabel("Balance").check();
	await expect(page.getByRole("table", { name: "Holdings" }).locator("thead th")).toHaveCount(7);

	await page.goto("/settings/display");
	const holdings = page.getByTestId("display-holdings");
	await expect(holdings).toContainText("Balance");
	await holdings.getByRole("button", { name: "Reset" }).click();
	await expect(holdings).toContainText("Value, P&L $ and %, Share of book, Liquidity, Exits");

	await page.goto("/");
	await expect(page.getByRole("table", { name: "Holdings" }).locator("thead th")).toHaveCount(6);
});
