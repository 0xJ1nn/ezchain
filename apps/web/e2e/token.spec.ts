// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test, type Page } from "./test";

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const SCAM_MINT = "Scam1111111111111111111111111111111111111111";
const AERO_MINT = "0x940181a94A35A4569E4529A3CDfB74e38FD98631";
const TRADE_URL = `/trade?chain=solana&token=${BONK_MINT}`;

function filledOrder(side: "buy" | "sell", id: string) {
	return {
		id,
		chain: "solana",
		token_address: BONK_MINT,
		side,
		amount_usd: "100",
		status: "filled",
		reason: null,
		quote_kind: "jupiter",
		created_at: "2026-11-09T10:00:00Z",
		filled_at: "2026-11-09T10:00:01Z",
	};
}

const noExternal = (page: Page) => {
	const external: string[] = [];
	page.on("request", (request) => {
		const url = new URL(request.url());
		if (url.protocol === "http:" || url.protocol === "https:") {
			if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") {
				external.push(request.url());
			}
		}
	});
	return external;
};

test("token page renders live-shaped fixtures with source, age and a paper quote", async ({
	page,
}) => {
	const external = noExternal(page);
	await page.goto(`/tokens/solana/${BONK_MINT}`);

	await expect(page.getByRole("heading", { name: /Bonk/, level: 1 })).toBeVisible();
	await expect(page.getByText("FIXTURE", { exact: true }).first()).toBeVisible();
	await expect(page.getByText("LIVE ·")).toHaveCount(0);
	await expect(page.locator(".page-actions .mono").first()).toHaveText("$0.00003142");

	// Source and age are printed next to the price, and the chain registry supplies tier.
	await expect(page.getByText(/Fixture · \d+s old/).first()).toBeVisible();
	await expect(page.locator(".page-actions")).toContainText("Solana · T1");

	// Pairs come from the token snapshot with the same source/age.
	await expect(page.locator("#pairs tbody tr")).toHaveCount(3);
	await expect(page.locator("#pairs tbody tr").first()).toContainText("raydium");
	await expect(page.locator("#pairs tbody tr").first()).toContainText("$0.00003142");
	await expect(page.locator("#pairs tbody tr").first()).toContainText(/Fixture · \d+s/);

	// Safety is evidence, not a pass: the strip and the Safety table render the token
	// endpoint's report with source and age, and a miss is never promoted.
	const strip = page.getByTestId("token-safety-strip");
	await expect(strip).toBeVisible();
	await expect(strip).toContainText("safety unknown");
	await expect(strip).toContainText("mint 0");
	await expect(strip).toContainText("freeze 0");
	await expect(strip).toContainText("LP locked=100%");
	await expect(strip).toContainText(/top10 \d+%/);
	await expect(strip).toContainText(/holders [\d,]+/);
	await expect(strip).toContainText("buy tax 0%");
	await expect(strip).toContainText("sell tax 0%");

	await expect(page.locator("#safety tbody tr")).toHaveCount(6);
	await expect(page.locator("#safety tbody tr td:nth-child(2) .badge")).toHaveCount(0);
	await expect(page.locator("#safety tbody tr").first()).toContainText(/Fixture · \d+s old/);
	await expect(page.getByText("SAFETY_NOT_IMPLEMENTED").first()).toBeVisible();

	// The informatics panel fills holders, holder trend and dev holding from the metadata
	// read; fields with no source stay unknown, never zero.
	const informatics = page.locator("#informatics");
	await expect(informatics.locator("tbody tr")).toHaveCount(11);
	// dev sold, bundlers, snipers, insiders and the three socials have no source yet.
	await expect(informatics.locator("tbody tr td:nth-child(2) .badge")).toHaveCount(7);
	await expect(informatics).toContainText(/Fixture · \d+s old/);

	// Quote panel: server-rendered Jupiter paper quote with PAPER on every number.
	const quotePanel = page.locator("#quote");
	await expect(quotePanel.getByText("PAPER · JUPITER").first()).toBeVisible();
	await expect(quotePanel).toContainText("Jupiter v6 → Raydium");
	await expect(quotePanel).toContainText("3,182,686.19 BONK");
	await expect(quotePanel).toContainText("$0.00003142");
	await expect(quotePanel).toContainText(/Fixture · \d+s/);
	const paperBadges = await quotePanel.locator(".badge", { hasText: "PAPER" }).count();
	expect(paperBadges).toBeGreaterThan(5);

	// Quote side switch goes through the server (URL) and the paper ticket preview matches.
	await expect(page.locator("#ticket")).toContainText("3,182,686.19 BONK");
	await expect(page.locator("#ticket").getByRole("button", { name: "Confirm paper order" })).toBeEnabled();

	expect(external, `unexpected external requests: ${external.join(", ")}`).toEqual([]);

	await page.screenshot({ path: ".shots/token-1440.png", fullPage: true });
});

