// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The board's metadata surfaces: the Trade activity strip with its four windows, the
// Market and Safety cards, and the metadata columns on Launches and Trending. Every
// case runs on the fixture boundary, so the source is `fixture` and no number is live.

const BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const SCAM = "Scam1111111111111111111111111111111111111111";

test("the Trade activity strip switches windows and names its cells", async ({ page }) => {
	await page.goto(`/trade?chain=solana&token=${BONK}`);
	const strip = page.getByTestId("activity-strip");
	await expect(strip).toBeVisible();

	const tabs = strip.getByRole("tab");
	await expect(tabs).toHaveCount(4);
	await expect(tabs.nth(0)).toContainText("5m");
	await expect(tabs.nth(1)).toContainText("1h");
	await expect(tabs.nth(2)).toContainText("6h");
	await expect(tabs.nth(3)).toContainText("24h");
	// The board opens on 1h.
	await expect(tabs.nth(1)).toHaveAttribute("aria-selected", "true");

	for (const label of ["Txns", "Volume", "Makers", "BSR · buys ÷ sells"]) {
		await expect(strip.getByText(label, { exact: true })).toBeVisible();
	}
	// The server serves no window totals, so Txns/Volume/Makers print an unknown dash
	// and never a browser sum; the served buy/sell split and BSR still show.
	for (const label of ["Txns", "Volume", "Makers"]) {
		const cell = strip.locator(".mcell", { hasText: label }).first();
		await expect(cell.locator("b").first()).toHaveText("—");
	}
	await expect(strip.getByText(/buys$/).first()).toBeVisible();
	await expect(
		strip.locator(".mcell", { hasText: "BSR" }).locator("b").first(),
	).not.toHaveText("—");

	await tabs.nth(3).click();
	await expect(tabs.nth(3)).toHaveAttribute("aria-selected", "true");
	await expect(tabs.nth(1)).toHaveAttribute("aria-selected", "false");
});

test("a window older than the pair prints its reason instead of activity", async ({ page }) => {
	// SCAM is 27 minutes old in the fixture sample, so 1h, 6h and 24h cannot have trades.
	await page.goto(`/trade?chain=solana&token=${SCAM}`);
	const strip = page.getByTestId("activity-strip");
	await expect(strip.getByText("The pair is younger than this window.")).toBeVisible();

	await strip.getByRole("tab").nth(0).click();
	await expect(strip.getByText("The pair is younger than this window.")).toHaveCount(0);
	await expect(strip.getByText("Txns", { exact: true })).toBeVisible();
});

test("Customize hides a strip cell and the choice survives a reload", async ({ page }) => {
	await page.goto(`/trade?chain=solana&token=${BONK}`);
	const strip = page.getByTestId("activity-strip");
	const customize = strip.getByRole("button", { name: /Customize/ });
	await customize.click();
	const bsr = strip.getByRole("checkbox", { name: "BSR" });
	await expect(bsr).toBeChecked();
	await bsr.uncheck();
	await expect(strip.getByText("BSR · buys ÷ sells")).toHaveCount(0);

	await page.reload();
	await expect(page.getByTestId("activity-strip").getByText("BSR · buys ÷ sells")).toHaveCount(0);

	await page.getByTestId("activity-strip").getByRole("button", { name: /Customize/ }).click();
	await page.getByTestId("activity-strip").getByRole("button", { name: "Reset" }).click();
	await expect(page.getByTestId("activity-strip").getByText("BSR · buys ÷ sells")).toBeVisible();
});

