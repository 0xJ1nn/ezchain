// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const TRADE_URL = `/trade?chain=solana&token=${BONK_MINT}`;

// The Trade port: the activity strip, the Market and Safety cards, the dock and
// the phone keys. Fixture mode has no metadata source, so every value must be an
// explicit unknown rather than an invented number.

test("the activity strip switches windows and never invents a figure", async ({ page }) => {
	await page.goto(TRADE_URL);
	const strip = page.getByTestId("activity-strip");
	await expect(strip).toBeVisible();

	for (const window of ["5m", "1h", "6h", "24h"]) {
		await expect(page.getByTestId(`strip-window-${window}`)).toBeVisible();
	}
	await page.getByTestId("strip-window-5m").click();
	await expect(page.getByTestId("strip-window-5m")).toHaveAttribute("aria-pressed", "true");
	await expect(page.getByTestId("strip-window-1h")).toHaveAttribute("aria-pressed", "false");

	// No window was served in fixture mode: each cell says why it is empty.
	await expect(page.getByTestId("strip-txns")).toContainText("no transaction counts");
	await expect(page.getByTestId("strip-volume")).toContainText("no volume");
	await expect(page.getByTestId("strip-makers")).toContainText("no maker counts");
	await expect(page.getByTestId("strip-bsr")).toContainText("no ratio is claimed");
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
