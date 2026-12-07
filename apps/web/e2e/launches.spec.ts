// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test, type Page } from "./test";

const noExternal = (page: Page) => {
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

/** Complete one deliberate hold: press, keep the pointer down past 650 ms, release. */
async function hold(page: Page, testId: string) {
	const button = page.getByTestId(testId);
	await button.scrollIntoViewIfNeeded();
	await expect(button).toBeEnabled();
	const box = (await button.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await page.mouse.down();
	await page.waitForTimeout(750);
	await page.mouse.up();
}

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

test("launches renders the discovery feed with source, age and honest unknowns", async ({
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
		"Liquidity",
		"Vol 24h",
		"24h",
		"Safety",
		"Bonding",
		"Trade",
	]);
	await expect(table.locator("tbody tr")).toHaveCount(14);

	// Safety is fail-closed evidence with its source and age, never a bare pass.
	await expect(table.locator("tbody tr td:nth-child(7)").first()).toContainText(/fixture · \d+s old/);
	// Unknown values are badges, never zero or a pass.
	await expect(table.getByText("unknown", { exact: true }).first()).toBeVisible();

	// Bonding is drawn only where the source answered; the rest is unknown.
	await expect(table.getByRole("progressbar", { name: "Bonding curve progress" }).first()).toBeVisible();
	await expect(table.getByText("bonding", { exact: true }).first()).toBeVisible();

	// Trade per row links to the token quote panel route.
	const trades = table.getByRole("link", { name: "Trade" });
	await expect(trades).toHaveCount(14);
	await expect(trades.first()).toHaveAttribute("href", /^\/tokens\//);

	// The page's own paper claim, not the sidebar rail's hidden abbreviation.
	await expect(page.locator("main").getByText("PAPER", { exact: true }).first()).toBeVisible();

	expect(external, `unexpected external requests: ${external.join(", ")}`).toEqual([]);
});

test("launches filters are URL state and the server re-reads them", async ({ page }) => {
	await page.goto("/launches");
	const all = await page.locator("table tbody tr").count();

	await page.goto("/launches?min_liquidity_usd=1000000");
	await expect(
		page.getByRole("link", { name: /Remove filter Liq ≥ \$1000000/ }),
	).toBeVisible();
	// The form keeps the applied value, so a second apply does not drop it.
	await expect(page.getByLabel("Minimum liquidity in USD")).toHaveValue("1000000");
	const filtered = await page.locator("table tbody tr").count();
	expect(filtered).toBeGreaterThan(0);
	expect(filtered).toBeLessThan(all);

	// Removing the chip goes back to the unfiltered feed.
	await page.getByRole("link", { name: /Remove filter Liq ≥ \$1000000/ }).click();
	await expect(page).toHaveURL(/\/launches$/);
	await expect(page.locator("table tbody tr")).toHaveCount(all);
});

test("launches says empty instead of inventing a row", async ({ page }) => {
	await page.goto("/launches?min_volume_usd=999999999999");
	await expect(page.getByText("NO_QUALIFIED_MOVERS")).toBeVisible();
	await expect(page.locator("table")).toHaveCount(0);
	await expect(page.getByRole("link", { name: "Reset filters" }).first()).toBeVisible();
});

test("a saved preset applies its filters, and saving and deleting take a hold", async ({
	page,
}) => {
	const writes: Array<{ method: string; body: unknown; path: string }> = [];
	await page.route("**/api/v1/discovery/filter-presets**", async (route) => {
		const request = route.request();
		writes.push({
			method: request.method(),
			body: request.postDataJSON?.() ?? null,
			path: new URL(request.url()).pathname,
		});
		if (request.method() === "DELETE") {
			await route.fulfill({
				status: 200,
				contentType: "application/json",
				body: JSON.stringify({ deleted: true }),
			});
			return;
		}
		await route.fulfill({
			status: 201,
			contentType: "application/json",
			body: JSON.stringify({
				id: "preset-new",
				name: "My preset",
				chain: "all",
				created_at: null,
				updated_at: null,
			}),
		});
	});

	await page.goto("/launches?min_liquidity_usd=500000");

	// Applying a preset is a link carrying its filters.
	await page.getByRole("link", { name: "Fresh and deep" }).click();
	await expect(page).toHaveURL(/min_age_minutes=5/);
	await expect(page).toHaveURL(/min_liquidity_usd=50000/);

	// Saving is a deliberate hold and posts the filters currently applied.
	await page.getByLabel("Preset name").fill("My preset");
	await hold(page, "preset-save");
	await expect
		.poll(() => writes.filter((write) => write.method === "POST").length)
		.toBe(1);
	const posted = writes.find((write) => write.method === "POST");
	expect(posted?.body).toMatchObject({
		name: "My preset",
		chain: "all",
		min_liquidity_usd: "50000",
		min_age_seconds: 300,
	});

	// A tap on delete sends nothing; a full hold deletes that preset.
	await page.getByTestId("preset-delete-fixture-preset-fresh").click();
	expect(writes.filter((write) => write.method === "DELETE")).toHaveLength(0);
	await hold(page, "preset-delete-fixture-preset-fresh");
	await expect
		.poll(() => writes.filter((write) => write.method === "DELETE").length)
		.toBe(1);
	expect(writes.find((write) => write.method === "DELETE")?.path).toBe(
		"/api/v1/discovery/filter-presets/fixture-preset-fresh",
	);
});

test("launches screenshot at desktop and mobile widths", async ({ page }) => {
	await page.goto("/launches");
	await page.screenshot({ path: ".shots/launches-1440.png", fullPage: true });
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto("/launches");
	await expect(page.getByRole("navigation", { name: "Primary mobile navigation" })).toBeVisible();
	await page.screenshot({ path: ".shots/launches-390.png", fullPage: true });
});
