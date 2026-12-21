// SPDX-License-Identifier: AGPL-3.0-or-later
import { holdPointer } from "./press";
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

	// Frame 7 (f40): the safety strip is a card of chips, each value formatted as the
	// board formats it and carrying its source and age; a miss is an em dash, never zero.
	const strip = page.getByTestId("token-safety-strip");
	await expect(strip).toBeVisible();
	await expect(strip).toContainText("Safety strip");
	await expect(strip).toContainText("Each value carries its source and age; unknown is shown, never zero.");
	await expect(strip).toContainText(/Mint\s*Revoked/);
	await expect(strip).toContainText(/Freeze\s*Revoked/);
	await expect(strip).toContainText(/Burned 100%/);
	await expect(strip).toContainText("0% / 0%");
	await expect(strip).toContainText("18.4%");
	await expect(strip).toContainText("2.1%");
	for (const chip of ["Bundlers", "Snipers", "Insiders"]) {
		await expect(strip.locator(`[data-chip="${chip}"]`)).toContainText("—");
	}
	await expect(strip.locator("[data-chip='Mint']")).toContainText(/Fixture · \d+s/);

	// The Safety card carries the board's nine checks; the three feeds with no source
	// stay unknown on this fixture too, and the badge counts them as unknown.
	await expect(page.locator("#safety .ck")).toHaveCount(9);
	await expect(page.locator("#safety [data-status='unk']")).toHaveCount(3);
	await expect(page.locator("#safety")).toContainText("6 of 9 · 3 unknown");
	await expect(page.locator("#safety [data-check='bundlers']")).toContainText("—");
	await expect(page.locator("#safety [data-check='mint'] b")).toHaveAttribute(
		"title",
		/Fixture · \d+ s ago/,
	);
	await expect(page.getByText("SAFETY_NOT_IMPLEMENTED").first()).toBeVisible();

	// Informatics is the board's kv card from the metadata read: formatted market,
	// activity and holder values, pair age in board units, no raw seconds anywhere.
	const informatics = page.locator("#informatics");
	await expect(informatics.locator("[data-testid='informatics-row']")).toHaveCount(9);
	await expect(informatics.locator("[data-field='Pair age']")).toContainText("4y");
	await expect(informatics.locator("[data-field='Holders']")).toContainText(/% 1h/);
	await expect(informatics.locator("[data-field='Socials']")).toContainText("—");
	await expect(informatics).not.toContainText("126144000");
	await expect(informatics).toContainText(/Fixture · \d+s/);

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

	// The metadata read answers some checks for this token, but the three feeds with
	// no source and the unanswered freeze check stay unknown, counted as unknown.
	await expect(page.locator("#safety [data-status='unk']")).toHaveCount(4);
	await expect(page.locator("#safety")).toContainText("1 of 9 · 4 unknown");
	await expect(page.locator("#safety [data-check='freeze']")).toContainText("—");
	await expect(page.getByTestId("token-safety-strip").locator("[data-chip='Bundlers']")).toContainText("—");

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
	await expect(page.locator("#safety .ck")).toHaveCount(9);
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
	await holdPointer(page, 0);
	expect(posted).toHaveLength(0);
	await expect(page.getByTestId("fill-stamp")).toHaveCount(0);

	// A full hold posts exactly one paper order and stamps the fill.
	await holdPointer(page, 750);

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
	await holdPointer(page, 750);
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
	await holdPointer(page, 750);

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
