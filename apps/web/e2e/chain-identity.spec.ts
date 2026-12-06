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
