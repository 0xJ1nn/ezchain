// SPDX-License-Identifier: AGPL-3.0-or-later
import { createServer, type Server } from "node:http";
import type { Page } from "@playwright/test";
import { LiveOrderError, provesNothingSent } from "../lib/live-book";
import { PROXY_TEST_API_URL } from "./proxy-env";
import { expect, test } from "./test";

// The live screens are server reads, so most cases run in the @live pass against a
// stand-in API. No case signs or sends anything: the stand-in answers like the real one.
const live = process.env.EZCHAIN_WEB_MODE === "live";
const apiPort = Number(new URL(process.env.EZCHAIN_API_URL ?? PROXY_TEST_API_URL).port || 80);
const TOKEN = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const TRADE = `/trade?chain=solana&token=${TOKEN}&amount=25`;
const NOW = "2026-12-23T04:00:00+00:00";
const SHOTS = process.env.EZCHAIN_LIVE_SHOTS;

test("a lost answer never reads as proof that nothing was sent", () => {
	expect(provesNothingSent(new LiveOrderError("RISK_ACK_REQUIRED", "", 409))).toBe(true);
	expect(provesNothingSent(new LiveOrderError("GATE_NOT_MET", "", 503))).toBe(true);
	expect(provesNothingSent(new LiveOrderError("UPSTREAM_UNREACHABLE", "", 502))).toBe(false);
	expect(provesNothingSent(new LiveOrderError("HTTP_500", "", 500))).toBe(false);
	expect(provesNothingSent(new LiveOrderError("IDEMPOTENCY_CONFLICT", "", 409))).toBe(false);
	expect(provesNothingSent(new TypeError("fetch failed"))).toBe(false);
});

test("the live view says it has no live account instead of showing paper numbers", async ({ page }) => {
	test.skip(live, "the fixture pass");
	await page.goto("/portfolio");
	const books = page.getByTestId("book-switch");
	await expect(books.getByRole("link", { name: "Paper" })).toHaveAttribute("aria-current", "page");
	await books.getByRole("link", { name: "Live" }).click();
	await expect(page).toHaveURL(/book=live/);
	const main = page.locator("#main");
	await expect(main).toContainText("Live account unavailable");
	await expect(main.getByTestId("valued-cell")).toHaveCount(0);
	await expect(main).not.toContainText("$");
});

