// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Page } from "@playwright/test";
import { fixtureAgentApprovals } from "../lib/agent-fixtures";
import { expect, test } from "./test";

test.use({ viewport: { width: 390, height: 844 } });

const APPROVAL = fixtureAgentApprovals()[0];

const BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";

async function openSheet(page: Page) {
	await page.locator("header.topbar .agentbtn").click();
	const sheet = page.getByTestId("agent-sheet");
	await expect(sheet).toBeVisible();
	return sheet;
}

async function openDetail(page: Page) {
	const sheet = await openSheet(page);
	await sheet.getByTestId("phone-approval-row").first().click();
	await expect(sheet.getByRole("heading", { name: "Approve" })).toBeVisible();
	return sheet;
}

async function mockDecision(page: Page, decision: "approve" | "reject") {
	let body: Record<string, unknown> | null = null;
	await page.route(`**/api/v1/paper/approvals/*/${decision}`, async (route) => {
		body = route.request().postDataJSON() as Record<string, unknown>;
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				...APPROVAL,
				status: decision === "approve" ? "executed" : "rejected",
				next_action: "none",
			}),
		});
	});
	return () => body;
}

test("the agent control opens the board's Approvals screen in one tap", async ({ page }) => {
	await page.goto("/portfolio");
	await expect(page.getByTestId("agent-sheet")).toHaveCount(0);
	const sheet = await openSheet(page);
	await expect(sheet.getByRole("heading", { name: "Approvals" })).toBeVisible();
	await expect(sheet.getByText("2 waiting")).toBeVisible();
	await expect(sheet.getByTestId("phone-approval-row")).toHaveCount(2);
	// The shared board card is one tap deeper, not the desktop panel as a sheet.
	await sheet.getByTestId("phone-approval-row").first().click();
	await expect(sheet.getByRole("heading", { name: "Approve" })).toBeVisible();
	await expect(sheet.getByTestId("agent-approval")).toHaveCount(1);
	await expect(sheet.getByTestId("agent-approval")).toContainText("Approve this order?");
	await sheet.getByRole("button", { name: "Back to approvals" }).click();
	await expect(sheet.getByRole("heading", { name: "Approvals" })).toBeVisible();
});

test("approve is within two taps and the hold target is 44 px", async ({ page }) => {
	const body = await mockDecision(page, "approve");
	await page.goto("/portfolio");
	const sheet = await openDetail(page);
	const card = sheet.locator(`[data-approval-id='${APPROVAL.id}']`);
	const hold = card.getByRole("button", { name: "Approve buy" });
	const reject = card.getByRole("button", { name: "Reject" });
	for (const target of [hold, reject]) {
		const box = await target.boundingBox();
		if (!box) throw new Error("a decision control has no box");
		expect(box.width).toBeGreaterThanOrEqual(44);
		expect(box.height).toBeGreaterThanOrEqual(44);
	}
	const sent = page.waitForRequest("**/api/v1/paper/approvals/*/approve");
	await hold.focus();
	await page.keyboard.down("Space");
	await sent;
	await page.keyboard.up("Space");
	expect(body()).toEqual({});
	// Deciding returns to the queue, where the filled row is faded.
	await expect(sheet.getByRole("heading", { name: "Approvals" })).toBeVisible();
});

test("reject is within two taps and carries the reason", async ({ page }) => {
	const body = await mockDecision(page, "reject");
	await page.goto("/portfolio");
	const sheet = await openDetail(page);
	const card = sheet.locator(`[data-approval-id='${APPROVAL.id}']`);
	await card.getByRole("button", { name: "Reject" }).click();
	const reason = card.getByLabel("Why reject this order?");
	await expect(reason).toBeFocused();
	const box = await reason.boundingBox();
	if (!box) throw new Error("the reason field has no box");
	expect(box.height).toBeGreaterThanOrEqual(44);
	await reason.fill("too concentrated");
	await card.getByRole("button", { name: "Reject order" }).click();
	await expect.poll(() => body()).toEqual({ note: "too concentrated" });
});

test("the sheet closes with Escape and from the scrim", async ({ page }) => {
	await page.goto("/portfolio");
	await openSheet(page);
	await page.keyboard.press("Escape");
	await expect(page.getByTestId("agent-sheet")).toHaveCount(0);
	await openSheet(page);
	await page.getByTestId("agent-sheet-scrim").click({ position: { x: 10, y: 10 } });
	await expect(page.getByTestId("agent-sheet")).toHaveCount(0);
});

test("the sheet queue re-reads while the sheet is open", async ({ page }) => {
	const extra = {
		...APPROVAL,
		id: "ap_fixture_0004",
		order_id: "po_fixture_0004",
		intent: { ...APPROVAL.intent, idempotency_key: "fixture-approval-0004" },
	};
	await page.route("**/api/v1/paper/approvals", async (route) => {
		if (route.request().method() !== "GET") return route.continue();
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify([...fixtureAgentApprovals(), extra]),
		});
	});
	await page.goto("/portfolio");
	const sheet = await openSheet(page);
	await expect(
		sheet.locator("[data-testid='phone-approval-row'][data-approval-id='ap_fixture_0004']"),
	).toBeVisible();
	await expect(sheet.getByTestId("phone-approval-row")).toHaveCount(3);
});

