// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Page } from "@playwright/test";
import { fixtureAgentApprovals } from "../lib/agent-fixtures";
import { expect, test } from "./test";

test.use({ viewport: { width: 390, height: 844 } });

const APPROVAL = fixtureAgentApprovals()[0];

async function openSheet(page: Page) {
	await page.locator("header.topbar .agentbtn").click();
	const sheet = page.getByTestId("agent-sheet");
	await expect(sheet).toBeVisible();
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

test("the agent control opens the approvals sheet in one tap", async ({ page }) => {
	await page.goto("/portfolio");
	await expect(page.getByTestId("agent-sheet")).toHaveCount(0);
	const sheet = await openSheet(page);
	await expect(sheet.getByTestId("agent-approval")).toHaveCount(2);
	await expect(sheet.getByRole("button", { name: "Arm kill switch" })).toBeVisible();
	await expect(sheet).toContainText("Waiting for you");
});

test("approve is within two taps and the hold target is 44 px", async ({ page }) => {
	const body = await mockDecision(page, "approve");
	await page.goto("/portfolio");
	const sheet = await openSheet(page);
	const card = sheet.locator(`[data-approval-id='${APPROVAL.id}']`);
	const hold = card.getByRole("button", { name: "Hold to approve" });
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
});

test("reject is within two taps and carries the reason", async ({ page }) => {
	const body = await mockDecision(page, "reject");
	await page.goto("/portfolio");
	const sheet = await openSheet(page);
	const card = sheet.locator(`[data-approval-id='${APPROVAL.id}']`);
	await card.getByRole("button", { name: "Reject" }).click();
	const reason = card.getByLabel("Reason for rejecting");
	await expect(reason).toBeFocused();
	const box = await reason.boundingBox();
	if (!box) throw new Error("the reason field has no box");
	expect(box.height).toBeGreaterThanOrEqual(44);
	await reason.fill("too concentrated");
	await card.getByRole("button", { name: "Reject order" }).click();
	await expect.poll(() => body()).toEqual({ note: "too concentrated" });
});

test("the sheet's kill switch disables every decision", async ({ page }) => {
	await page.route("**/api/v1/system/kill-switch", (route) =>
		route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				active: true,
				reason: "phone e2e",
				updated_at: "2026-12-07T09:41:00+00:00",
				scope: "global",
				scopes: ["global", "strategy"],
			}),
		}),
	);
	await page.goto("/portfolio");
	const sheet = await openSheet(page);
	await sheet.getByRole("button", { name: "Arm kill switch" }).click();
	await sheet.getByLabel("Reason for the operator log").fill("phone e2e");
	await sheet.getByRole("button", { name: "Confirm arm" }).click();
	await expect(sheet).toContainText("Stopped · kill switch");
	for (const id of [APPROVAL.id, fixtureAgentApprovals()[1].id]) {
		const card = sheet.locator(`[data-approval-id='${id}']`);
		await expect(card.getByRole("button", { name: "Hold to approve" })).toBeDisabled();
		await expect(card.getByRole("button", { name: "Reject" })).toBeDisabled();
	}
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

const BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";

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

test("the bottom tabs stay and the buy and sell surface is untouched", async ({ page }) => {
	await page.goto("/trade");
	await expect(page.locator("nav.mobile-nav")).toBeVisible();
	await page.goto(`/tokens/solana/${BONK}`);
	const bar = page.getByTestId("quick-trade-bar");
	await expect(bar).toBeVisible();
	await expect(bar.getByRole("group", { name: "Quick trade side" })).toBeVisible();
	await expect(page.locator("nav.mobile-nav")).toBeVisible();
});