test("paper buy reaches a success state with a client idempotency key", async ({ page }) => {
	const posted: { body: Record<string, unknown> | null } = { body: null };
	await page.route("**/api/v1/paper/orders", async (route) => {
		posted.body = route.request().postDataJSON() as Record<string, unknown>;
		await route.fulfill({
			status: 201,
			contentType: "application/json",
			body: JSON.stringify({
				id: "ord_paper_01",
				chain: "solana",
				token_address: BONK_MINT,
				side: "buy",
				amount_usd: "100",
				status: "filled",
				reason: null,
				quote_kind: "jupiter",
				created_at: "2026-10-22T10:00:00Z",
				filled_at: "2026-10-22T10:00:01Z",
			}),
		});
	});

	await page.goto(`/tokens/solana/${BONK_MINT}`);
	const confirm = page.locator("#ticket").getByRole("button", { name: "Confirm paper order" });
	await expect(confirm).toBeEnabled();
	await confirm.click();

	await expect(page.getByText("PAPER FILL")).toBeVisible();
	await expect(page.locator("#ticket")).toContainText("ord_paper_01");
	await expect(page.locator("#ticket")).toContainText("BUY $100.00");
	await expect(page.locator("#ticket")).toContainText("No funds moved and no transaction was signed");
	await expect(page.getByRole("button", { name: "Order submitted" })).toBeDisabled();

	if (!posted.body) throw new Error("expected a POST body");
	const body = posted.body;
	expect(body).toMatchObject({
		chain: "solana",
		token_address: BONK_MINT,
		side: "buy",
		amount_usd: "100",
	});
	expect(String(body.idempotency_key)).toMatch(/^[0-9a-f-]{16,}$/i);
	expect(body).not.toHaveProperty("private_key");
	expect(body).not.toHaveProperty("secret");
	expect(body).not.toHaveProperty("api_key");
});

test("paper buy shows the API reason on rejection", async ({ page }) => {
	await page.route("**/api/v1/paper/orders", async (route) => {
		await route.fulfill({
			status: 502,
			contentType: "application/json",
			body: JSON.stringify({
				detail: {
					code: "NO_SELL_ROUTE",
					message: "buy has no full-size sell route",
					retryable: false,
				},
			}),
		});
	});

	await page.goto(`/tokens/solana/${BONK_MINT}`);
	await page.locator("#ticket").getByRole("button", { name: "Confirm paper order" }).click();

	await expect(page.locator("#ticket .note.err")).toBeVisible();
	await expect(page.locator("#ticket")).toContainText("NO_SELL_ROUTE");
	await expect(page.locator("#ticket")).toContainText("buy has no full-size sell route");
	await expect(page.locator("#ticket")).toContainText("Nothing was filled");
	await expect(page.getByText("PAPER FILL")).toHaveCount(0);
});

