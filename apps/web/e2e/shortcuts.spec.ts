import { expect, test, type Page } from "./test";

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const TRADE_URL = `/trade?chain=solana&token=${BONK_MINT}`;

async function ready(page: Page) {
	await page.waitForFunction(() => document.documentElement.dataset.shortcutsReady === "true");
}

test("the settings row lists the shortcuts and key handling remains", async ({ page }) => {
	await page.goto("/settings/trading");
	await ready(page);
	await expect(page.getByText("Keyboard shortcuts", { exact: true })).toBeVisible();
	await expect(page.getByTestId("settings-shortcuts")).toHaveText("?");
	const row = page.locator(".between", { has: page.getByTestId("settings-shortcuts") });
	for (const label of ["B buy", "S sell", "1–4 quick-buy presets", "E exits", "⌘K search", "⌘J agent", "⇧⌘K kill switch"]) {
		await expect(row).toContainText(label);
	}

	await page.keyboard.press("?");
	await expect(page.getByTestId("shortcuts-sheet")).toHaveCount(0);

	const trade = `/trade?chain=solana&token=${BONK_MINT}`;
	await page.goto(trade);
	await ready(page);
	await page.keyboard.press("s");
	await expect(page).toHaveURL(/side=sell/, { timeout: 60_000 });
	await expect(page.getByTestId("hold-submit")).toContainText("Hold to sell");
});

test("B, S and 1–4 change the trade controls without placing an order", async ({ page }) => {
	const posted: unknown[] = [];
	await page.route("**/api/v1/paper/orders", async (route) => {
		posted.push(route.request().postDataJSON());
		await route.fulfill({ status: 201, contentType: "application/json", body: "{}" });
	});

	await page.goto(TRADE_URL);
	await ready(page);
	await page.keyboard.press("s");
	await expect(page).toHaveURL(/side=sell/, { timeout: 60_000 });
	await expect(page.getByTestId("hold-submit")).toContainText("Hold to sell");

	await page.keyboard.press("b");
	await expect(page).toHaveURL(/side=buy/, { timeout: 60_000 });
	await expect(page.getByTestId("hold-submit")).toContainText("Hold to buy");

	await page.keyboard.press("3");
	await expect(page).toHaveURL(/[?&]amount=250/, { timeout: 60_000 });

	await page.keyboard.press("1");
	await expect(page).toHaveURL(/[?&]amount=25/, { timeout: 60_000 });

	// Keys alone never reach the order endpoint.
	expect(posted).toHaveLength(0);
	await expect(page.getByTestId("fill-stamp")).toHaveCount(0);
});

test("E moves focus to exits and the modifier keys reach search, agent and kill switch", async ({
	page,
}) => {
	await page.goto(TRADE_URL);
	await ready(page);

	await page.keyboard.press("e");
	await expect(page.getByTestId("exit-stop-input")).toBeFocused();

	await page.locator("body").click({ position: { x: 4, y: 4 } });
	await page.keyboard.press("Meta+K");
	await expect(page.locator('form[role="search"] input[type="search"]')).toBeFocused();

	await page.locator("body").click({ position: { x: 4, y: 4 } });
	await page.keyboard.press("Meta+J");
	await expect(page.getByTestId("shortcuts-notice")).toContainText(
		"The agent panel is not available in this build",
	);

	await page.keyboard.press("Shift+Meta+K");
	await expect(page.getByRole("dialog").getByText(/kill switch/i).first()).toBeVisible();
});

test("shortcuts stay out of text fields", async ({ page }) => {
	await page.goto(`${TRADE_URL}&side=sell`);
	await ready(page);
	const search = page.locator('form[role="search"] input[type="search"]');
	await search.fill("sol");
	await page.keyboard.press("b");
	await page.keyboard.press("3");
	await page.keyboard.press("?");
	await expect(search).toHaveValue("solb3?");
	await expect(page.getByTestId("shortcuts-sheet")).toHaveCount(0);
	await expect(page).toHaveURL(/side=sell/, { timeout: 10_000 });
	await expect(page.getByTestId("hold-submit")).toContainText("Hold to sell");
});
