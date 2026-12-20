// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";
import { STRATEGY_CONSENT_VERSION } from "../lib/disclaimer";
import { STRATEGY_CONSENT_KEY } from "../lib/strategy-consent";

const WIF = "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm";

function card(page: import("@playwright/test").Page, name: string) {
	return page.locator("#main article").filter({ hasText: name });
}

async function holdAccept(page: import("@playwright/test").Page, form: import("@playwright/test").Locator) {
	const consent = form.getByRole("alert");
	await expect(consent).toContainText("You run this at your own risk. Test on paper first.");
	// The amber box holds only the sentence; the hold key is a separate button under
	// it, and the board has no Cancel beside it.
	await expect(consent.locator("button")).toHaveCount(0);
	await expect(form.getByRole("button", { name: "Cancel" })).toHaveCount(0);
	const hold = form.getByRole("button", { name: /Hold to accept and create/ });
	// A click is not the consent gesture.
	await hold.click();
	await expect(consent).toBeVisible();
	await hold.focus();
	await page.keyboard.down("Space");
	await page.waitForTimeout(800);
	await page.keyboard.up("Space");
}

test("create -> run -> pause a strategy in fixture mode", async ({ page }) => {
	await page.goto("/strategies");

	await expect(page.getByRole("heading", { name: "Strategies", level: 1 })).toBeVisible();
	await expect(page.locator(".page-actions .badge", { hasText: "FIXTURE" })).toBeVisible();
	await expect(page.getByText("4 total · 3 active · 1 paused")).toBeVisible();
	await expect(page.locator("#main article")).toHaveCount(4);

	const form = page
		.locator("section.panel")
		.filter({ has: page.getByRole("heading", { name: "Create strategy" }) });

	// Chart rules are the default type; momentum is the default chart rule.
	await expect(form.getByRole("button", { name: /Chart rules/ })).toHaveAttribute(
		"aria-pressed",
		"true",
	);
	await expect(form.getByLabel("Chart rule")).toHaveValue("momentum");
	await form.getByLabel("Strategy name").fill("WIF momentum");
	await form.getByLabel("Chain").selectOption("solana");
	await form.getByLabel("Symbol").fill("WIF");
	await form.getByLabel("Token address").fill(WIF);
	await form.getByLabel("Order size (USD)").fill("125");
	await form.getByLabel("Take profit (%)").fill("18");
	await form.getByLabel("Stop loss (%)").fill("7");
	await form.getByLabel("Lookback").fill("2h");
	await form.getByLabel("Entry change (%)").fill("4.5");
	await form.getByLabel("Exit change (%)").fill("-2.5");
	await form.getByLabel("Interval (minutes)").fill("30");
	await form.getByLabel("Max position (USD)").fill("600");
	await form.getByRole("button", { name: "Create strategy" }).click();

	// First use: the consent is held, and nothing is created before it.
	await holdAccept(page, form);

	await expect(page.locator("#main").getByRole("status")).toContainText("Created “WIF momentum”");
	await expect(page.locator("#main").getByRole("status")).toContainText("stays paused until you arm it");
	await expect(page.getByText("5 total · 3 active · 2 paused")).toBeVisible();
	await expect(form.getByText(/Consent recorded/)).toBeVisible();
	const record = await page.evaluate(
		(key) => window.localStorage.getItem(key),
		STRATEGY_CONSENT_KEY,
	);
	const parsed = JSON.parse(record ?? "{}") as { version?: string; acceptedAt?: string };
	expect(parsed.version).toBe(STRATEGY_CONSENT_VERSION);
	expect(parsed.acceptedAt).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/);

	const created = card(page, "WIF momentum");
	await expect(created).toBeVisible();
	await expect(created.locator(".badge", { hasText: "paused" })).toBeVisible();
	await expect(created).toContainText("order $125.00");
	await expect(created).toContainText("lookback 2h");
	await expect(created).toContainText("every 30m");

	// Run-now records an engine decision with its reason and order id.
	await created.getByRole("button", { name: "Run one cycle (manual)" }).click();
	await expect(created).toContainText("paper order accepted");
	await expect(created.locator(".badge", { hasText: "enter" })).toBeVisible();
	await expect(page.getByText("7 runs · newest first")).toBeVisible();

	const log = page
		.locator("section.panel")
		.filter({ has: page.getByRole("heading", { name: "Decision log" }) })
		.locator("table");
	const firstRun = log.locator("tbody tr").first();
	await expect(firstRun).toContainText("WIF momentum");
	await expect(firstRun).toContainText("paper order accepted");
	await expect(firstRun.locator("code")).toContainText("paper-");

	// A created strategy is paused. Resume is the explicit arming action; pause stops
	// the scheduler again, while the owner's manual control stays enabled.
	await created.getByRole("button", { name: "Resume" }).click();
	await expect(page.locator("#main").getByRole("status")).toContainText("WIF momentum is now active");
	await expect(page.getByText("5 total · 4 active · 1 paused")).toBeVisible();
	await created.getByRole("button", { name: "Pause" }).click();
	await expect(page.locator("#main").getByRole("status")).toContainText("WIF momentum is now paused");
	await expect(created.locator(".badge", { hasText: "paused" })).toBeVisible();
	await expect(page.getByText("5 total · 3 active · 2 paused")).toBeVisible();
	const manual = created.getByRole("button", { name: "Run one cycle (manual)" });
	await expect(manual).toBeEnabled();
	await manual.click();
	await expect(page.getByText("8 runs · newest first")).toBeVisible();
	await expect(created.locator(".badge", { hasText: "paused" })).toBeVisible();

	await page.evaluate(() => window.scrollTo(0, 0));
	await page.screenshot({ path: ".shots/strategies-1440.png", fullPage: true });
});

