// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatRatioPercent } from "../lib/live-format";
import { holdPointer } from "./press";
import { expect, test } from "./test";

// Ticket choices are local to the browser. They change the controls, never the
// amount sent to the API, the quote or a risk decision.

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const TRADE_URL = `/trade?chain=solana&token=${BONK_MINT}`;

// The adapter contract: price_impact_pct is a ratio, 0.01 is 1%.
test("price impact renders a ratio as a percent", () => {
	expect(formatRatioPercent("0.0123")).toBe("1.23%");
	expect(formatRatioPercent("0.05")).toBe("5%");
	expect(formatRatioPercent(null)).toBe("—");
});

function filledOrder(id: string) {
	return {
		id,
		chain: "solana",
		token_address: BONK_MINT,
		side: "buy",
		amount_usd: "250",
		status: "filled",
		reason: null,
		quote_kind: "paper_mark",
		created_at: "2026-11-30T10:00:00Z",
		filled_at: "2026-11-30T10:00:01Z",
	};
}

test("quick-buy chips start at four board amounts and re-quote the ticket", async ({ page }) => {
	await page.goto(TRADE_URL);
	const ticket = page.getByTestId("trade-ticket");
	await expect(ticket).toBeVisible();
	// The board shows the amount to two decimals, not the raw "100".
	await expect(page.getByTestId("ticket-amount")).toHaveValue("100.00");
	await expect(ticket.getByTestId("ticket-preset-100")).toHaveAttribute("aria-pressed", "true");
	await expect(ticket.getByTestId("trade-side-buy")).toHaveAttribute("aria-pressed", "true");
	await expect(
		ticket.getByRole("group", { name: "Order type" }).getByRole("button", { name: "Market" }),
	).toHaveAttribute("aria-pressed", "true");
	await expect(ticket.getByTestId("ticket-priority")).toContainText("Fast · 0.0001 SOL");
	// The board's values are a wrapping row inside a 61.5px cell: "Fast · 0.0001"
	// then "SOL" at 13px/1, and the amount field keeps the board's --line-2 hairline.
	const priorityValue = ticket.getByTestId("ticket-priority").locator("xpath=..").locator("span").first();
	expect((await priorityValue.boundingBox())!.height).toBeGreaterThan(13);
	await expect(page.getByTestId("ticket-amount").locator("xpath=..")).toHaveCSS(
		"border-color",
		"rgba(20, 24, 40, 0.14)",
	);
	// The board's sparkle is its 512-unit ion symbol, not a 24-unit redraw.
	await expect(ticket.getByTestId("ticket-profile").locator("svg")).toHaveAttribute("viewBox", "0 0 512 512");
	// The board writes the selected slippage to one decimal and the quote age with a space and "ago".
	await expect
		.poll(() => ticket.getByTestId("ticket-slippage").evaluate((el) => (el as HTMLSelectElement).selectedOptions[0]?.textContent))
		.toBe("1.0%");
	await expect(ticket.getByTestId("ticket-quote")).toContainText(/· \d+ s ago/);
	// The hold key is one line of label: the board has no amount estimate inside it.
	await expect(ticket.getByTestId("hold-submit")).not.toContainText("≈");
	// The board's ticket is 360px at 1440.
	const ticketBox = (await ticket.boundingBox())!;
	expect(Math.round(ticketBox.width)).toBe(360);
	// The profile sparkle sits on its own line above the text.
	const spark = (await ticket.getByTestId("ticket-profile").locator("svg").boundingBox())!;
	const profText = (await ticket.getByTestId("ticket-profile").locator("span").first().boundingBox())!;
	expect(spark.y + spark.height).toBeLessThanOrEqual(profText.y);
	// The board's PAPER pill is blue glass whose dot is the text colour, on the
	// aurora ground under the glass rather than a flat surface.
	const paperPill = ticket.getByTestId("ticket-pay-with").locator(".mode");
	expect(await paperPill.locator(".dot").evaluate((el) => getComputedStyle(el).backgroundColor)).toBe(
		await paperPill.evaluate((el) => getComputedStyle(el).color),
	);
	expect(await ticket.evaluate((el) => getComputedStyle(el).backgroundImage)).toContain("radial-gradient");
	// The quote values are regular weight, the settings chevrons are the thin icon,
	// and Limit/Stop read as normal tabs rather than faded disabled text.
	await expect(ticket.getByTestId("ticket-quote").locator("b").first()).toHaveCSS("font-weight", "400");
	await expect(ticket.getByTestId("ticket-slippage").locator("xpath=..").locator("svg")).toBeVisible();
	await expect(ticket.getByRole("button", { name: "Limit" })).toHaveCSS("opacity", "1");
	await expect(ticket.getByTestId("ticket-pay-with")).toContainText("Paper wallet");
	await expect(ticket).not.toContainText("Entry mark");
	await expect(ticket.getByTestId("quick-buy-label")).toContainText("Quick buy");
	await expect(ticket.getByTestId("quick-buy-label").getByRole("link", { name: "Edit" })).toHaveAttribute(
		"href",
		"/settings/trading",
	);

	for (const value of [25, 100, 250, 500]) {
		await expect(ticket.getByTestId(`ticket-preset-${value}`)).toBeVisible();
	}

	await ticket.getByTestId("ticket-preset-250").click();
	await expect(page).toHaveURL(/[?&]amount=250/, { timeout: 60_000 });
	await expect(page.getByTestId("ticket-amount")).toHaveValue("250.00");
	await expect(page.getByTestId("hold-submit")).toContainText("Hold to buy $250.00");
});

