// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

test("market rows carry the exported chain mark and a letter-coin fallback", async ({
	page,
}) => {
	await page.goto("/markets");
	const rows = page.locator("table tbody tr");
	await expect(rows.first()).toBeVisible();

	const coins = page.locator('[data-testid="coin"]');
	await expect(coins).toHaveCount(await rows.count());

	const bonk = rows.filter({ hasText: "BONK" }).first();
	const bonkCoin = bonk.locator('[data-testid="coin"]');
	await expect(bonkCoin).toHaveAttribute("data-size", "md");
	// BONK has no exported logo, so the disc shows the ticker's first letter.
	await expect(bonkCoin.locator("span").first()).toHaveText("B");
	// The badge is the exported chain mark, at the board's default size.
	const badge = bonkCoin.locator("img");
	await expect(badge).toHaveAttribute("src", /\/brand\/chains\/solana\.svg$/);
	await expect(badge).toHaveAttribute("width", "14");
	await expect(badge).toHaveAttribute("height", "14");
	const badgeBox = await badge.boundingBox();
	expect(badgeBox?.width).toBeCloseTo(14, 0);
});

test("the market row carries the board's 7-day spark and no separate chain column", async ({
	page,
}) => {
	await page.goto("/markets");
	const table = page.locator("table").first();
	// The board keeps the chain in the asset subtitle, so there is no Chain header.
	await expect(table.locator("thead th").filter({ hasText: /^Chain$/ })).toHaveCount(0);
	// The board's column order ends the market values with Liquidity, then the spark.
	const headers = table.locator("thead th");
	await expect(headers.nth(5)).toHaveText("Liquidity");
	await expect(headers.nth(6)).toHaveText("7d");
	const bonk = table.locator("tbody tr").filter({ hasText: "BONK" }).first();
	const sparkCell = bonk.locator("td").nth(6);
	const spark = sparkCell.locator("svg");
	await expect(spark).toHaveCount(1);
	await expect(spark).toHaveAttribute("aria-label", /BONK last 7 days/);
	// The board's spark geometry: 96×28 with a 1.5 px stroke.
	await expect(spark).toHaveAttribute("width", "96");
	await expect(spark).toHaveAttribute("height", "28");
	const line = spark.locator("polyline");
	await expect(line).toHaveAttribute("stroke-width", "1.5");
	// Coloured by trend: the board's green when the week rose, red when it fell.
	const ys = ((await line.getAttribute("points")) ?? "")
		.trim()
		.split(/\s+/)
		.map((point) => Number(point.split(",")[1]));
	const wrapper = sparkCell.locator("span").first();
	await expect(wrapper).toHaveAttribute(
		"style",
		ys[ys.length - 1] < ys[0] ? /--green/ : /--red/,
	);
	// The board's markets row has no star; its watchlist frame carries that control.
	await expect(bonk.getByRole("button")).toHaveCount(0);
});

test("the asset label reads name, then symbol and chain chip", async ({ page }) => {
	await page.goto("/markets");
	const bonk = page.locator("table tbody tr").filter({ hasText: "BONK" }).first();
	const label = bonk.locator('[data-testid="asset-label"]');
	await expect(label).toBeVisible();
	await expect(label).toContainText("Bonk");
	await expect(label).toContainText("BONK");
	await expect(label).toContainText("Solana");
	// The badge on the coin and the chip in the label use the same exported mark.
	const chips = label.locator('img[src$="/brand/chains/solana.svg"]');
	await expect(chips).toHaveCount(2);
});

test("the markets row takes the board's #tmajors column widths", async ({ page }) => {
	// The board is 1630 px at 1920 with its agent panel closed, and the app matches it
	// only when its own panel is closed: otherwise the main column is 400 px narrower.
	await page.addInitScript(() => localStorage.setItem("ezchain.agent.open", "0"));
	await page.setViewportSize({ width: 1920, height: 1080 });
	await page.goto("/markets");
	const table = page.locator("table").first();
	await expect(table.locator("tbody tr").first()).toBeVisible();
	const tableWidth = await table.evaluate((t) => t.getBoundingClientRect().width);
	// The board's share of #tmajors at every width it was measured (1440-2560):
	// asset 19.50%, price 11.50%, 24h 9.37%, liquidity 14.62%, last 7 days 13.36%.
	const share = async (n: number) =>
		(await table.locator("thead th").nth(n).evaluate((th) => th.getBoundingClientRect().width)) /
		tableWidth;
	expect(await share(0)).toBeCloseTo(0.195, 2);
	expect(await share(1)).toBeCloseTo(0.115, 2);
	expect(await share(3)).toBeCloseTo(0.0937, 3);
	expect(await share(5)).toBeCloseTo(0.1462, 3);
	expect(await share(6)).toBeCloseTo(0.1336, 3);
});
