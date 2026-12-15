// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const TRADE_URL = `/trade?chain=solana&token=${BONK_MINT}`;

// The Trade port: the activity strip, the Market and Safety cards, the dock and
// the phone keys. Fixture values are sample data with their source; a value the
// source did not serve stays an explicit unknown, never an invented number.

test("the activity strip switches windows and never invents a figure", async ({ page }) => {
	await page.goto(TRADE_URL);
	const strip = page.getByTestId("activity-strip");
	await expect(strip).toBeVisible();

	// Main's strip (#850, kept by lead decision): four window tabs, 1h open.
	const tabs = strip.getByRole("tab");
	await expect(tabs).toHaveCount(4);
	for (const [index, window] of ["5m", "1h", "6h", "24h"].entries()) {
		await expect(tabs.nth(index)).toContainText(window);
	}
	await tabs.nth(0).click();
	await expect(tabs.nth(0)).toHaveAttribute("aria-selected", "true");
	await expect(tabs.nth(1)).toHaveAttribute("aria-selected", "false");

	// The server serves no window totals, so the strip never sums buys+sells
	// in the browser: each total is an honest dash over the served split.
	for (const label of ["Txns", "Volume", "Makers"]) {
		const cell = strip.locator(".mcell", { hasText: label }).first();
		await expect(cell.locator("b").first()).toHaveText("—");
	}
	await expect(strip.getByText(/buys$/).first()).toBeVisible();
});

test("the dock switches between positions, orders and fills", async ({ page }) => {
	await page.goto(TRADE_URL);
	const dock = page.getByTestId("trade-dock");
	await expect(dock).toBeVisible();
	await expect(page.getByTestId("dock-tab-positions")).toHaveAttribute("aria-selected", "true");

	await page.getByTestId("dock-tab-orders").click();
	await expect(page.getByTestId("dock-tab-orders")).toHaveAttribute("aria-selected", "true");
	// The tab formats the served order rows; it never invents one.
	await expect(dock).toContainText("Status");
	await expect(dock).toContainText("Reason");

	await page.getByTestId("dock-tab-fills").click();
	await expect(page.getByTestId("dock-tab-fills")).toHaveAttribute("aria-selected", "true");
	await expect(dock).toContainText("Notional");
	await expect(dock).toContainText("Fee");
});

test("the phone keys appear at 390 px and switch the side", async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto(TRADE_URL);

	const bar = page.locator(".mtrade");
	await expect(bar).toBeVisible();
	await expect(bar.getByRole("link", { name: /^Buy / })).toBeVisible();
	await expect(bar.getByRole("link", { name: /^Sell / })).toBeVisible();

	await bar.getByRole("link", { name: /^Sell / }).click();
	await expect(page).toHaveURL(/side=sell/);
});
