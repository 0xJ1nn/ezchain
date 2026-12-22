// SPDX-License-Identifier: AGPL-3.0-or-later
import { createServer, type Server } from "node:http";
import { fixtureQuote, fixtureToken, fixtureTokenCandles, fixtureTokenMetadata } from "../lib/live-fixtures";
import { PROXY_TEST_API_URL } from "./proxy-env";
import { expect, test } from "./test";

// A choice finding is a warning, not a refusal: it sits above the hold with the
// server's reason code and message, and the one 650 ms hold passes it. The preview is
// read-only; the order itself still goes through the same paper endpoint.

// The preview is a server read, so this runs when the gate starts the web server with
// EZCHAIN_WEB_MODE=live; fixture mode has no preview to show.
const live = process.env.EZCHAIN_WEB_MODE === "live";
test.skip(!live, "the trade-policy preview is a server read; it runs under EZCHAIN_WEB_MODE=live");

// In live mode the trade page reads the token on the server, so a stand-in API answers
// the page's reads with the app's own sample data. The browser's preview and order
// requests are routed per test below.
const apiPort = Number(new URL(process.env.EZCHAIN_API_URL ?? PROXY_TEST_API_URL).port || 80);
let api: Server | null = null;
/** Answer an empty candle series, as the API does for a token minutes old. */
let noCandles = false;

test.beforeEach(() => {
	noCandles = false;
});

test.beforeAll(async () => {
	if (!live) return;
	api = createServer((request, response) => {
		const url = new URL(request.url ?? "/", "http://127.0.0.1");
		response.setHeader("content-type", "application/json");
		const token = url.pathname.match(/^\/api(?:\/v1)?\/tokens\/([^/]+)\/([^/]+)(?:\/(metadata|candles))?$/);
		if (token) {
			const [, chain, address, part] = token;
			const body =
				part === "metadata"
					? fixtureTokenMetadata(chain, address)
					: part === "candles"
						? {
								...fixtureTokenCandles(chain, address, url.searchParams.get("timeframe") ?? "5m"),
								...(noCandles ? { candles: [], reason: "CANDLES_EMPTY" } : {}),
							}
						: fixtureToken(chain, address);
			response.end(JSON.stringify(body));
			return;
		}
		if (url.pathname === "/api/v1/quotes") {
			const side = url.searchParams.get("side") === "sell" ? "sell" : "buy";
			response.end(
				JSON.stringify(
					fixtureQuote({
						chain: url.searchParams.get("chain") ?? "",
						token: url.searchParams.get("token") ?? "",
						side,
						amountUsd: url.searchParams.get("amount_usd") ?? "100",
					}),
				),
			);
			return;
		}
		response.statusCode = 404;
		response.end(JSON.stringify({ detail: { code: "NOT_FOUND", message: "no stand-in route" } }));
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

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const TRADE_URL = `/trade?chain=solana&token=${BONK_MINT}`;

const PREVIEW = {
	allowed: true,
	profile: "mid",
	size_mode: "usd",
	size_value: "100",
	amount_usd: "100",
	equity_usd: "10000",
	limits: {
		min_order_usd: "1",
		max_order_usd: "5000",
		max_order_pct_of_equity: "0.25",
		per_token_cap_usd: "2000",
		max_slippage_bps: 300,
	},
	percent_cap_usd: "2500",
	effective_max_usd: "2000",
	reasons: [],
	warnings: [
		{
			code: "POSITION_LIMIT",
			message: "Position size would exceed the configured limit.",
			detail: { limit_usd: "2000", proposed_usd: "2100" },
		},
	],
};

function filledOrder(id: string) {
	return {
		id,
		chain: "solana",
		token_address: BONK_MINT,
		side: "buy",
		amount_usd: "100",
		status: "filled",
		reason: null,
		quote_kind: "paper_mark",
		created_at: "2026-12-07T10:00:00Z",
		filled_at: "2026-12-07T10:00:01Z",
	};
}

test("the ticket shows the server's warnings above the hold and one hold passes them", { tag: "@live" }, async ({
	page,
}) => {
	const posted: Record<string, unknown>[] = [];
	let previews = 0;
	await page.route("**/api/v1/trade-policy/preview*", async (route) => {
		previews += 1;
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify(PREVIEW),
		});
	});
	await page.route("**/api/v1/paper/orders", async (route) => {
		posted.push(route.request().postDataJSON() as Record<string, unknown>);
		await route.fulfill({
			status: 201,
			contentType: "application/json",
			body: JSON.stringify(filledOrder("ord_warn_1")),
		});
	});

	await page.goto(TRADE_URL);
	const ticket = page.getByTestId("trade-ticket");
	const warnings = ticket.getByTestId("ticket-warnings");
	await expect(warnings).toContainText("POSITION_LIMIT");
	await expect(warnings).toContainText("Position size would exceed the configured limit.");

	// The warning is where the person acts: above the hold key, not in a toast.
	const warningBox = (await warnings.boundingBox())!;
	const holdBox = (await ticket.getByTestId("hold-submit").boundingBox())!;
	expect(warningBox.y + warningBox.height).toBeLessThanOrEqual(holdBox.y);

	// A warning asks for nothing beyond the normal hold: no dialog, no second key.
	await expect(page.getByRole("dialog")).toHaveCount(0);
	const hold = ticket.getByTestId("hold-submit");
	await hold.scrollIntoViewIfNeeded();
	await hold.focus();
	await page.keyboard.down("Enter");
	await expect(page.getByTestId("fill-stamp")).toContainText("ord_warn_1", { timeout: 3000 });
	await page.keyboard.up("Enter");

	expect(posted).toHaveLength(1);
	expect(posted[0]).toMatchObject({ side: "buy", amount_usd: "100" });
	expect(previews).toBeGreaterThan(0);
});

test("a hold on a typed but unchecked size commits and re-checks instead of sending", { tag: "@live" }, async ({
	page,
}) => {
	const posted: Record<string, unknown>[] = [];
	const previewAmounts: string[] = [];
	await page.route("**/api/v1/trade-policy/preview*", async (route) => {
		const amount = new URL(route.request().url()).searchParams.get("amount_usd") ?? "";
		previewAmounts.push(amount);
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				...PREVIEW,
				amount_usd: amount,
				size_value: amount,
				warnings: [
					{
						code: "POSITION_LIMIT",
						message: `Checked ${amount}.`,
						detail: null,
					},
				],
			}),
		});
	});
	await page.route("**/api/v1/paper/orders", async (route) => {
		posted.push(route.request().postDataJSON() as Record<string, unknown>);
		await route.fulfill({
			status: 201,
			contentType: "application/json",
			body: JSON.stringify(filledOrder("ord_warn_2")),
		});
	});

	await page.goto(TRADE_URL);
	const ticket = page.getByTestId("trade-ticket");
	await expect(ticket.getByTestId("ticket-warnings")).toContainText("Checked 100.");

	// Type a new size and hold without pressing Enter: the pointer hold does not
	// blur the field, so nothing has committed or been checked yet.
	await ticket.getByTestId("ticket-amount").fill("5000");
	await expect(ticket.getByTestId("ticket-warnings")).toHaveCount(0);
	const hold = ticket.getByTestId("hold-submit");
	await hold.scrollIntoViewIfNeeded();
	const box = (await hold.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	// Hold while polling, not for a fixed wait: on a loaded machine the 650 ms
	// timer can fire after a fixed wait has already released the pointer.
	await page.mouse.down();
	await expect(ticket.getByTestId("ticket-warnings")).toContainText("Checked 5000.", {
		timeout: 30000,
	});
	await page.mouse.up();

	// The hold sent nothing: it committed 5000 and the server re-checked that size.
	expect(posted).toHaveLength(0);
	expect(previewAmounts).toContain("5000.00");

	// A second hold now sends exactly the checked size. The re-checked warnings
	// render above the key and push it down, so press at its fresh position.
	await hold.scrollIntoViewIfNeeded();
	const box2 = (await hold.boundingBox())!;
	await page.mouse.move(box2.x + box2.width / 2, box2.y + box2.height / 2);
	await page.mouse.down();
	await expect.poll(() => posted.length, { timeout: 30000 }).toBe(1);
	await page.mouse.up();
	expect(posted[0]).toMatchObject({ side: "buy", amount_usd: "5000.00" });
});