test.describe("the live screens", () => {
	test.describe.configure({ mode: "serial" });
	test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the pages read the stand-in API");

	let api: Server | null = null;
	let opened = true;
	let pinSet = false;
	let answer: "filled" | "lost" = "filled";
	let settled = false;
	const orders: { body: Record<string, unknown>; pin: unknown }[] = [];

	const position = {
		chain: "solana",
		token_address: TOKEN,
		symbol: "BONK",
		quantity: "50",
		avg_cost_usd: "0.50",
		mark_usd: "0.60",
		market_value_usd: "30.00",
		unrealized_usd: "5.00",
		realized_usd: "0",
		source: { name: "dexscreener", observed_at: NOW },
		mark_status: "fresh",
		mark_age_seconds: 4,
		mode: "live",
	};
	const checks = [
		{ id: "live_executor", label: "Live executor", ok: true, detail: "shipped", reason_code: null },
	];

	function reply(method: string, path: string, body: Record<string, unknown>, pin: unknown): [number, unknown] {
		const source = { name: "dexscreener", observed_at: new Date().toISOString() };
		if (path === "/healthz") return [200, { status: "ok", mode: { execution: "live", live_available: true } }];
		if (path === "/api/v1/live/account") {
			const unknown = { cash_usd: null, equity_usd: null, realized_usd: null, unrealized_usd: null };
			return [
				200,
				opened
					? {
							mode: "live",
							opened,
							as_of: new Date().toISOString(),
							cash_usd: "70.00",
							equity_usd: "100.00",
							realized_usd: "0",
							unrealized_usd: "5.00",
							complete: true,
							positions: [position],
						}
					: { mode: "live", opened, as_of: NOW, ...unknown, complete: false, positions: [] },
			];
		}
		if (path === "/api/v1/vault/signer") {
			return [
				200,
				{
					configured: true,
					reachable: true,
					unlocked: false,
					handle_id: "wallet-1",
					address: "9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin",
					fingerprint: "ab12cd34",
					scopes: [
						{
							owner: "user-1",
							chain: "solana",
							token_allowlist: [TOKEN],
							max_per_trade_usd: "5",
							max_per_day_usd: "10",
							expires_at: "2026-12-24T04:00:00+00:00",
						},
					],
					reason: "VAULT_LOCKED",
				},
			];
		}
		if (path === "/api/v1/vault/live-readiness") {
			return [200, { mode: "paper", ready: true, failed_check: null, checks, limits: {} }];
		}
		if (path === `/api/v1/tokens/solana/${TOKEN}`) {
			return [
				200,
				{
					chain: "solana",
					address: TOKEN,
					symbol: "BONK",
					name: "Bonk",
					price_usd: "0.60",
					liquidity_usd: "1000000",
					volume_24h_usd: "500000",
					price_change_m5: null,
					price_change_h1: null,
					price_change_h6: null,
					price_change_h24: null,
					pairs: [],
					safety: {},
					safety_report: { status: "unknown", checks: [], reasons: [] },
					source,
					stale: false,
				},
			];
		}
		if (path === "/api/v1/quotes") {
			return [
				200,
				{
					chain: "solana",
					token_in: "usd",
					token_out: TOKEN,
					side: "buy",
					amount_in: "25",
					amount_out: "41.6",
					price: "0.60",
					price_impact_pct: null,
					fee_usd: "0",
					kind: "paper_mark",
					route: null,
					source,
				},
			];
		}
		if (path === "/api/v1/live/quote" && method === "POST") {
			return [
				200,
				{
					side: body.side,
					amount_in: "25",
					amount_out: "41.6",
					min_amount_out: "41.2",
					price_usd: "0.60",
					network_fee_usd: "0.002",
					max_priority_fee_lamports: 100000,
					confirm_token: "confirm-token-for-this-trade",
					expires_at: new Date(Date.now() + 120_000).toISOString(),
					warnings: [{ code: "SAFETY_UNVERIFIED", message: "The token's safety could not be checked." }],
				},
			];
		}
		if (path === "/api/v1/live/orders" && method === "POST") {
			orders.push({ body, pin });
			if (pinSet && pin !== "4321") {
				return [403, { detail: { code: "PERMISSION_PIN_REQUIRED", message: "this action needs the PIN" } }];
			}
			if (answer === "lost") return [500, { detail: "boom" }];
			return [
				200,
				{ order_id: `order:${body.idempotency_key}`, mode: "live", status: "filled", transaction_hash: "sig-1", reason: null },
			];
		}
		if (path.startsWith("/api/v1/live/executions/")) {
			const id = decodeURIComponent(path.split("/").pop() ?? "");
			return [
				200,
				{ order_id: id, mode: "live", status: settled ? "filled" : "unknown", transaction_hash: settled ? "sig-2" : null, reason: null },
			];
		}
		return [404, { detail: { code: "NOT_FOUND", message: "no mock route" } }];
	}

	test.beforeAll(async () => {
		api = createServer(async (request, response) => {
			const chunks: Buffer[] = [];
			for await (const chunk of request) chunks.push(Buffer.from(chunk));
			const raw = Buffer.concat(chunks).toString("utf8");
			const url = new URL(request.url ?? "/", "http://127.0.0.1");
			const [status, body] = reply(
				request.method ?? "GET",
				url.pathname,
				raw ? JSON.parse(raw) : {},
				request.headers["x-ezchain-pin"],
			);
			response.writeHead(status, { "content-type": "application/json" });
			response.end(JSON.stringify(body));
		});
		await new Promise<void>((resolve, reject) => {
			api?.once("error", reject);
			api?.listen(apiPort, "127.0.0.1", resolve);
		});
	});

	test.beforeEach(() => {
		opened = true;
		pinSet = false;
		answer = "filled";
		settled = false;
		orders.length = 0;
	});

	test.afterAll(async () => {
		await new Promise<void>((resolve) => (api ? api.close(() => resolve()) : resolve()));
	});

	async function shot(page: Page, name: string) {
		if (SHOTS) await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true });
	}

	async function priced(page: Page) {
		await page.goto(TRADE);
		await page.getByTestId("live-quote").click();
		await expect(page.getByTestId("live-confirm")).toBeVisible();
	}

	async function hold(page: Page, testId: string) {
		await page.getByTestId(testId).focus();
		await page.keyboard.down("Space");
	}

	for (const path of ["/portfolio", "/"]) {
		test(`${path} shows the live account alone and labels every number live`, { tag: "@live" }, async ({ page }) => {
			await page.goto(`${path}?book=live`);
			const book = page.getByTestId("live-book");
			await expect(book).toContainText("$100.00");
			await expect(book).toContainText("BONK");
			const labels = book.getByTestId("value-provenance");
			await expect(labels).toHaveCount(5);
			for (const label of await labels.all()) await expect(label).toHaveAttribute("data-mode", "live");
			await expect(page.locator("#main")).not.toContainText(/paper ledger|paper USD|paper execution|no keys/i);
			// Every label stays inside its own cell.
			const overflow = await book.getByTestId("valued-cell").evaluateAll((cells) =>
				cells.filter((cell) => cell.scrollWidth > cell.clientWidth + 1).length,
			);
			expect(overflow).toBe(0);
			await shot(page, path === "/" ? "home-live" : "portfolio-live");
		});
	}

	test("a live account that never opened is unknown, not zero", { tag: "@live" }, async ({ page }) => {
		opened = false;
		await page.goto("/portfolio?book=live");
		await expect(page.getByTestId("live-book-closed")).toContainText("There is no live account yet");
		await expect(page.locator("#main")).not.toContainText("$0");
		await shot(page, "portfolio-live-closed");
	});

	test("Home keeps calling the paper account paper while live is on", { tag: "@live" }, async ({ page }) => {
		await page.goto("/");
		const summary = page.getByRole("region", { name: "Portfolio summary" });
		await expect(summary).toContainText(/Paper · cash/);
		await expect(page.getByTestId("book-switch")).toBeVisible();
	});

	test("trading settings show the signer's public facts and ask about the wallet once", { tag: "@live" }, async ({ page }) => {
		await page.goto("/settings/trading");
		const signer = page.getByTestId("signer-panel");
		await expect(signer).toContainText("9xQeWvG816bUx9EPjHmaT23yvVM2ZWbrrpZb9PusVFin");
		await expect(signer).toContainText("VAULT_LOCKED");
		await expect(page.getByTestId("signer-scope")).toContainText("up to $5.00 a trade, $10.00 a day");
		await expect(page.locator("#main input[type='password']")).toHaveCount(0);

		const notice = page.getByTestId("wallet-notice");
		await expect(notice).toContainText("never your main one");
		await page.getByRole("checkbox", { name: /risk notice/ }).check();
		await expect(page.getByTestId("hold-live")).toBeDisabled();
		await shot(page, "settings-signer");
		await notice.getByRole("button", { name: "I use a separate wallet" }).click();
		await expect(page.getByTestId("hold-live")).toBeEnabled();
		await page.reload();
		await expect(page.getByTestId("signer-panel")).toBeVisible();
		await expect(notice).toHaveCount(0);
	});

	test("the live ticket sends one confirmed order for exactly what it showed", { tag: "@live" }, async ({ page }) => {
		await priced(page);
		await expect(page.getByTestId("trade-ticket")).toHaveCount(0);
		const confirm = page.getByTestId("live-confirm");
		for (const text of ["You get at least", "41.2 BONK", "Network fee", "Priority fee, at most"]) {
			await expect(confirm).toContainText(text);
		}
		// Holding the button accepts this, so it is on screen before the hold.
		await expect(confirm.getByTestId("live-warning")).toHaveText("The token's safety could not be checked.");
		expect(orders).toHaveLength(0);
		await shot(page, "ticket-confirm");
		await hold(page, "hold-live-order");
		await expect(page.getByTestId("live-result")).toHaveAttribute("data-status", "filled");
		await page.keyboard.up("Space");
		expect(orders).toHaveLength(1);
		expect(orders[0].body).toMatchObject({
			chain: "solana",
			token_address: TOKEN,
			side: "buy",
			amount_usd: "25",
			confirm_token: "confirm-token-for-this-trade",
		});
		await shot(page, "ticket-filled");
	});

	test("a short press sends nothing", { tag: "@live" }, async ({ page }) => {
		await priced(page);
		await hold(page, "hold-live-order");
		await page.keyboard.up("Space");
		await page.waitForTimeout(1_000);
		expect(orders).toHaveLength(0);
	});

	test("a PIN is asked for and sent as a header, never in the body", { tag: "@live" }, async ({ page }) => {
		pinSet = true;
		await priced(page);
		await hold(page, "hold-live-order");
		const dialog = page.getByRole("dialog", { name: "Send this live order?" });
		await expect(dialog).toBeVisible();
		await page.keyboard.up("Space");
		await dialog.getByLabel("Enter your PIN").fill("4321");
		await shot(page, "ticket-pin");
		await dialog.getByRole("button", { name: "Hold to send" }).focus();
		await page.keyboard.down("Space");
		await expect(page.getByTestId("live-result")).toHaveAttribute("data-status", "filled");
		await page.keyboard.up("Space");
		expect(orders.map((order) => order.pin)).toEqual([undefined, "4321"]);
		expect(JSON.stringify(orders.map((order) => order.body))).not.toContain("4321");
		expect(orders[0].body.idempotency_key).toBe(orders[1].body.idempotency_key);
	});

	test("a lost answer blocks a second order until the first one is settled", { tag: "@live" }, async ({ page }) => {
		answer = "lost";
		await priced(page);
		await hold(page, "hold-live-order");
		const result = page.getByTestId("live-result");
		await expect(result).toHaveAttribute("data-status", "unknown");
		await page.keyboard.up("Space");
		await expect(result).toContainText("do not place it again");
		await expect(page.getByTestId("live-quote")).toBeDisabled();
		await shot(page, "ticket-unknown");
		settled = true;
		await result.getByRole("button", { name: "Check now" }).click();
		await expect(result).toHaveAttribute("data-status", "filled");
		expect(orders).toHaveLength(1);
	});
});
