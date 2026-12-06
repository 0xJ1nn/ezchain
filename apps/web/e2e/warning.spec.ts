// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The settings screen reads the risk-check route; in sample mode it states that no
// limits can be shown rather than inventing a table. The Warning presentation itself
// takes its code and message from the API, never from localized copy in the browser.

test("risk limits name why they are unavailable in sample mode", async ({ page }) => {
	await page.goto("/settings/risk");

	await expect(page.getByRole("heading", { name: "Risk limits", level: 1 })).toBeVisible();
	await expect(page.getByText("WEB_FIXTURE")).toBeVisible();
	await expect(page.getByText("Sample data mode has no risk settings.")).toBeVisible();
	await expect(page.getByText("Reduce-only exits")).toBeVisible();
});

test("sample mode does not offer a save control", async ({ page }) => {
	await page.goto("/settings/risk");

	// No limits are reported in sample mode, so there is nothing to save. A real write is
	// never simulated and the agent's mode is never a control on this page.
	await expect(page.getByTestId("risk-limits-save")).toHaveCount(0);
	await expect(page.getByText("the agent has no override", { exact: false })).toBeVisible();
});