test("presets, slippage and priority fee are editable in settings and reach the ticket", async ({
	page,
}) => {
	await page.goto("/settings/trading");
	const form = page.getByTestId("trading-form");
	await expect(form).toBeVisible();

	await form.getByTestId("preset-input-0").fill("40");
	await form.getByTestId("settings-slippage-auto").click();
	await form.getByTestId("settings-priority-turbo").click();
	await form.getByTestId("settings-default-exits-none").click();
	await expect(form.getByTestId("trading-saved")).toContainText("Saved in this browser");

	await page.goto(TRADE_URL);
	const ticket = page.getByTestId("trade-ticket");
	await expect(ticket.getByTestId("ticket-preset-40")).toBeVisible();
	await expect(ticket.getByTestId("ticket-slippage")).toHaveValue("auto");
	await expect(ticket.getByTestId("ticket-priority")).toHaveValue("turbo");
	// The default exits choice reaches the ticket's exits value.
	await expect(ticket.getByTestId("ticket-profile")).toContainText("exits: None");

	// The ticket changes both in place and the choice survives a reload.
	await ticket.getByTestId("ticket-slippage").selectOption("0.5");
	await page.reload();
	await expect(page.getByTestId("ticket-slippage")).toHaveValue("0.5");
	await expect(page.getByTestId("ticket-priority")).toHaveValue("turbo");

	// The default exits choice is a browser setting and survives reload.
	await page.goto("/settings/trading");
	const settings = page.getByTestId("trading-form");
	await expect(settings.getByTestId("settings-default-exits-none")).toHaveAttribute("aria-pressed", "true");
});

test("the quote names what the user gets and the impact, and unknown stays unknown", async ({
	page,
}) => {
	await page.goto(TRADE_URL);
	const quote = page.getByTestId("ticket-quote");
	await expect(quote).toContainText("You get");
	await expect(quote).toContainText("≈");
	const glyphWidths = await quote.locator("b").first().evaluate((el) => {
		const width = (ch: string) => {
			const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
			let node: Text | null;
			while ((node = walker.nextNode() as Text | null)) {
				const i = node.textContent!.indexOf(ch);
				if (i < 0) continue;
				const range = document.createRange();
				range.setStart(node, i);
				range.setEnd(node, i + 1);
				return range.getBoundingClientRect().width;
			}
			return null;
		};
		return { approx: width("≈"), digit: width(/\d/.exec(el.textContent ?? "")?.[0] ?? "0") };
	});
	expect(glyphWidths.approx).not.toBeNull();
	// The ≈ is no wider than a digit: true in the board's mono face, false for
	// the wide proportional fallback the value column used to render it in.
	expect(glyphWidths.approx!).toBeLessThanOrEqual(glyphWidths.digit!);
	await expect(quote).toContainText("BONK");
	await expect(quote).toContainText("Price impact");
	await expect(quote.getByText("Price impact").locator("..").locator("b")).toHaveAttribute(
		"title",
		"The venue did not report a price impact",
	);

	const profile = page.getByTestId("ticket-profile");
	await expect(profile).toContainText("Profile:");
	const unknownProfile = profile.getByText("—", { exact: true });
	await expect(unknownProfile).toHaveCount(1);
	await expect(unknownProfile).toHaveAttribute(
		"title",
		/The API does not publish an auto profile|not available/,
	);
	// The exits value is the browser's default exits choice, not an assumed profile.
	await expect(profile).toContainText("exits: Smart");
	await expect(profile.getByText("Smart", { exact: true })).toHaveAttribute(
		"title",
		"Smart picks the exit profile per coin.",
	);
	const profileBox = (await profile.boundingBox())!;
	const holdBox = (await page.getByTestId("hold-submit").boundingBox())!;
	expect(profileBox.y).toBeLessThan(holdBox.y);
});

