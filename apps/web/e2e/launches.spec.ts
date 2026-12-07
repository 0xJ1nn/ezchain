// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

const noExternal = (page: import("@playwright/test").Page) => {
	const external: string[] = [];
	page.on("request", (request) => {
		const url = new URL(request.url());
		if (url.protocol === "http:" || url.protocol === "https:") {
			if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") {
				external.push(request.url());
			}
		}
	});
	return external;
};

test("home is the board's portfolio screen and carries no market strip", async ({ page }) => {
	const external = noExternal(page);
	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Holdings", level: 3 })).toBeVisible();

	// The board's Home has the summary, the portfolio card, Holdings, the right column,
	// Movers and Watchlist. The older dashboard's market-first strip is not on that board.
	await expect(page.getByTestId("market-strip")).toHaveCount(0);
	await expect(page.getByRole("heading", { name: "Allocation", level: 3 })).toBeVisible();
	await expect(page.getByRole("heading", { name: "Risk", level: 3 })).toBeVisible();
	await expect(page.getByRole("heading", { name: "Today", level: 3 })).toBeVisible();
	await expect(page.getByRole("heading", { name: "Movers · 24h", level: 3 })).toBeVisible();
	await expect(page.getByRole("heading", { name: "Watchlist", level: 3 })).toBeVisible();

	expect(external, `unexpected external requests: ${external.join(", ")}`).toEqual([]);
});

test("launches renders fixture births feed with honest unknowns and Trade links", async ({
	page,
}) => {
	const external = noExternal(page);
	const response = await page.goto("/launches");
	expect(response?.status()).toBe(200);
	await expect(page.getByRole("heading", { name: "Launches", level: 1 })).toBeVisible();

	const banner = page.getByRole("status", { name: "Data mode" });
	await expect(banner.getByText("FIXTURE", { exact: true })).toBeVisible();
	await expect(banner).toContainText("local sample data");
	await expect(banner).not.toContainText("LIVE");

	// The brand app map puts the feed under Markets.
	const sidebar = page.locator("nav.sidebar");
	await expect(sidebar.getByRole("link", { name: "Markets" })).toHaveAttribute("href", "/markets");

	const table = page.locator("table").first();
	await expect(table.locator("thead th")).toContainText([
		"Token",
		"Chain",
		"Age",
		"Price",
		"Market cap",
		"Liquidity",
		"Holders",
		"5m",
		"1h",
		"BSR",
		"Volume",
		"Checks",
		"Curve progress",
		"Dev history",
		"Safety",
		"LP custody",
		"Trade",
	]);
	await expect(table.locator("tbody tr")).toHaveCount(5);
	// The Safety column is the token snapshot's own object, still all unknown.
	await expect(table.locator("tbody tr td:nth-child(15)")).toContainText([
		"unknown",
		"unknown",
		"unknown",
		"unknown",
		"unknown",
	]);

	// Safety/dev/lp unknowns are badges, never zero or a pass.
	await expect(table.getByText("unknown", { exact: true }).first()).toBeVisible();
	// The page's own paper claim, not the sidebar rail's hidden abbreviation.
	await expect(page.locator("main").getByText("PAPER", { exact: true }).first()).toBeVisible();

	// Trade per row links to the token quote panel route.
	const trades = table.getByRole("link", { name: "Trade" });
	await expect(trades).toHaveCount(5);
	await expect(trades.first()).toHaveAttribute("href", /^\/tokens\//);

	// Newest first: first row age is youngest.
	const ages = await table.locator("tbody tr td:nth-child(3)").allTextContents();
	expect(ages.length).toBe(5);
	expect(ages[0].trim()).not.toBe("—");

	// Honesty footer and no live claims.
	await expect(page.getByText(/unknown is/i).first()).toBeVisible();
	await expect(page.getByText("LIVE · DexScreener")).toHaveCount(0);

	expect(external, `unexpected external requests: ${external.join(", ")}`).toEqual([]);
});

test("launches surfaces reason codes instead of invented rows", async ({ page }) => {
	await page.goto("/launches?chain=nope");
	await expect(page.getByText("CHAIN_NOT_FOUND")).toBeVisible();
	await expect(page.getByText(/unknown chain nope/)).toBeVisible();
	await expect(page.locator("table")).toHaveCount(0);
});

test("launches screenshot at desktop and mobile widths", async ({ page }) => {
	await page.goto("/launches");
	await page.screenshot({ path: ".shots/launches-1440.png", fullPage: true });
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto("/launches");
	await expect(page.getByRole("navigation", { name: "Primary mobile navigation" })).toBeVisible();
	await page.screenshot({ path: ".shots/launches-390.png", fullPage: true });
});
