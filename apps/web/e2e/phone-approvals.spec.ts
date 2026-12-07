// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test, type Page } from "./test";

// The phone's agent surface is approvals and the kill switch, not chat (#254).
// From any bottom-nav page the agent control opens the sheet (tap one) with the
// first approval already open, so the decision is tap two. Every target is 44 px.

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";

function approval() {
	return {
		id: "apr_phone_1",
		order_id: "ord_phone_1",
		status: "pending",
		next_action: "approve_or_reject",
		intent: {
			chain: "solana",
			token_address: BONK_MINT,
			side: "buy",
			amount_usd: "250",
			idempotency_key: "idem-phone-1",
			strategy_id: null,
			quantity: null,
			reduce_only: false,
			risk_profile: null,
		},
		risk_decision: {
			stage: "entry",
			allowed: true,
			reasons: [],
			warnings: [
				{
					code: "POSITION_LIMIT",
					message: "Position size would exceed the configured limit.",
					detail: null,
				},
			],
		},
		execution_reason: null,
		decided_by: null,
		decision_note: null,
		created_at: "2026-12-07T10:00:00Z",
		expires_at: new Date(Date.now() + 5 * 60_000).toISOString(),
		decided_at: null,
		executed_at: null,
		mode: "paper",
	};
}

async function openSheet(page: Page, posted: { path: string; body: unknown }[]) {
	const row = approval();
	await page.route("**/api/v1/paper/approvals?*", (route) =>
		route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify([row]) }),
	);
	await page.route("**/api/v1/paper/approvals/*/approve", async (route) => {
		posted.push({ path: route.request().url(), body: route.request().postDataJSON() });
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({ ...row, status: "executed", next_action: "none" }),
		});
	});
	await page.route("**/api/v1/paper/approvals/*/reject", async (route) => {
		posted.push({ path: route.request().url(), body: route.request().postDataJSON() });
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({ ...row, status: "rejected", next_action: "none" }),
		});
	});
	await page.route("**/api/v1/system/kill-switch", async (route) => {
		if (route.request().method() === "GET") {
			await route.fulfill({
				status: 200,
				contentType: "application/json",
				body: JSON.stringify({
					active: false,
					reason: null,
					updated_at: null,
					scope: "global",
					scopes: ["global", "strategy"],
				}),
			});
			return;
		}
		posted.push({ path: route.request().url(), body: route.request().postDataJSON() });
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				active: true,
				reason: "stop everything",
				updated_at: "2026-12-07T10:01:00Z",
				scope: "global",
				scopes: ["global", "strategy"],
			}),
		});
	});

	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto("/");
	// Tap one: the agent control in the top bar, one tap from the bottom nav.
	await page.locator("header.topbar [data-action='agent']").click();
	await expect(page.getByTestId("phone-approvals").getByRole("dialog")).toBeVisible();
}

function atLeast44(box: { width: number; height: number } | null) {
	expect(box).not.toBeNull();
	expect(box!.height).toBeGreaterThanOrEqual(44);
	expect(box!.width).toBeGreaterThanOrEqual(44);
}

test("approve is one hold from the queue at 390 px and sends no order", async ({ page }) => {
	const posted: { path: string; body: unknown }[] = [];
	await openSheet(page, posted);

	const card = page.getByTestId("phone-approval");
	await expect(card).toContainText("Buy $250");
	await expect(card).toContainText("POSITION_LIMIT");
	await expect(page.getByTestId("phone-approval-row-apr_phone_1")).toHaveCount(0);

	const hold = page.getByTestId("phone-approval-confirm");
	atLeast44(await hold.boundingBox());
	await expect(page.getByRole("button", { name: "Reject", exact: true })).toBeVisible();
	atLeast44(await page.getByRole("button", { name: "Reject", exact: true }).boundingBox());

	await hold.focus();
	await page.keyboard.down("Enter");
	await expect(page.getByTestId("phone-announcement")).toContainText(
		"Approved and executed by the server.",
		{ timeout: 5000 },
	);
	await page.keyboard.up("Enter");

	expect(posted).toHaveLength(1);
	expect(posted[0].path).toContain("/paper/approvals/apr_phone_1/approve");
	// The decision carries no order: the server executes what it stored.
	expect(posted[0].body).toEqual({});
});

test("reject needs the person's reason and sends only that", async ({ page }) => {
	const posted: { path: string; body: unknown }[] = [];
	await openSheet(page, posted);

	await page.getByRole("button", { name: "Reject", exact: true }).click();
	const submit = page.getByRole("button", { name: "Reject order" });
	await expect(submit).toBeDisabled();
	await page.getByLabel("Why reject this order?").fill("The stop is wrong for this size.");
	atLeast44(await submit.boundingBox());
	await submit.click();

	await expect(page.getByTestId("phone-announcement")).toContainText(
		"Rejected with your reason.",
	);
	expect(posted).toHaveLength(1);
	expect(posted[0].path).toContain("/paper/approvals/apr_phone_1/reject");
	expect(posted[0].body).toEqual({ note: "The stop is wrong for this size." });
});

test("the kill switch arms from the same sheet with a reason", async ({ page }) => {
	const posted: { path: string; body: unknown }[] = [];
	await openSheet(page, posted);

	const arm = page.getByRole("button", { name: "Arm", exact: true });
	atLeast44(await arm.boundingBox());
	await arm.click();
	await page.getByLabel("Why arm it?").fill("stop everything");
	const now = page.getByRole("button", { name: "Arm now" });
	atLeast44(await now.boundingBox());
	await now.click();

	await expect(page.getByTestId("phone-announcement")).toContainText(
		"Kill switch armed. Every agent stops.",
	);
	expect(posted).toHaveLength(1);
	expect(posted[0].body).toEqual({ active: true, reason: "stop everything" });
});
