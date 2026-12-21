// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// Automate is one surface for strategies, backtests and alert rules. These cases pin
// the board's table columns, the honest unknown cells, and a rule editor that never
// turns a stored rule into a fired alert.

test("the strategies table carries the board's columns and honest unknown cells", async ({
	page,
}) => {
	await page.goto("/automate");
	await expect(page.getByRole("heading", { name: "Automate", level: 1 })).toBeVisible();
	const table = page.getByTestId("automations-table");
	await expect(table).toBeVisible();
	for (const column of ["Strategy", "Type", "Market", "Status", "P&L · 30d", "Trades", "Last action"]) {
		await expect(table.getByRole("columnheader", { name: column })).toBeVisible();
	}
	const bonk = table.locator('tr[data-strategy="str-bonk-momentum"]');
	await expect(bonk).toContainText("BONK momentum");
	await expect(bonk).toContainText("BONK · solana");
	await expect(bonk).toContainText("Momentum");
	await expect(
		bonk.getByTitle("not returned by the strategy list endpoint").first(),
	).toHaveText("—");
	await expect(page.getByText(/paused strategy is skipped by the scheduler/i)).toBeVisible();
});

test("the alert rule editor stores a rule without claiming it fired", async ({ page }) => {
	await page.goto("/automate?tab=alerts");
	await expect(page.getByRole("heading", { name: "New alert" })).toBeVisible();

	// A metadata metric is named, but the API does not serve it, so it cannot be stored.
	await page.getByLabel("Metric").selectOption("liquidity_usd");
	await expect(page.getByText(/no liquidity metric yet/i)).toBeVisible();
	await expect(page.getByRole("button", { name: "Create alert" })).toBeDisabled();

	await page.getByLabel("Metric").selectOption("price_usd");
	await page.getByLabel("Token address").fill("So11111111111111111111111111111111111111112");
	await page.getByLabel("Threshold").fill("150");
	await expect(page.getByText(/When .* on .* price is above 150/)).toBeVisible();
	await page.getByRole("button", { name: "Create alert" }).click();

	await expect(page.locator("#main").getByRole("status")).toContainText(
		"Fixture session: the rule is shown here only",
	);
	await expect(page.getByText("Saved · not evaluated yet").first()).toBeVisible();
	// The fixture history names its source and the age of the observation.
	await expect(page.getByText(/source dexscreener/)).toBeVisible();
	await expect(page.getByText(/observed .* ago/)).toBeVisible();
	// Nothing was evaluated, so nothing may read as a fired alert.
	await expect(page.getByText(/Last fired/)).toHaveCount(0);
});

test("the backtests tab shows the typed unavailable read in fixture mode", async ({ page }) => {
	await page.goto("/automate?tab=backtests");
	await expect(page.getByText(/Backtests are not part of the labelled fixture set/)).toBeVisible();
});
