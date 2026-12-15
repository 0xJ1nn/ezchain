// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

test("performance page renders the server series without inventing points", async ({ page }) => {
	await page.route("**/api/v1/paper/performance*", async (route) => {
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				mode: "paper",
				as_of: "2026-10-22T12:00:00Z",
				cash_usd: "100",
				equity_usd: "110",
				realized_usd: "10",
				unrealized_usd: "0",
				fees_usd: "1",
				trades: 2,
				wins: 1,
				losses: 1,
				win_rate_pct: "50",
				open_positions: 0,
				complete: true,
				marks_unknown: false,
				by_token: [],
				daily_realized: [],
				window: "all",
				source: "ledger",
				reason: null,
				equity_series: [
					{ t: "2026-10-22T12:00:00Z", timestamp: "2026-10-22T12:00:00Z", value: "100", equity_usd: "100" },
					{ t: "2026-10-22T12:05:00Z", timestamp: "2026-10-22T12:05:00Z", value: "110", equity_usd: "110" },
				],
				realized_pnl_series: [
					{ t: "2026-10-22T12:00:00Z", timestamp: "2026-10-22T12:00:00Z", value: "0", realized_pnl_usd: "0" },
					{ t: "2026-10-22T12:05:00Z", timestamp: "2026-10-22T12:05:00Z", value: "10", realized_pnl_usd: "10" },
				],
				drawdown_series: [
					{ t: "2026-10-22T12:00:00Z", timestamp: "2026-10-22T12:00:00Z", value: "0", drawdown_pct: "0" },
					{ t: "2026-10-22T12:05:00Z", timestamp: "2026-10-22T12:05:00Z", value: "0", drawdown_pct: "0" },
				],
				series: { equity: [], realized_pnl: [], drawdown: [] },
			}),
		});
	});
	await page.goto("/performance");
	await expect(page.getByRole("heading", { name: "Performance", level: 1 })).toBeVisible();

	// The board's period segment and the chain filter are real controls even when
	// the read behind them is unavailable.
	const period = page.locator('form.seg[aria-label="Period"]');
	await expect(period.getByRole("button", { name: "1M" })).toBeVisible();
	await expect(period.getByRole("button", { name: "3M" })).toBeVisible();
	await expect(period.getByRole("button", { name: "1Y" })).toBeVisible();
	await expect(period.getByRole("button", { name: "All" })).toBeVisible();
	await expect(page.getByLabel("Chain", { exact: true })).toBeVisible();

	// Fixture mode cannot read the performance endpoint: the page names the typed
	// code instead of printing zeros, and the board's four cards are not filled
	// from a stat the API did not send.
	await expect(page.getByText("FIXTURE_UNAVAILABLE").first()).toBeVisible();
	await expect(page.getByText("never a zero").first()).toBeVisible();
	await expect(page.getByText("Profit factor")).toHaveCount(0);
	await expect(page.getByText("Return · All")).toHaveCount(0);

	// The board's equity card carries the title and the range control only: no
	// provenance sub-line or footer is added beside the chart, and with no
	// server series the shared chart testid is absent rather than drawn.
	const equityPanel = page
		.locator("section.panel")
		.filter({ has: page.getByRole("heading", { name: "Equity", exact: true }) });
	await expect(equityPanel).toBeVisible();
	await expect(equityPanel.locator(".panel-head .sub")).toHaveCount(0);
	await expect(equityPanel).not.toContainText("server points");
	await expect(equityPanel).not.toContainText("Source:");
	await expect(equityPanel.getByTestId("equity-series")).toHaveCount(0);

	// Every fixture strategy is listed, and its own performance read is typed.
	const byStrategy = page.locator("section.panel").filter({ hasText: "By strategy" });
	await expect(byStrategy.getByRole("table")).toBeVisible();
	await expect(byStrategy.getByText("FIXTURE_UNAVAILABLE").first()).toBeVisible();
	await expect(byStrategy).toContainText("never the whole account's");
});

test("period and chain filters send the API's window and keep every chain option", async ({
	page,
}) => {
	await page.goto("/performance");

	const chainSelect = page.getByLabel("Chain", { exact: true });
	const optionValues = () =>
		chainSelect
			.locator("option")
			.evaluateAll((options) => options.map((option) => (option as HTMLOptionElement).value));
	const initialValues = await optionValues();
	// "All chains" plus more than one registry chain, so the filter has a choice.
	expect(initialValues.length).toBeGreaterThan(3);

	const period = page.locator('form.seg[aria-label="Period"]');
	await period.getByRole("button", { name: "1M", exact: true }).click();
	await page.waitForURL(/window=30d/);
	await page
		.locator('form.seg[aria-label="Period"]')
		.getByRole("button", { name: "1Y", exact: true })
		.click();
	await page.waitForURL(/window=365d/);
	// 365d is one year in a unit the API parses; "1y" silently meant all history.
	expect(page.url()).not.toContain("window=1y");

	const chosen = initialValues[1];
	await page.getByLabel("Chain", { exact: true }).selectOption(chosen);
	await page.getByRole("button", { name: "Apply" }).click();
	await page.waitForURL((url) => url.searchParams.get("chain") === chosen);
	// The API filters its rows by chain; the select must not collapse to it.
	expect(await optionValues()).toEqual(initialValues);
});
