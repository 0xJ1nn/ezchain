// SPDX-License-Identifier: AGPL-3.0-or-later
import { createServer, type Server } from "node:http";
import { expect, test } from "./test";
import { PROXY_TEST_API_URL } from "./proxy-env";

// The card is opened from a real row, never from a preview: every case drives the
// button on a surface and reads the dialog it produces.
const live = process.env.EZCHAIN_WEB_MODE === "live";
const apiPort = Number(new URL(process.env.EZCHAIN_API_URL ?? PROXY_TEST_API_URL).port || 80);

const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

async function openTileCard(page: import("@playwright/test").Page) {
	await page.goto("/portfolio");
	const tile = page.locator('[data-view="tile"] [data-position]').first();
	await expect(tile).toBeVisible();
	await tile.getByRole("button", { name: /Share a P&L card/ }).click();
	const dialog = page.getByRole("dialog", { name: "Share P&L" });
	await expect(dialog).toBeVisible();
	return dialog;
}

test("every position tile opens a PAPER card with no address, balance or wallet label", async ({
	page,
}) => {
	await page.goto("/portfolio");
	const tiles = page.locator('[data-view="tile"] [data-position]');
	// Every tile carries exactly one entry point.
	const count = await tiles.count();
	expect(count).toBeGreaterThan(0);
	for (let i = 0; i < count; i++) {
		await expect(tiles.nth(i).getByRole("button", { name: /Share a P&L card/ })).toHaveCount(1);
	}

	const dialog = await openTileCard(page);
	const card = dialog.getByTestId("pnl-card");
	await expect(card.getByText("PAPER", { exact: true })).toBeVisible();
	// The board's two lines: the server's return percent big, the dollars under it,
	// and the display name over symbol · capitalised chain.
	await expect(card).toContainText("+44.1%");
	await expect(card).toContainText("+$19.22");
	await expect(card).toContainText("Bonk");
	await expect(card).toContainText("BONK · Solana");
	const text = await card.innerText();
	// No address of either shape, and no balance or wallet label, reaches the card.
	expect(text).not.toMatch(/0x[0-9a-fA-F]{6,}/);
	expect(text).not.toMatch(/[1-9A-HJ-NP-Za-km-z]{32,}/);
	expect(text.toLowerCase()).not.toContain("wallet");
	expect(text.toLowerCase()).not.toContain("balance");
	// The share card is the board's: 340 px wide with its 22 px radius. The dialog
	// rises with a scale entrance, so poll until the settled width is exact.
	await expect
		.poll(async () => (await card.locator("article").boundingBox())?.width)
		.toBe(340);
	expect(await card.locator("article").evaluate((el) => getComputedStyle(el).borderRadius)).toBe(
		"22px",
	);
});

test("the card copies to the clipboard as a real PNG", async ({ page, context }) => {
	await context.grantPermissions(["clipboard-read", "clipboard-write"]);
	const dialog = await openTileCard(page);
	await dialog.getByRole("button", { name: "Copy image" }).click();
	await expect(dialog.getByRole("status")).toHaveText("Image copied");
	const png = await page.evaluate(async () => {
		const items = await navigator.clipboard.read();
		for (const item of items) {
			if (!item.types.includes("image/png")) continue;
			const blob = await item.getType("image/png");
			const bytes = new Uint8Array(await blob.arrayBuffer());
			return { length: bytes.length, signature: Array.from(bytes.slice(0, 8)) };
		}
		return null;
	});
	expect(png).not.toBeNull();
	expect(png!.signature).toEqual(PNG_SIGNATURE);
	expect(png!.length).toBeGreaterThan(1024);
});

test("a browser that cannot copy an image says so instead of pretending", async ({ page }) => {
	const dialog = await openTileCard(page);
	await page.evaluate(() => {
		Object.defineProperty(navigator, "clipboard", {
			configurable: true,
			value: { write: async () => Promise.reject(new Error("denied by test")) },
		});
	});
	await dialog.getByRole("button", { name: "Copy image" }).click();
	await expect(dialog.getByRole("status")).toContainText("Could not copy the image: denied by test");
});

// Closed trades are the realized token rows on /performance. That read has no fixture,
// so this case runs under EZCHAIN_WEB_MODE=live against a stub API, like the
// dashboard's live cases; the default fixture gate skips it.
test.describe("a closed trade opens its card", () => {
	let api: Server | null = null;

	test.beforeAll(async () => {
		if (!live) return;
		api = createServer((request, response) => {
			const url = new URL(request.url ?? "/", "http://127.0.0.1");
			response.setHeader("content-type", "application/json");
			if (url.pathname === "/healthz") {
				response.end(
					JSON.stringify({
						status: "ok",
						mode: { execution: "paper", live_available: false, live_blocked_reason: "paper" },
					}),
				);
				return;
			}
			if (url.pathname === "/api/v1/paper/performance") {
				response.end(
					JSON.stringify({
						mode: "paper",
						as_of: "2026-12-07T02:35:40+00:00",
						cash_usd: "1000",
						equity_usd: "1000",
						realized_usd: "10",
						unrealized_usd: "0",
						fees_usd: "0",
						trades: 2,
						wins: 1,
						losses: 1,
						win_rate_pct: "50",
						open_positions: 0,
						by_token: [
							{
								chain: "solana",
								token_address: "So11111111111111111111111111111111111111112",
								symbol: "SOL",
								realized_usd: "42.5",
								unrealized_usd: null,
								fees_usd: "0.5",
								trades: 2,
								quantity: "0",
								avg_cost_usd: null,
								mark_usd: null,
								market_value_usd: null,
							},
						],
						daily_realized: [],
						window: "all",
						source: "ledger",
					}),
				);
				return;
			}
			response.statusCode = 404;
			response.end(JSON.stringify({ detail: { code: "NOT_FOUND", message: "no mock route" } }));
		});
		await new Promise<void>((resolve, reject) => {
			api?.once("error", reject);
			api?.listen(apiPort, "127.0.0.1", resolve);
		});
	});

	test.afterAll(async () => {
		if (!api) return;
		await new Promise<void>((resolve) => api?.close(() => resolve()));
	});

	test("the realized row opens the card", { tag: "@live" }, async ({ page }) => {
		test.skip(!live, "needs EZCHAIN_WEB_MODE=live so /performance performs the read");
		await page.goto("/performance");
		const row = page.locator("table tbody tr").filter({ hasText: "SOL" }).first();
		await row.getByRole("button", { name: /Share a P&L card/ }).click();
		const dialog = page.getByRole("dialog", { name: "Share P&L" });
		await expect(dialog).toBeVisible();
		const card = dialog.getByTestId("pnl-card");
		await expect(card.getByText("PAPER", { exact: true })).toBeVisible();
		await expect(card).toContainText("+$42.50");
		// The token address is on the row, never on the card.
		expect(await card.innerText()).not.toContain("So1111");
	});
});