test("all six types are offered and a plugin type asks for its manifest identity", async ({
	page,
}) => {
	await page.goto("/strategies");
	const form = page
		.locator("section.panel")
		.filter({ has: page.getByRole("heading", { name: "Create strategy" }) });

	for (const label of ["Chart rules", "ML model", "AI agent", "Code", "Copy", "DCA"]) {
		await expect(form.getByRole("button", { name: new RegExp(`^${label}`) })).toBeVisible();
	}
	// The board's six tiles carry title and one-line description only: no icons.
	await expect(form.locator('[aria-label="Strategy type"] button svg')).toHaveCount(0);
	// The board sheet puts the type tiles first, above the name/chain fields, in a
	// 480px sheet (the dialog width), so tile text stays on one line.
	const typeBox = await form.locator('[aria-label="Strategy type"]').boundingBox();
	const nameBox = await form.getByLabel("Strategy name").boundingBox();
	const panelBox = await form.boundingBox();
	expect(typeBox && nameBox && typeBox.y < nameBox.y, "type tiles come before the name field").toBe(true);
	expect(panelBox?.width).toBe(480);

	await form.getByRole("button", { name: /ML model/ }).click();
	await expect(form.getByLabel("Plugin id")).toBeVisible();
	await expect(form.getByLabel("Plugin version (optional)")).toBeVisible();
	await expect(form.getByLabel("Config (JSON)")).toBeVisible();

	await form.getByRole("button", { name: /DCA/ }).click();
	await expect(form.getByLabel("Interval (minutes)")).toBeVisible();
	await expect(form.getByLabel("Take profit (%)")).toHaveCount(0);
});