test("scamcoin fails closed with no route and no confirmable order", async ({ page }) => {
	await page.goto(`/tokens/solana/${SCAM_MINT}`);

	await expect(page.getByRole("heading", { name: /Scamcoin/, level: 1 })).toBeVisible();
	await expect(page.locator(".page-actions .badge.err").first()).toHaveText("NO_SELL_ROUTE");

	// No fabricated route or out amount survives; the reason is visible text.
	await expect(page.locator("#quote")).toContainText("NO_SELL_ROUTE");
	await expect(page.locator("#quote")).toContainText("buy has no full-size sell route");
	await expect(page.locator("#quote")).toContainText("Reason from the API");
	await expect(page.locator("#quote")).not.toContainText("Jupiter v6");
	await expect(page.locator("#quote")).not.toContainText("3,182,686");

	// A token the source cannot vouch for keeps every safety value unknown. Age is a
	// fact about the pair, not a safety pass, so it may still be known.
	await expect(page.locator("#safety tbody tr td:nth-child(2) .badge")).toHaveCount(6);
	await expect(page.locator("#informatics tbody tr td:nth-child(2) .badge")).toHaveCount(10);
	await expect(page.getByTestId("token-safety-strip")).toContainText("safety unknown");

	const confirm = page.locator("#ticket").getByRole("button", { name: "Confirm paper order" });
	await expect(confirm).toBeDisabled();
	await expect(page.locator("#ticket")).toContainText("NO_SELL_ROUTE");

	await page.screenshot({ path: ".shots/token-scam-1440.png", fullPage: true });
});

test("a non-solana token is labelled PAPER · MARK, not an executable route", async ({ page }) => {
	await page.goto(`/tokens/base/${AERO_MINT}`);

	await expect(page.getByRole("heading", { name: /Aerodrome/, level: 1 })).toBeVisible();
	await expect(page.getByText("PAPER · MARK").first()).toBeVisible();
	await expect(page.locator("#quote")).toContainText("paper mark · no executable route");
	await expect(page.locator("#quote")).toContainText(
		"This chain has no executable venue",
	);
	await expect(page.locator("#ticket").getByRole("button", { name: "Confirm paper order" })).toBeEnabled();
});

test("sell is sized from the USD notional and renders a paper quote", async ({ page }) => {
	await page.goto(`/tokens/solana/${BONK_MINT}?side=sell&amount=100`);

	await expect(page.locator("#quote")).not.toContainText("NO_SELL_ROUTE");
	await expect(page.locator("#quote")).toContainText("PAPER");
	await expect(page.locator("#ticket").getByRole("button", { name: "Confirm paper order" })).toBeEnabled();
});

test("unknown chain or token ids return 404", async ({ page }) => {
	for (const route of [
		`/tokens/solana/nope`,
		`/tokens/ethereum/${BONK_MINT}`,
		`/tokens/solana/${SCAM_MINT}extra`,
		"/tokens/bonk",
	]) {
		const response = await page.goto(route);
		expect(response?.status()).toBe(404);
	}
	await expect(page.getByRole("heading", { name: "Not found", level: 1 })).toBeVisible();
});

test("token page has no external requests", async ({ page }) => {
	const external = noExternal(page);
	await page.goto(`/tokens/solana/${BONK_MINT}`);
	await expect(page.locator("#safety tbody tr")).toHaveCount(6);
	expect(external, `unexpected external requests: ${external.join(", ")}`).toEqual([]);
});