test("a token without closed candles keeps its ticket and exits beside the empty chart", { tag: "@live" }, async ({
	page,
}) => {
	noCandles = true;
	const posted: Record<string, unknown>[] = [];
	await page.route("**/api/v1/trade-policy/preview*", async (route) => {
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({ ...PREVIEW, warnings: [] }),
		});
	});
	await page.route("**/api/v1/paper/orders", async (route) => {
		posted.push(route.request().postDataJSON() as Record<string, unknown>);
		await route.fulfill({
			status: 201,
			contentType: "application/json",
			body: JSON.stringify(filledOrder("ord_no_candles")),
		});
	});

	await page.goto(TRADE_URL);
	const empty = page.getByRole("status", { name: "No candle series" });
	await expect(empty).toContainText("CANDLES_EMPTY");
	await expect(page.getByTestId("trade-ticket")).toBeVisible();
	await expect(page.getByRole("heading", { name: "Exits" }).first()).toBeVisible();

	// The order is priced from the quote, so the hold still sends it once.
	const hold = page.getByTestId("hold-submit");
	await hold.scrollIntoViewIfNeeded();
	const box = (await hold.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await page.mouse.down();
	await expect.poll(() => posted.length, { timeout: 30000 }).toBe(1);
	await page.mouse.up();
	expect(posted[0]).toMatchObject({ side: "buy", amount_usd: "100" });
	await expect(page.getByTestId("fill-stamp")).toContainText("ord_no_candles");
});

test("every committed size reaches the ticket, many times in a row", { tag: "@live" }, async ({ page }) => {
	test.setTimeout(180_000);
	await page.goto(TRADE_URL);
	const amount = page.getByTestId("ticket-amount");
	const hold = page.getByTestId("hold-submit");
	await expect(hold).toBeVisible();
	// Each size is a navigation. When the shell streamed part of itself, the new page
	// arrived and one in twenty was never shown: the field said one size, the key another.
	for (let size = 110; size < 140; size += 1) {
		await amount.fill(String(size));
		await amount.press("Enter");
		await expect(hold).toHaveAccessibleName(new RegExp(`\\$${size}\\.00`));
	}
});