test("an armed kill switch blocks approving a buy in the sheet, with the reason shown", async ({
	page,
}) => {
	await page.route("**/api/v1/system/kill-switch", async (route) => {
		if (route.request().method() !== "POST") return route.continue();
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				active: true,
				reason: "e2e stops the agent",
				updated_at: "2026-12-07T09:41:00+00:00",
				scope: "global",
				scopes: ["global", "strategy"],
			}),
		});
	});
	await page.goto("/portfolio");
	const kill = page.locator("header.topbar").getByRole("button", { name: /Kill switch/ });
	await kill.click();
	const dialog = page.getByRole("dialog", { name: "Arm the kill switch?" });
	await dialog.getByLabel("Reason for the operator log").fill("e2e stops the agent");
	await dialog.getByRole("button", { name: "Confirm arm" }).click();
	await expect(kill).toHaveAttribute("aria-label", /ARMED/);

	const sheet = await openSheet(page);
	await sheet
		.locator("[data-testid='phone-approval-row'][data-approval-id='ap_fixture_0001']")
		.click();
	const buy = sheet.locator("[data-approval-id='ap_fixture_0001']");
	await expect(buy.getByTestId("approval-confirm")).toBeDisabled();
	await expect(buy).toContainText("Kill switch armed: this order cannot be approved.");
	await expect(buy.getByRole("button", { name: "Reject", exact: true })).toBeEnabled();
	await sheet.getByRole("button", { name: "Back to approvals" }).click();

	// The stored reduce-only sell stays approvable while armed.
	await sheet
		.locator("[data-testid='phone-approval-row'][data-approval-id='ap_fixture_0002']")
		.click();
	const sell = sheet.locator("[data-approval-id='ap_fixture_0002']");
	await expect(sell.getByTestId("approval-confirm")).toBeEnabled();
	await expect(sell.getByRole("button", { name: "Approve sell" })).toBeVisible();
});

test("the mode and kill bar stays above the open sheet and the kill switch stays clickable", async ({
	page,
}) => {
	await page.goto("/portfolio");
	const mode = page.locator("header.topbar .mode");
	const kill = page.locator("header.topbar .kill");
	await expect(mode).toBeVisible();
	await expect(mode).toContainText("PAPER");
	const sheet = await openSheet(page);
	await expect(mode).toBeVisible();
	await expect(kill).toBeVisible();
	const killBox = await kill.boundingBox();
	const sheetBox = await sheet.boundingBox();
	if (!killBox || !sheetBox) throw new Error("missing geometry");
	expect(killBox.y + killBox.height).toBeLessThanOrEqual(sheetBox.y + 1);
	// Not covered: a real click opens the switch's dialog instead of hitting the scrim.
	await kill.click();
	await expect(page.getByRole("dialog", { name: /kill switch/i })).toBeVisible();
	await page.getByRole("button", { name: "Cancel" }).click();
	await expect(sheet).toBeVisible();
});

test("the sheet sits above its scrim with no backdrop blur over its content", async ({
	page,
}) => {
	await page.goto("/portfolio");
	await openSheet(page);
	// Let the board's rise finish: a capture mid-rise is blurred by design.
	await page.waitForTimeout(700);
	const stacking = await page.evaluate(() => {
		const sheetEl = document.querySelector<HTMLElement>("[data-testid='agent-sheet']");
		const scrimEl = document.querySelector<HTMLElement>("[data-testid='agent-sheet-scrim']");
		if (!sheetEl || !scrimEl) return null;
		const box = sheetEl.getBoundingClientRect();
		const hit = document.elementFromPoint(box.left + box.width / 2, box.top + 24);
		return {
			sheetZ: Number(getComputedStyle(sheetEl).zIndex),
			scrimZ: Number(getComputedStyle(scrimEl).zIndex),
			scrimBlur: getComputedStyle(scrimEl).backdropFilter,
			sheetFilter: getComputedStyle(sheetEl).filter,
			hitInSheet: hit !== null && sheetEl.contains(hit),
		};
	});
	expect(stacking).not.toBeNull();
	expect(stacking!.sheetZ).toBeGreaterThan(stacking!.scrimZ);
	expect(stacking!.scrimBlur).toBe("none");
	// The finished rise computes as no filter or an explicit blur(0px).
	expect(["none", "blur(0px)"]).toContain(stacking!.sheetFilter);
	expect(stacking!.hitInSheet).toBe(true);
});

test("the bottom tabs stay and the buy and sell surface is untouched", async ({ page }) => {
	await page.goto("/trade");
	await expect(page.locator("nav.mobile-nav")).toBeVisible();
	await page.goto(`/tokens/solana/${BONK}`);
	const bar = page.getByTestId("quick-trade-bar");
	await expect(bar).toBeVisible();
	await expect(bar.getByRole("group", { name: "Quick trade side" })).toBeVisible();
	await expect(page.locator("nav.mobile-nav")).toBeVisible();
});