test("trade ticket sends only after a full hold and lands a paper fill stamp", async ({
	page,
}) => {
	const posted: Record<string, unknown>[] = [];
	await page.route("**/api/v1/paper/orders", async (route) => {
		const body = route.request().postDataJSON() as Record<string, unknown>;
		posted.push(body);
		const side = body.side === "sell" ? "sell" : "buy";
		await route.fulfill({
			status: 201,
			contentType: "application/json",
			body: JSON.stringify(filledOrder(side, side === "sell" ? "ord_hold_sell" : "ord_hold_buy")),
		});
	});

	await page.goto(TRADE_URL);
	const hold = page.getByTestId("hold-submit");
	await expect(hold).toContainText("Hold to buy");

	// A tap sends nothing. The ticket is taller now, so bring its key into view first.
	await hold.scrollIntoViewIfNeeded();
	const box = (await hold.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await page.mouse.down();
	await page.mouse.up();
	expect(posted).toHaveLength(0);
	await expect(page.getByTestId("fill-stamp")).toHaveCount(0);

	// A full hold posts exactly one paper order and stamps the fill.
	await page.mouse.down();
	await page.waitForTimeout(750);
	await page.mouse.up();

	await expect(page.getByTestId("fill-stamp")).toBeVisible();
	await expect(page.getByTestId("fill-stamp")).toContainText("PAPER FILL");
	await expect(page.getByTestId("fill-stamp")).toContainText("ord_hold_buy");
	await expect(page.getByTestId("trade-screen")).not.toContainText("executed");
	expect(posted).toHaveLength(1);
	expect(posted[0]).toMatchObject({ side: "buy", amount_usd: "100" });
	expect(String(posted[0]!.idempotency_key)).toMatch(/^[0-9a-f-]{16,}$/i);

	// Sell is a separate held gesture against its own quote.
	await page.getByTestId("trade-side-sell").click();
	await expect(page).toHaveURL(/side=sell/);
	await expect(page.getByTestId("hold-submit")).toContainText("Hold to sell");
	await expect(page.getByTestId("fill-stamp")).toHaveCount(0);
	await page.getByTestId("hold-submit").scrollIntoViewIfNeeded();
	const sellBox = (await page.getByTestId("hold-submit").boundingBox())!;
	await page.mouse.move(sellBox.x + sellBox.width / 2, sellBox.y + sellBox.height / 2);
	await page.mouse.down();
	await page.waitForTimeout(750);
	await page.mouse.up();
	await expect(page.getByTestId("fill-stamp")).toContainText("SELL");
	expect(posted).toHaveLength(2);
	expect(posted[1]).toMatchObject({ side: "sell" });
});

test("a rejected paper order shows the API reason and no fill stamp", async ({ page }) => {
	await page.route("**/api/v1/paper/orders", async (route) => {
		await route.fulfill({
			status: 502,
			contentType: "application/json",
			body: JSON.stringify({
				detail: {
					code: "NO_SELL_ROUTE",
					message: "buy has no full-size sell route",
					retryable: false,
				},
			}),
		});
	});

	await page.goto(TRADE_URL);
	const hold = page.getByTestId("hold-submit");
	await hold.scrollIntoViewIfNeeded();
	const box = (await hold.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await page.mouse.down();
	await page.waitForTimeout(750);
	await page.mouse.up();

	await expect(page.getByTestId("trade-ticket-error")).toContainText("NO_SELL_ROUTE");
	await expect(page.getByTestId("trade-ticket-error")).toContainText("Nothing was filled");
	await expect(page.getByTestId("fill-stamp")).toHaveCount(0);
});

test("trade moments play once per event and drop movement under reduced motion", async ({
	page,
}) => {
	await page.emulateMedia({ reducedMotion: "reduce" });
	await page.goto(TRADE_URL);

	await page.getByTestId("replay-rocket").click();
	const rocket = page.getByTestId("rocket-moment");
	await expect(rocket).toBeVisible();
	await expect(rocket).toHaveAttribute("data-animated", "false");
	await expect(rocket).toContainText("ROCKET");

	// A repeat of the same event is quiet: no replay, just the badge.
	await page.getByTestId("replay-rocket").click();
	await expect(page.getByTestId("moment-quiet")).toBeVisible();

	await page.getByTestId("replay-ath").click();
	const ath = page.getByTestId("ath-moment");
	await expect(ath).toContainText("NEW ALL-TIME HIGH");
	await expect(ath).toHaveAttribute("data-animated", "false");
});

test("token page screenshot at mobile width", async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto(`/tokens/solana/${BONK_MINT}`);
	await expect(page.getByRole("navigation", { name: "Primary mobile navigation" })).toBeVisible();
	await expect(page.getByText("FIXTURE", { exact: true }).first()).toBeVisible();

	const scrollWidth = await page.evaluate(() => document.documentElement.scrollWidth);
	expect(scrollWidth, "page must not scroll sideways on a 390px viewport").toBeLessThanOrEqual(
		390,
	);
	await page.screenshot({ path: ".shots/token-390.png", fullPage: true });
});
