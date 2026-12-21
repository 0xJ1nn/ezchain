// SPDX-License-Identifier: AGPL-3.0-or-later
import { holdPointer } from "./press";
import { expect, test, type Page } from "./test";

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

test("launches renders the discovery births feed with real safety evidence", async ({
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

	// The board's launches table (design/brand app.html #tlaunch): Launch, Age, the
	// discovery columns and the per-token metadata columns, then Checks and Trade.
	const table = page.locator("table").first();
	await expect(table.locator("thead th")).toContainText([
		"Launch",
		"Age",
		"Source · age",
		"Curve progress",
		"Safety",
		"LP custody",
		"Price",
		"Market cap",
		"Liquidity",
		"Holders",
		"5m",
		"1h",
		"BSR",
		"Volume",
		"Checks",
		"Trade",
	]);
	await expect(table.locator("tbody tr")).toHaveCount(5);
	// Every check badge names its count, never a silent pass.
	await expect(table.locator("tbody tr td:nth-child(15) .badge").first()).toBeVisible();

	// Safety is the discovery source's own verdict with its taxonomy reason, and LP
	// custody is the named check behind it: never a bare "unknown" with a title only.
	await expect(table.getByText(/SAFETY_(VERIFIED|FLAGGED|UNKNOWN)/).first()).toBeVisible();
	await expect(table.getByText(/lp_custody_(verified|flagged)|not checked/).first()).toBeVisible();
	await expect(table.locator("tbody tr[data-tradeable='false']").first()).toBeVisible();

	// Dev history has no API field in this build: the column is removed and the gap is
	// documented with the taxonomy code, not rendered as a permanent unknown.
	await expect(table.locator("thead th", { hasText: "Dev history" })).toHaveCount(0);
	await expect(page.getByText("SAFETY_NOT_IMPLEMENTED").first()).toBeVisible();

	// The page's own paper claim, not the sidebar rail's hidden abbreviation.
	await expect(page.locator("main").getByText("PAPER", { exact: true }).first()).toBeVisible();

	// Trade per row links to the token quote panel route.
	const trades = table.getByRole("link", { name: "Trade" });
	await expect(trades).toHaveCount(5);
	await expect(trades.first()).toHaveAttribute("href", /^\/tokens\//);

	// Newest first: first row age is youngest.
	const ages = await table.locator("tbody tr td:nth-child(2)").allTextContents();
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

test("markets launches tab puts the feed's filters on top of the board's table", async ({
	page,
}) => {
	const external = noExternal(page);
	const response = await page.goto("/markets?tab=launches");
	expect(response?.status()).toBe(200);
	await expect(page.getByRole("heading", { name: "Markets", level: 1 })).toBeVisible();
	await expect(page.getByRole("tab", { name: "Launches" })).toHaveAttribute(
		"aria-selected",
		"true",
	);

	const banner = page.getByRole("status", { name: "Data mode" });
	await expect(banner.getByText("FIXTURE", { exact: true })).toBeVisible();
	await expect(banner).not.toContainText("LIVE");
	// No live claim anywhere on the tab (restored pin).
	await expect(page.getByText("LIVE · DexScreener")).toHaveCount(0);

	// Frame 44, option C: the board's Launches table and its default fields.
	const card = page.getByTestId("launches-card");
	const table = card.locator("table");
	await expect(table.locator("thead th")).toContainText([
		"Launch",
		"Age",
		"Market cap",
		"Liquidity",
		"Holders",
		"5m",
		"1h",
		"BSR",
		"Checks",
	]);
	await expect(table.locator("tbody tr")).toHaveCount(14);

	// Newest first, and the first row's age is known (restored pins): the youngest
	// fixture pair is four minutes old.
	const ages = await table.locator("tbody tr td:nth-child(2)").allTextContents();
	expect(ages.length).toBe(14);
	expect(ages[0]).toContain("4m");

	// Money is the board's compact form, never a raw dollar integer.
	await expect(table).not.toContainText(/\$\d{7,}/);
	await expect(table.locator("tbody tr td:nth-child(4)").first()).toContainText(/\$/);

	// Checks are the feed's own named checks; unknown checks count as unknown.
	await expect(table.getByText(/of 7/).first()).toBeVisible();
	await expect(table.getByText(/· \d+ unknown/).first()).toBeVisible();

	// Trade per row links to the token quote panel route.
	const trades = table.getByRole("link", { name: "Trade" });
	await expect(trades).toHaveCount(14);
	await expect(trades.first()).toHaveAttribute("href", /^\/tokens\//);

	// The full filter form stays closed until Add filter opens it.
	await expect(page.getByLabel("Minimum liquidity in USD")).toBeHidden();
	await page.getByRole("link", { name: "Add filter" }).click();
	await expect(page.getByLabel("Minimum liquidity in USD")).toBeVisible();

	// Bonding is a Customize field, off by default. Switched on, it renders the board's
	// progress bar where the source answered and Migrated where a pair has migrated.
	await expect(table.locator("thead th", { hasText: "Bonding" })).toHaveCount(0);
	await card.getByRole("button", { name: /Customize/ }).click();
	await page.getByRole("checkbox", { name: "Bonding" }).check();
	await expect(table.locator("thead th", { hasText: "Bonding" })).toBeVisible();
	await expect(table.getByText("Bonding", { exact: true }).nth(1)).toBeVisible();
	await expect(table.getByText("Migrated", { exact: true }).first()).toBeVisible();

	expect(external, `unexpected external requests: ${external.join(", ")}`).toEqual([]);
});

test("markets launches tab filters are URL state and the server re-reads them", async ({
	page,
}) => {
	await page.goto("/markets?tab=launches");
	const all = await page.locator("[data-testid='launches-card'] table tbody tr").count();

	await page.goto("/markets?tab=launches&min_liquidity_usd=1000000");
	await expect(
		page.getByRole("link", { name: /Remove filter Liquidity ≥ \$1\.00M/ }),
	).toBeVisible();
	// The form keeps the applied value, so a second apply does not drop it.
	await expect(page.getByLabel("Minimum liquidity in USD")).toHaveValue("1000000");
	const filtered = await page.locator("[data-testid='launches-card'] table tbody tr").count();
	expect(filtered).toBeGreaterThan(0);
	expect(filtered).toBeLessThan(all);

	// Removing the chip goes back to the unfiltered feed, still on the tab.
	await page.getByRole("link", { name: /Remove filter Liquidity ≥ \$1\.00M/ }).click();
	await expect(page).toHaveURL(/tab=launches$/);
	await expect(page.locator("[data-testid='launches-card'] table tbody tr")).toHaveCount(all);
});

test("markets launches tab says empty instead of inventing a row", async ({ page }) => {
	await page.goto("/markets?tab=launches&min_volume_usd=999999999999");
	await expect(page.getByText("NO_QUALIFIED_MOVERS")).toBeVisible();
	await expect(page.locator("[data-testid='launches-card'] table")).toHaveCount(0);
	await expect(page.getByRole("link", { name: "Reset filters" }).first()).toBeVisible();
});

test("markets launches tab surfaces CHAIN_NOT_FOUND instead of invented rows", async ({
	page,
}) => {
	await page.goto("/markets?tab=launches&chain=nope");
	await expect(page.getByText("CHAIN_NOT_FOUND")).toBeVisible();
	await expect(page.getByText(/unknown chain nope/)).toBeVisible();
	await expect(page.locator("[data-testid='launches-card'] table")).toHaveCount(0);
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

	await page.goto("/markets?tab=launches&min_liquidity_usd=500000");

	// Applying a preset is a link carrying its filters onto the tab.
	await page.getByRole("link", { name: "Fresh and deep" }).click();
	await expect(page).toHaveURL(/tab=launches/);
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

async function hold(page: Page, testId: string) {
	const button = page.getByTestId(testId);
	await button.scrollIntoViewIfNeeded();
	await expect(button).toBeEnabled();
	const box = (await button.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await holdPointer(page, 750);
}

test("launches screenshot at desktop and mobile widths", async ({ page }) => {
	await page.goto("/launches");
	await page.screenshot({ path: ".shots/launches-1440.png", fullPage: true });
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto("/launches");
	await expect(page.getByRole("navigation", { name: "Primary mobile navigation" })).toBeVisible();
	await page.screenshot({ path: ".shots/launches-390.png", fullPage: true });
});
