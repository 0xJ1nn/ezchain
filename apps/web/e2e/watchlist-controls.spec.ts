// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The Watchlist field controls, sort, filter chips and per-row actions (issues #361 and
// #511). One star entry is seeded in localStorage exactly as a star on a token page
// would leave it; the market row and its metadata come from the fixture boundary.

const BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const WIF = "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm";

async function seed(page: import("@playwright/test").Page) {
	await page.goto("/markets");
	await page.evaluate(
		([bonk, wif]) =>
			localStorage.setItem(
				"ezchain.watchlist.v1",
				JSON.stringify([
					{
						chain: "solana",
						base_token: bonk,
						symbol: "BONK",
						name: "Bonk",
						added_at: "2026-01-01T00:00:00.000Z",
					},
					{
						chain: "solana",
						base_token: wif,
						symbol: "WIF",
						name: "dogwifhat",
						added_at: "2026-01-01T00:00:00.000Z",
					},
				]),
			),
		[BONK, WIF],
	);
}

test("field choices persist per section and reset from Customize", async ({ page }) => {
	await seed(page);
	await page.goto("/watchlist");
	const table = page.locator("table").first();
	await expect(table.locator("thead th", { hasText: "Price" })).toBeVisible();
	await expect(table.locator("thead th", { hasText: "Market cap" })).toHaveCount(0);

	await page.getByRole("button", { name: /Customize/ }).click();
	const marketCap = page.getByRole("checkbox", { name: "Market cap" });
	await marketCap.check();
	await expect(table.locator("thead th", { hasText: "Market cap" })).toBeVisible();

	// Stored under the section's own key, so a reload and the Display pane read it back.
	expect(
		JSON.parse(
			(await page.evaluate(() => localStorage.getItem("ez-fields:watchlist"))) ?? "[]",
		),
	).toContain("mc");
	await page.reload();
	await expect(page.locator("table").first().locator("thead th", { hasText: "Market cap" })).toBeVisible();

	await page.getByRole("button", { name: /Customize/ }).click();
	await page.getByRole("button", { name: "Reset" }).click();
	await expect(page.locator("table").first().locator("thead th", { hasText: "Market cap" })).toHaveCount(0);
});

test("any column sorts, and the sort survives a reload", async ({ page }) => {
	await seed(page);
	await page.goto("/watchlist");
	const table = page.locator("table").first();
	const price = table.getByRole("button", { name: "Sort by Price" });
	await price.click();
	await expect(price).toHaveAttribute("aria-pressed", "true");
	const first = await table.locator("tbody tr").first().innerText();

	await page.reload();
	await expect(page.locator("table").first().getByRole("button", { name: "Sort by Price" })).toHaveAttribute(
		"aria-pressed",
		"true",
	);
	// A second click on the same column flips the direction.
	await page.locator("table").first().getByRole("button", { name: "Sort by Price" }).click();
	await expect(page.locator("table").first().locator("tbody tr").first()).not.toHaveText(first);
});

test("filter chips are enforced and removable", async ({ page }) => {
	await seed(page);
	await page.goto("/watchlist");
	const table = page.locator("table").first();
	await expect(table.locator("tbody tr")).toHaveCount(2);

	await page.getByRole("button", { name: /Add filter/ }).click();
	await page.getByLabel("Filter field").selectOption("liq");
	await page.getByLabel("Filter value").fill("999999999");
	await page.getByRole("button", { name: "Add", exact: true }).click();

	await expect(page.getByText(/Every starred row is hidden by the filters/)).toBeVisible();
	await expect(page.getByText("Liquidity ≥ 999999999")).toBeVisible();

	await page.getByRole("button", { name: "Remove Liquidity filter" }).click();
	await expect(table.locator("tbody tr")).toHaveCount(2);
});

test("a row opens Trade and creates an alert through the API", async ({ page }) => {
	const posted: unknown[] = [];
	await page.route("**/tokens/**/alerts", async (route) => {
		if (route.request().method() === "POST") {
			posted.push(route.request().postDataJSON());
			await route.fulfill({
				status: 200,
				contentType: "application/json",
				body: JSON.stringify({
					id: "rule-1",
					chain: "solana",
					token_address: BONK,
					field: "price",
					direction: "down",
					threshold_pct: "20",
					window: "5m",
					action: "notify",
					created_at: null,
					last_triggered_at: null,
				}),
			});
			return;
		}
		await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
	});

	await seed(page);
	await page.goto("/watchlist");
	const row = page.locator("table").first().locator("tbody tr").filter({ hasText: "BONK" });
	const trade = row.getByRole("link", { name: "Trade" });
	await expect(trade).toHaveAttribute("href", /\/trade\?chain=solana&token=/);

	await row.getByRole("button", { name: "Alert on BONK" }).click();
	const dialog = page.getByRole("dialog", { name: "Alerts for BONK" });
	await expect(dialog).toBeVisible();
	await dialog.getByRole("button", { name: "Create alert" }).click();
	await expect(dialog.getByText(/Alert saved/)).toBeVisible();
	expect(posted).toEqual([
		{ field: "price", direction: "down", threshold_pct: "20", window: "5m", action: "notify" },
	]);
	await dialog.getByRole("button", { name: "Close" }).click();
	await expect(dialog).toHaveCount(0);
});

test("an alert the API refuses shows its reason code", async ({ page }) => {
	await page.route("**/tokens/**/alerts", async (route) => {
		if (route.request().method() === "POST") {
			await route.fulfill({
				status: 422,
				contentType: "application/json",
				body: JSON.stringify({
					detail: { code: "ALERT_FIELD_UNKNOWN", message: "no such field", retryable: false },
				}),
			});
			return;
		}
		await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
	});
	await seed(page);
	await page.goto("/watchlist");
	const row = page.locator("table").first().locator("tbody tr").filter({ hasText: "BONK" });
	await row.getByRole("button", { name: "Alert on BONK" }).click();
	const dialog = page.getByRole("dialog", { name: "Alerts for BONK" });
	await dialog.getByRole("button", { name: "Create alert" }).click();
	await expect(dialog.getByText(/ALERT_FIELD_UNKNOWN/)).toBeVisible();
});

test("the alert dialog traps Tab, closes on Escape and returns focus to the bell", async ({
	page,
}) => {
	await page.route("**/tokens/**/alerts", async (route) => {
		await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
	});
	await seed(page);
	await page.goto("/watchlist");
	const bell = page
		.locator("table")
		.first()
		.locator("tbody tr")
		.filter({ hasText: "BONK" })
		.getByRole("button", { name: "Alert on BONK" });
	await bell.click();
	const dialog = page.getByRole("dialog", { name: "Alerts for BONK" });
	await expect(dialog).toBeVisible();
	// Tab cycles inside the dialog instead of leaving it.
	for (let i = 0; i < 8; i += 1) await page.keyboard.press("Tab");
	const stayedInside = await page.evaluate(() =>
		document.querySelector('[role="dialog"]')?.contains(document.activeElement),
	);
	expect(stayedInside).toBe(true);
	await page.keyboard.press("Escape");
	await expect(dialog).toHaveCount(0);
	await expect(bell).toBeFocused();
});
