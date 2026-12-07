// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// A choice finding is a warning, not a refusal: it sits above the hold with the
// server's reason code and message, and the one 650 ms hold passes it. The preview is
// read-only; the order itself still goes through the same paper endpoint.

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

test("the ticket shows the server's warnings above the hold and one hold passes them", async ({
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
