// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const TRADE_URL = `/trade?chain=solana&token=${BONK_MINT}`;

// The Trade port: the activity strip, the Market and Safety cards, the dock and
// the phone keys. Values come from the served metadata read; a value the source did
// not serve stays an explicit unknown, never an invented number.

test("the activity strip switches windows and shows the served split", async ({ page }) => {
	await page.goto(TRADE_URL);
	const strip = page.getByTestId("activity-strip");
	await expect(strip).toBeVisible();

	const tabs = strip.getByRole("tab");
	await expect(tabs).toHaveCount(4);
	await tabs.nth(0).click();
	await expect(tabs.nth(0)).toHaveAttribute("aria-selected", "true");
	await expect(tabs.nth(1)).toHaveAttribute("aria-selected", "false");

	// The fixture serves a buy and sell count for this pair, so both legends carry the
	// served numbers and no cell invents a total the source did not send.
	await expect(strip.getByText(/\d+ buys/)).toBeVisible();
	await expect(strip.getByText(/\d+ sells/)).toBeVisible();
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