test("the Market and Safety cards render served values and honest unknowns", async ({ page }) => {
	await page.goto(`/trade?chain=solana&token=${BONK}`);
	const market = page.getByLabel("Market metadata");
	for (const label of ["Market cap", "FDV", "Liquidity", "LP", "Holders", "Top 10", "Dev holds", "Pair age"]) {
		await expect(market.getByText(label, { exact: true })).toBeVisible();
	}
	await expect(market.locator('[data-testid="metadata-row"] .v').first()).not.toHaveText("—");

	const safety = page.getByLabel("Safety metadata");
	const checks = safety.getByTestId("metadata-check");
	await expect(checks).toHaveCount(7);
	await expect(safety.locator('[data-status="pass"]')).toHaveCount(7);

	// The deliberately unsafe sample: fails are red, an unchecked source is unknown
	// with its reason, never a pass.
	await page.goto(`/trade?chain=solana&token=${SCAM}`);
	const unsafeSafety = page.getByLabel("Safety metadata");
	await expect(unsafeSafety.locator('[data-status="fail"]').first()).toBeVisible();
	const unknown = unsafeSafety.locator('[data-status="unknown"]').first();
	await expect(unknown).toBeVisible();
	await expect(unknown.locator("b")).toHaveAttribute(
		"title",
		/CHECK_SOURCE_UNAVAILABLE|not checked|did not answer/i,
	);
});

test("Launches carries the metadata columns", async ({ page }) => {
	await page.goto("/launches");
	const table = page.locator("table").first();
	for (const header of ["Price", "Market cap", "Liquidity", "Holders", "5m", "1h", "BSR", "Volume", "Checks"]) {
		await expect(table.locator("thead th", { hasText: header }).first()).toBeVisible();
	}
	// Cells are found by their header, so a column added before them does not move the check.
	const headers = (await table.locator("thead th").allTextContents()).map((text) => text.trim());
	const firstRow = table.locator("tbody tr").first();
	await expect(firstRow.locator("td").nth(headers.indexOf("Market cap"))).not.toHaveText("—");
	await expect(firstRow.locator("td").nth(headers.indexOf("Checks"))).toContainText("of 7");
});

test("the Launches tab names its first column as the board does, and no ratio is negative", async ({
	page,
}) => {
	// The product serves Launches as a Markets tab; /launches redirects there in production.
	await page.goto("/markets?tab=launches");
	const table = page.locator("table").first();
	await expect(table.locator("thead th").first()).toHaveText("Launch");
	const headers = await table.locator("thead th").allTextContents();
	const bsr = headers.findIndex((header) => header.startsWith("BSR"));
	expect(bsr).toBeGreaterThan(0);
	const cells = table.locator(`tbody tr td:nth-child(${bsr + 1})`);
	await expect(cells.filter({ hasText: /\d/ }).first()).toBeVisible();
	for (const text of await cells.allTextContents()) expect(text).not.toMatch(/^\s*[-−]\d/);
});

test("Trending shows the board's metadata columns behind Customize", async ({ page }) => {
	await page.goto("/markets?tab=trending");
	const table = page.locator("table").first();
	// BSR and Checks are on by default; Holders is one of the board's off-by-default fields.
	await expect(table.locator("thead th", { hasText: "BSR" })).toBeVisible();
	await expect(table.locator("thead th", { hasText: "Checks" })).toBeVisible();
	await expect(table.locator("thead th", { hasText: "Holders" })).toHaveCount(0);

	const customize = page.getByRole("button", { name: /Customize/ }).first();
	await customize.click();
	const holders = page.getByRole("checkbox", { name: "Holders" });
	await expect(holders).not.toBeChecked();
	await holders.check();
	await expect(table.locator("thead th", { hasText: "Holders" })).toBeVisible();
	// Metadata arrives after hydration. Assert a metadata-only cell, not any cell with
	// a "$" (the market Price column always has one): the BONK row's Holders cell fills
	// in and its Checks badge is not unknown. BONK's mint is mixed-case base58, so this
	// also pins the case-sensitive key: a lower-cased Solana address would miss.
	const headers = (await table.locator("thead th").allTextContents()).map((text) =>
		text.trim(),
	);
	const holdersIndex = headers.indexOf("Holders");
	const checksIndex = headers.indexOf("Checks");
	expect(holdersIndex).toBeGreaterThanOrEqual(0);
	expect(checksIndex).toBeGreaterThanOrEqual(0);
	const bonkRow = table.locator("tbody tr", { hasText: "BONK" }).first();
	await expect(bonkRow.locator("td").nth(holdersIndex)).not.toHaveText("—");
	await expect(bonkRow.locator("td").nth(checksIndex)).not.toContainText("unknown");
});