test("DCA kind hides exit-only fields", async ({ page }) => {
	await page.goto("/strategies");
	const form = page
		.locator("section.panel")
		.filter({ has: page.getByRole("heading", { name: "Create strategy" }) });

	await form.getByRole("button", { name: /DCA/ }).click();
	await expect(form.getByLabel("Order size (USD)")).toBeVisible();
	await expect(form.getByLabel("Interval (minutes)")).toBeVisible();
	await expect(form.getByLabel("Max position (USD)")).toBeVisible();
	await expect(form.getByLabel("Take profit (%)")).toHaveCount(0);
	await expect(form.getByLabel("Stop loss (%)")).toHaveCount(0);

	await form.getByRole("button", { name: /Chart rules/ }).click();
	await form.getByLabel("Chart rule").selectOption("momentum");
	await expect(form.getByLabel("Take profit (%)")).toBeVisible();
	await expect(form.getByLabel("Stop loss (%)")).toBeVisible();
	await expect(form.getByLabel("Exit change (%)")).toBeVisible();

	await form.getByLabel("Chart rule").selectOption("dip");
	await expect(form.getByLabel("Take profit (%)")).toBeVisible();
	await expect(form.getByLabel("Stop loss (%)")).toBeVisible();
	await expect(form.getByLabel("Exit change (%)")).toHaveCount(0);
});

test("strategy detail renders params and its run log", async ({ page }) => {
	await page.goto("/strategies/str-bonk-momentum");

	await expect(page.getByRole("heading", { name: "BONK momentum", level: 1 })).toBeVisible();
	await expect(page.locator(".page-actions .badge", { hasText: "active" })).toBeVisible();
	await expect(page.locator(".page-actions .badge", { hasText: "PAPER" })).toBeVisible();
	await expect(page.getByText("momentum:lookback +6.4%")).toBeVisible();

	const paramsTable = page.locator("table").filter({ hasText: "Order size (USD)" });
	await expect(paramsTable).toContainText("$100.00");
	await expect(paramsTable).toContainText("$500.00");
	await expect(paramsTable).toContainText("1h");

	const runsTable = page
		.locator("section.panel")
		.filter({ has: page.getByRole("heading", { name: "Runs" }) })
		.locator("table");
	await expect(runsTable.locator("tbody tr")).toHaveCount(2);
	await expect(runsTable).toContainText("paper-ord-1041");

	await page.screenshot({ path: ".shots/strategy-detail-1440.png", fullPage: true });
});

test("delete is a two-step confirmed action", async ({ page }) => {
	await page.goto("/strategies");
	const target = card(page, "BONK range");
	await expect(target).toBeVisible();

	await target.getByRole("button", { name: "Delete" }).click();
	await expect(target.getByRole("button", { name: "Confirm delete" })).toBeVisible();
	await target.getByRole("button", { name: "Confirm delete" }).click();

	await expect(page.locator("#main").getByRole("status")).toContainText("Deleted BONK range");
	await expect(card(page, "BONK range")).toHaveCount(0);
	await expect(page.getByText("3 total · 2 active · 1 paused")).toBeVisible();
});

test("unknown strategy ids return 404", async ({ page }) => {
	const response = await page.goto("/strategies/nope");
	expect(response?.status()).toBe(404);
	await expect(page.getByRole("heading", { name: "Not found", level: 1 })).toBeVisible();
});

test("strategies page has no external requests", async ({ page }) => {
	const external: string[] = [];
	page.on("request", (request) => {
		const url = new URL(request.url());
		if (url.protocol === "http:" || url.protocol === "https:") {
			if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") {
				external.push(request.url());
			}
		}
	});
	await page.goto("/strategies");
	await expect(page.locator("#main article")).toHaveCount(4);
	expect(external, `unexpected external requests: ${external.join(", ")}`).toEqual([]);
});

test("strategies page screenshot at mobile width", async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto("/strategies");
	await expect(page.getByRole("navigation", { name: "Primary mobile navigation" })).toBeVisible();
	const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
	expect(scrollWidth, "page must not scroll sideways on a 390px viewport").toBeLessThanOrEqual(
		390,
	);
	await page.screenshot({ path: ".shots/strategies-390.png", fullPage: true });
});
