// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The board's Home portfolio card and the portfolio page's position tiles are projections
// of server data. Every point and tile value must come from a returned field; an unread
// series stays typed and an unreturned chart or ladder zone stays empty rather than being
// drawn or guessed.

test("the home plots the supplied equity series", async ({ page }) => {
	await page.goto("/");
	const card = page.locator(".card.pv");
	await expect(card).toContainText("Portfolio value");
	const chart = page.locator(".card.pv svg.ezc");
	await expect(chart).toBeVisible();
	await expect(chart).toHaveAttribute("aria-label", /Equity history, 6 of 6 points plotted/);
	// One plotted point per fixture point; no point is invented to smooth the line.
	const line = page.getByTestId("equity-series");
	await expect(page.getByTestId("equity-basis")).toContainText("current prices");
	const d = await line.getAttribute("d");
	expect((d ?? "").match(/[ML]/g)?.length).toBe(6);

	await page.screenshot({ path: ".shots/dashboard-history-1440.png", fullPage: true });
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto("/");
	await expect(page.getByTestId("equity-series")).toBeVisible();
	await page.screenshot({ path: ".shots/dashboard-history-390.png", fullPage: true });
});

test("open-position tiles use only server fields for chart and ladder zones", async ({ page }) => {
	await page.goto("/portfolio");
	const tiles = page.locator('[data-view="tile"]');
	await expect(tiles).toBeVisible();
	const count = await tiles.locator("article.tile").count();
	expect(count).toBeGreaterThan(0);

	const first = tiles.locator("article.tile").first();
	await expect(first).toContainText("No chart history returned");
	await expect(first).toContainText("NOT REPORTED");
	// A missing exit plan is not a blocked sell.
	await expect(first).not.toContainText("Sell is unavailable.");
	await expect(first).toContainText("NO HOLD BUDGET RETURNED");
	// The server does not return a percentage, so the tile prints — rather than 0%.
	const pnl = first.locator(".tile-pnl .pct");
	await expect(pnl).toHaveText("—");
	// Marks keep their server verdict as text, never a colour-only dot.
	await expect(first.locator(".tile-price")).toContainText("jupiter ·");
	await expect(first.locator(".tile-prov")).toContainText(/mark (fresh|stale|unknown|future|dead)/);
});

test("a flat account has no holdings and a failed series shows its code", async ({ page }) => {
	await page.goto("/?state=flat");
	await expect(page.getByText("The paper account is flat. No holdings to display.")).toBeVisible();

	await page.goto("/?state=series-unavailable");
	const card = page.locator(".card.pv");
	await expect(card).toContainText("FIXTURE_DEMO_SERIES_ERROR");
	await expect(card).toContainText("Fixture demo: the performance series read failed.");
	await expect(page.getByTestId("equity-series")).toHaveCount(0);
});
