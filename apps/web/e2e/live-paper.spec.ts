// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// Live PAPER end-to-end. This spec is deliberately excluded from the fixture suite and
// run by `tools/verify.sh --live` against a disposable PAPER stack. It fails on a
// placeholder route, a dead navigation item or a paper flow that cannot complete.

const BASE_URL = process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000";
const CHAIN = process.env.EZCHAIN_LIVE_E2E_CHAIN ?? "base";
const TOKEN = process.env.EZCHAIN_LIVE_E2E_TOKEN ?? "0x4200000000000000000000000000000000000006";
const SYMBOL = process.env.EZCHAIN_LIVE_E2E_SYMBOL ?? "WETH";


// The menu the shell ships. Explicit so a removed page fails here even when the
// sidebar is changed at the same time.
const MENU = [
	"/",
	"/markets",
	"/trade",
	"/watchlist",
	"/portfolio",
	"/wallets",
	"/exits",
	"/automate",
	"/settings",
];

test("every navigation route is a real surface", async ({ page }) => {
	await page.goto("/");
	const routes = await page
		.locator('nav.sidebar a[href^="/"]')
		.evaluateAll((links) => [...new Set(links.map((link) => link.getAttribute("href") ?? ""))]);
	expect([...routes].sort(), "sidebar menu").toEqual([...MENU].sort());

	for (const route of routes) {
		const response = await page.goto(route);
		expect(response?.status(), `${route} status`).toBeLessThan(400);
		await expect(page.locator("main h1").first(), `${route} has an h1`).toBeVisible();
		const body = (await page.locator("body").innerText()).toLowerCase();
		for (const forbidden of [
			"not implemented yet",
			"this route is part of the wireframe",
			"nothing is pretending to work here",
		]) {
			expect(body, `${route} must not contain "${forbidden}"`).not.toContain(forbidden);
		}
		expect(body, `${route} must not expose NaN`).not.toMatch(/\bnan\b/);
		expect(body, `${route} must not expose undefined`).not.toMatch(/\bundefined\b/);
	}
});

test("live markets and token page render API data in live web mode", async ({ page }) => {
	await page.goto(`/markets?chain=${encodeURIComponent(CHAIN)}`);
	await expect(page.getByRole("heading", { name: "Markets", level: 1 })).toBeVisible();
	await expect(page.getByText("Fixture preview")).toHaveCount(0);

	await page.goto(`/tokens/${CHAIN}/${TOKEN}`);
	await expect(page.locator("main h1").first()).toBeVisible();
	// The web is in live mode, not reading its own fixtures. Market reads behind this
	// disposable check are the API's fixture source, so a per-panel FIXTURE badge is
	// the API's honest source label, not a web fallback; with no network in the check
	// this proves API rendering in live web mode, not real-network market data.
	await expect(page.locator("html")).toHaveAttribute("data-mode", "live");
	await expect(page.locator(".fixture-banner")).toHaveCount(0);
	await expect(page.locator("#quote")).toBeVisible();
});

test("paper buy and sell complete through the UI", async ({ page }) => {
	await page.goto(`/tokens/${CHAIN}/${TOKEN}`);
	const ticket = page.locator("#ticket");
	const amount = ticket.getByLabel("Paper amount in USD");
	await expect(amount).toBeVisible();
	await amount.fill("1");
	await ticket.getByRole("button", { name: "Preview quote" }).click();

	const confirm = ticket.getByRole("button", { name: "Confirm paper order" });
	await expect(confirm).toBeEnabled({ timeout: 30_000 });
	await confirm.click();

	await expect(page.getByText("PAPER FILL")).toBeVisible({ timeout: 30_000 });
	await expect(page.locator("#ticket")).toContainText(SYMBOL);

	// The position is server-derived; the UI must show it without recomputing PnL.
	// /positions is a redirect now: the positions live on the Portfolio default tab.
	await page.goto("/portfolio");
	await expect(page.getByRole("heading", { name: "Portfolio", level: 1 })).toBeVisible();
	await expect(page.locator("main")).toContainText(SYMBOL);

	// Reconciliation is a first-class read, not a hidden script: the release check
	// fails when the journal, fills and orders disagree after either side trades.
	const expectReconciled = async (when: string) => {
		const reconciliation = await page.request.get(`${BASE_URL}/api/v1/paper/reconciliation`);
		expect(reconciliation.status(), when).toBe(200);
		const reconciled = await reconciliation.json();
		expect(
			reconciled.ok,
			`${when}: ${JSON.stringify(reconciled.checks?.filter((c: { ok: boolean }) => !c.ok))}`,
		).toBe(true);
	};
	await expectReconciled("reconciliation after the buy");

	// Sell half of the $1 position. A sell larger than the position has no quote any
	// more, so the ticket refuses it before confirm; the server still owns sizing.
	await page.goto(`/tokens/${CHAIN}/${TOKEN}?side=sell&amount=0.5`);
	const sellTicket = page.locator("#ticket");
	await expect(sellTicket.getByRole("button", { name: "Confirm paper order" })).toBeEnabled({
		timeout: 30_000,
	});
	await sellTicket.getByRole("button", { name: "Confirm paper order" }).click();
	await expect(page.getByText("PAPER FILL")).toBeVisible({ timeout: 30_000 });

	// A sell is a paper order like the buy: the gate only passes when it reconciles.
	await expectReconciled("reconciliation after the sell");
});

test("live graph catalogue and builder load from the API", async ({ page, request }) => {
	const catalogue = await request.get(`${BASE_URL}/api/v1/graph/catalogue`);
	expect(catalogue.status()).toBe(200);
	const body = await catalogue.json();
	expect(body.schema).toBe("ezchain.graph/1");
	expect(Array.isArray(body.node_types)).toBe(true);
	expect(body.node_types.length).toBeGreaterThan(10);

	await page.goto("/strategies/builder");
	await expect(page.getByRole("heading", { name: "Visual strategy builder", level: 1 })).toBeVisible();
	await expect(page.getByText("Loading the catalogue…")).toHaveCount(0, { timeout: 30_000 });
	await expect(page.getByText("Every tick").first()).toBeVisible();
	await expect(page.getByText("EMA").first()).toBeVisible();
});