test("an amount typed without blurring is committed by the first hold and posted once by the second", async ({ page }) => {
	const posted: Record<string, unknown>[] = [];
	await page.route("**/api/v1/paper/orders", async (route) => {
		posted.push(route.request().postDataJSON() as Record<string, unknown>);
		await route.fulfill({
			status: 201,
			contentType: "application/json",
			body: JSON.stringify(filledOrder("ord_ticket_typed")),
		});
	});

	await page.goto(`${TRADE_URL}&amount=100`);
	const input = page.getByTestId("ticket-amount");
	await expect(input).toHaveValue("100.00");
	await input.fill("123.45");
	await expect(input).toBeFocused();

	// The hold key prevents the pointerdown default, so the field keeps focus and no
	// blur commits the typed amount. A hold may only send the size the server checked,
	// so the first hold commits what the field shows and sends nothing.
	const hold = page.getByTestId("hold-submit");
	const press = async () => {
		await hold.scrollIntoViewIfNeeded();
		const box = (await hold.boundingBox())!;
		await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
		await holdPointer(page, 750);
	};
	await press();
	await expect(hold).toHaveAccessibleName(/\$123\.45/);
	expect(posted).toHaveLength(0);

	// The second hold sends exactly the size the key names.
	await press();
	await expect(page.getByTestId("fill-stamp")).toContainText("ord_ticket_typed");
	expect(posted).toHaveLength(1);
	expect(posted[0]).toMatchObject({ amount_usd: "123.45" });
	await expect(input).toHaveValue("123.45");
});

test("a paper fill says it filled at the mark and never claims execution", async ({ page }) => {
	const posted: Record<string, unknown>[] = [];
	await page.route("**/api/v1/paper/orders", async (route) => {
		posted.push(route.request().postDataJSON() as Record<string, unknown>);
		await route.fulfill({
			status: 201,
			contentType: "application/json",
			body: JSON.stringify(filledOrder("ord_ticket_mark")),
		});
	});

	await page.goto(`${TRADE_URL}&amount=250`);
	const ticket = page.getByTestId("trade-ticket");
	await expect(ticket).toContainText("Paper-filled at the live mark");

	const hold = page.getByTestId("hold-submit");
	await hold.scrollIntoViewIfNeeded();
	const box = (await hold.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await holdPointer(page, 0);
	expect(posted).toHaveLength(0);

	await holdPointer(page, 750);

	const stamp = page.getByTestId("fill-stamp");
	await expect(stamp).toContainText("PAPER FILL");
	await expect(stamp).toContainText("Paper-filled at the mark");
	await expect(stamp).toContainText("ord_ticket_mark");
	await expect(ticket).not.toContainText("Executed");
	await expect(page.getByTestId("trade-screen")).not.toContainText("executed");
	expect(posted).toHaveLength(1);
	expect(posted[0]).toMatchObject({
		chain: "solana",
		token_address: BONK_MINT,
		side: "buy",
		amount_usd: "250",
	});
	// The local price settings are not smuggled into a paper order body.
	expect(posted[0]).not.toHaveProperty("slippage");
	expect(posted[0]).not.toHaveProperty("priority_fee");
});

test("a sell can name a share of the position, and each share is its own order", async ({ page }) => {
	const posted: Record<string, unknown>[] = [];
	await page.route("**/api/v1/paper/orders", async (route) => {
		posted.push(route.request().postDataJSON() as Record<string, unknown>);
		if (posted.length === 1) {
			await route.fulfill({
				status: 503,
				contentType: "application/json",
				body: JSON.stringify({ detail: { code: "UPSTREAM_UNAVAILABLE", message: "try again" } }),
			});
			return;
		}
		await route.fulfill({
			status: 201,
			contentType: "application/json",
			body: JSON.stringify({ ...filledOrder("ord_share"), side: "sell" }),
		});
	});

	// Buying has no position to take a share of.
	await page.goto(TRADE_URL);
	await expect(page.getByTestId("ticket-amount")).toBeVisible();
	await expect(page.getByRole("group", { name: "Sell part of the position" })).toHaveCount(0);

	await page.goto(`${TRADE_URL}&side=sell&amount=100`);
	const youGet = page.getByTestId("ticket-quote").getByText("You get").locator("..").locator("b");
	// A sell's proceeds are dollars, never a token amount.
	await expect(youGet).toHaveText(/^≈ \$/);

	await page.getByTestId("ticket-share-50").click();
	const hold = page.getByTestId("hold-submit");
	await expect(hold).toHaveAccessibleName(/sell 50% of your BONK/);
	// The dollar quote does not describe this size, so nothing is claimed for it.
	await expect(youGet).toHaveText("—");

	const press = async () => {
		await hold.scrollIntoViewIfNeeded();
		const box = (await hold.boundingBox())!;
		await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
		await holdPointer(page, 750);
	};
	await press();
	await expect(page.getByTestId("trade-ticket-error")).toBeVisible();
	await press();
	await expect.poll(() => posted.length).toBe(2);
	expect(posted[0]).toMatchObject({ side: "sell", sell_percent: "50" });
	expect(posted[0]).not.toHaveProperty("amount_usd");
	// A retry of the same share keeps its key; the fill is stamped once.
	expect(posted[1]).toEqual(posted[0]);
	await expect(page.getByTestId("fill-stamp")).toContainText("ord_share");
});
