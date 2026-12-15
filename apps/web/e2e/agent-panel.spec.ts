// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Page } from "@playwright/test";
import { fixtureAgentApprovals } from "../lib/agent-fixtures";
import { expect, test } from "./test";

const KILL_STATE = {
	active: true,
	reason: "e2e stops the agent",
	updated_at: "2026-12-07T09:41:00+00:00",
	scope: "global",
	scopes: ["global", "strategy"],
};

async function mockDecision(
	page: Page,
	decision: "approve" | "reject",
	status: string,
	fixtureIndex = 0,
): Promise<() => Record<string, unknown> | null> {
	let body: Record<string, unknown> | null = null;
	await page.route(`**/api/v1/paper/approvals/*/${decision}`, async (route) => {
		body = route.request().postDataJSON() as Record<string, unknown>;
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				...fixtureAgentApprovals()[fixtureIndex],
				status,
				next_action: "none",
				decision_note: decision === "reject" ? (body?.note ?? null) : null,
			}),
		});
	});
	return () => body;
}

async function armKillSwitch(page: Page) {
	await page.route("**/api/v1/system/kill-switch", (route) =>
		route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify(KILL_STATE),
		}),
	);
	await page.goto("/");
	const panel = page.getByTestId("agent-panel");
	await panel.getByRole("button", { name: "Arm kill switch" }).click();
	await panel.getByLabel("Reason for the operator log").fill("e2e stops the agent");
	await panel.getByRole("button", { name: "Confirm arm" }).click();
	await expect(panel).toHaveAttribute("data-state", "blocked");
	await expect(panel.locator(".hd .orb")).toHaveAttribute("data-state", "killed");
	return panel;
}

test("the docked panel reads the real approval queue and trace", async ({ page }) => {
	await page.goto("/");
	const panel = page.getByTestId("agent-panel");
	await expect(panel).toBeVisible();
	await expect(panel.getByTestId("agent-state")).toContainText("Waiting for you");
	await expect(panel.getByTestId("agent-state")).toContainText("· PAPER");
	await expect(panel.getByTestId("agent-approval")).toHaveCount(2);
	// The shared board card (#848) carries the decision; no banner, no raw fields.
	const firstCard = panel.getByTestId("agent-approval-card-ap_fixture_0001");
	await expect(firstCard).toContainText("Approve this order?");
	await expect(firstCard).toContainText("Buy");
	await expect(firstCard).toContainText("$500.00");
	await expect(firstCard.getByRole("button", { name: "Approve buy" })).toBeVisible();
	// A sell order's key names its own side, never "Approve buy" (#848 review).
	const sellCard = panel.getByTestId("agent-approval-card-ap_fixture_0002");
	await expect(sellCard).toContainText("Sell");
	await expect(sellCard).toContainText("$120.00");
	await expect(sellCard.getByRole("button", { name: "Approve sell" })).toBeVisible();
	await expect(sellCard.getByRole("button", { name: "Approve buy" })).toHaveCount(0);
	await expect(panel.getByText("An order is waiting for your decision. The server filled every field.")).toHaveCount(0);
	await expect(firstCard).not.toContainText("po_fixture_0001");
	await expect(firstCard).not.toContainText("REDUCE ONLY");
	await expect(panel.getByTestId("agent-trace").locator(".tool")).toHaveCount(4);
	// The board's own header and #359's permission mode control, from the API.
	await expect(panel.getByRole("group", { name: "Agent permission" })).toBeVisible();
	await expect(panel.getByRole("button", { name: "Ask" })).toHaveAttribute("aria-pressed", "true");
	await expect(panel.getByRole("button", { name: "Auto · smart" })).toBeVisible();
	await expect(panel.getByRole("button", { name: "Bypass" })).toBeVisible();
	// The Approve key is the board's 40 px, the same height as Reject.
	const approveBox = await firstCard.getByTestId("approval-confirm").boundingBox();
	expect(approveBox?.height).toBe(40);
	// The composer is disabled, so its orb stays idle; no developer text reaches
	// the user.
	await expect(panel.locator(".composer .orb")).toHaveAttribute("data-state", "idle");
	await expect(panel.getByText("agent_session=")).toHaveCount(0);
	await expect(panel.getByText("Open a session with")).toHaveCount(0);
});

test("the queue re-reads while the panel is open and a new approval appears", async ({
	page,
}) => {
	const base = fixtureAgentApprovals()[0];
	const extra = {
		...base,
		id: "ap_fixture_0004",
		order_id: "po_fixture_0004",
		intent: { ...base.intent, idempotency_key: "fixture-approval-0004" },
	};
	await page.route("**/api/v1/paper/approvals", async (route) => {
		if (route.request().method() !== "GET") return route.continue();
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify([...fixtureAgentApprovals(), extra]),
		});
	});
	await page.goto("/");
	const panel = page.getByTestId("agent-panel");
	await expect(panel.locator("[data-approval-id='ap_fixture_0004']")).toHaveCount(0);
	// The 5 s re-read brings the raised approval in without a reload.
	await expect(panel.locator("[data-approval-id='ap_fixture_0004']")).toBeVisible();
	await expect(panel.getByTestId("agent-approval")).toHaveCount(3);
});

test("an order that failed after approval says why in the decided list", async ({ page }) => {
	await page.route("**/api/v1/paper/approvals/*/approve", (route) =>
		route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				...fixtureAgentApprovals()[0],
				status: "failed",
				next_action: "none",
				execution_reason: "EXECUTION_REFUSED",
			}),
		}),
	);
	await page.goto("/");
	const panel = page.getByTestId("agent-panel");
	await panel
		.locator("[data-approval-id='ap_fixture_0001']")
		.getByTestId("approval-confirm")
		.focus();
	const sent = page.waitForRequest("**/api/v1/paper/approvals/*/approve");
	await page.keyboard.down("Space");
	await sent;
	await page.keyboard.up("Space");
	await expect(panel.getByLabel("Decided approvals")).toContainText("failed · EXECUTION_REFUSED");
});

test("a queue read that started before a decision never brings the order back", async ({
	page,
}) => {
	await mockDecision(page, "reject", "rejected", 0);
	let release = () => {};
	const held = new Promise<void>((resolve) => {
		release = resolve;
	});
	// A read answers with the queue as it was when the read started, like the server.
	let decided = false;
	await page.route("**/api/v1/paper/approvals", async (route) => {
		const [first, ...rest] = fixtureAgentApprovals();
		const rows = [decided ? { ...first, status: "rejected", next_action: "none" } : first, ...rest];
		await held;
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify(rows),
		});
	});
	const started = page.waitForRequest("**/api/v1/paper/approvals");
	await page.goto("/");
	const buy = page.getByTestId("agent-panel").locator("[data-approval-id='ap_fixture_0001']");
	await started;
	await buy.getByRole("button", { name: "Reject", exact: true }).click();
	await page.getByLabel("Why reject this order?").fill("too large");
	decided = true;
	await buy.getByRole("button", { name: "Reject order" }).click();
	await expect(buy).toHaveCount(0);
	const answered = page.waitForResponse("**/api/v1/paper/approvals");
	release();
	await answered;
	// Long enough for a wrong repaint, shorter than the next 5 s read.
	await page.waitForTimeout(500);
	await expect(buy).toHaveCount(0);
});

test("a closed panel does not read the queue", async ({ page }) => {
	let reads = 0;
	await page.route("**/api/v1/paper/approvals", async (route) => {
		reads += 1;
		await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
	});
	await page.goto("/");
	await page.keyboard.press("Meta+j");
	await expect(page.getByTestId("agent-panel")).toBeHidden();
	const before = reads;
	await page.waitForTimeout(6_000);
	expect(reads).toBe(before);
});

test("the panel never covers the mode chip or the kill switch", async ({ page }) => {
	await page.setViewportSize({ width: 1440, height: 900 });
	await page.goto("/");
	const panel = page.getByTestId("agent-panel");
	await expect(panel).toBeVisible();
	const panelBox = await panel.boundingBox();
	if (!panelBox) throw new Error("the agent panel has no box");
	// The top bar owns row 1 across the screen and the panel starts in row 2, so the
	// panel cannot cover either chip. Assert the geometry rather than trusting it.
	const topbar = await page.locator("header.topbar").boundingBox();
	if (!topbar) throw new Error("the top bar has no box");
	expect(panelBox.y).toBeGreaterThanOrEqual(topbar.y + topbar.height);
	for (const chip of [".top .mode", ".top .kill"]) {
		const box = await page.locator(chip).first().boundingBox();
		expect(box, chip).not.toBeNull();
		expect(
			box!.x < panelBox.x + panelBox.width &&
				panelBox.x < box!.x + box!.width &&
				box!.y < panelBox.y + panelBox.height &&
				panelBox.y < box!.y + box!.height,
			`${chip} overlaps the agent panel`,
		).toBe(false);
	}
});

test("the panel opens and closes from the keyboard", async ({ page }) => {
	await page.goto("/");
	const panel = page.getByTestId("agent-panel");
	await expect(panel).toBeVisible();
	await page.keyboard.press("Meta+j");
	await expect(page.locator(".app")).toHaveClass(/noagent/);
	await expect(panel).toBeHidden();
	await page.keyboard.press("Meta+j");
	await expect(page.locator(".app")).not.toHaveClass(/noagent/);
	await expect(panel).toBeVisible();
	// Escape from inside closes it, and leaves focus somewhere useful.
	await panel.getByRole("button", { name: "Close agent panel" }).focus();
	await page.keyboard.press("Escape");
	await expect(page.locator(".app")).toHaveClass(/noagent/);
});

test("an approval is approved by holding Space and rejecting carries the reason", async ({
	page,
}) => {
	const approvedBody = await mockDecision(page, "approve", "executed");
	await page.goto("/");
	const panel = page.getByTestId("agent-panel");
	const first = panel.locator("[data-approval-id='ap_fixture_0001']");
	await first.getByTestId("approval-confirm").focus();
	const approveSent = page.waitForRequest("**/api/v1/paper/approvals/*/approve");
	await page.keyboard.down("Space");
	await approveSent;
	await page.keyboard.up("Space");
	await expect(panel.locator("[data-approval-id='ap_fixture_0001']")).toHaveCount(0);
	expect(approvedBody()).toEqual({});

	const rejectBody = await mockDecision(page, "reject", "rejected");
	const second = panel.locator("[data-approval-id='ap_fixture_0002']");
	await second.getByTestId("approval-confirm").focus();
	await page.keyboard.press("r");
	const reason = panel.getByLabel("Why reject this order?");
	await expect(reason).toBeFocused();
	await reason.fill("concentration too high");
	const rejectSent = page.waitForRequest("**/api/v1/paper/approvals/*/reject");
	await second.getByRole("button", { name: "Reject order" }).click();
	await rejectSent;
	expect(rejectBody()).toEqual({ note: "concentration too high" });
	await expect(panel.locator("[data-approval-id='ap_fixture_0002']")).toHaveCount(0);
});

test("each product state paints its own orb frame and label", async ({ page }) => {
	const rows: Array<[string, string, string]> = [
		["idle", "idle", "Idle"],
		["streaming", "working", "Working"],
		["approval", "approval", "Waiting for you"],
		["error", "error", "Failed"],
		["budget", "budget", "Budget reached"],
		["unavailable", "unavailable", "Model offline"],
		["blocked", "stopped", "Stopped"],
	];
	for (const [state, orb, label] of rows) {
		await page.goto(`/?agent_state=${state}`);
		const panel = page.getByTestId("agent-panel");
		await expect(panel).toHaveAttribute("data-state", state);
		await expect(panel.locator(".hd .orb")).toHaveAttribute("data-state", orb);
		await expect(panel.getByTestId("agent-state")).toContainText(label);
	}
});

test("a model-down frame keeps the approvals, the trace and the kill switch", async ({ page }) => {
	await page.goto("/?agent_state=unavailable");
	const panel = page.getByTestId("agent-panel");
	await expect(panel.getByText("Model offline", { exact: false }).first()).toBeVisible();
	await expect(panel.getByTestId("agent-approval").first()).toBeVisible();
	await expect(panel.getByTestId("agent-trace").locator(".tool").first()).toBeVisible();
	await expect(panel.getByRole("button", { name: "Arm kill switch" })).toBeVisible();
});

test("an armed kill switch blocks approving a buy, with the reason shown", async ({
	page,
}) => {
	const panel = await armKillSwitch(page);
	await expect(panel.getByTestId("kill-banner")).toContainText("Kill switch is on.");
	const buy = panel.locator("[data-approval-id='ap_fixture_0001']");
	await expect(buy.getByTestId("approval-confirm")).toBeDisabled();
	await expect(buy).toContainText("Kill switch armed: this order cannot be approved.");
	await expect(buy.getByRole("button", { name: "Reject", exact: true })).toBeEnabled();
});

test("an armed kill switch never blocks approving a reduce-only sell", async ({ page }) => {
	await mockDecision(page, "approve", "executed", 1);
	const panel = await armKillSwitch(page);
	const sell = panel.locator("[data-approval-id='ap_fixture_0002']");
	// ap_fixture_0002 is the stored reduce-only exit; the server allows
	// reduce-only orders while the switch is armed.
	await expect(sell.getByTestId("approval-confirm")).toBeEnabled();
	await sell.getByTestId("approval-confirm").focus();
	const approveSent = page.waitForRequest("**/api/v1/paper/approvals/*/approve");
	await page.keyboard.down("Space");
	await approveSent;
	await page.keyboard.up("Space");
	await expect(panel.locator("[data-approval-id='ap_fixture_0002']")).toHaveCount(0);
});

test("an armed kill switch never blocks rejecting an order", async ({ page }) => {
	const rejectBody = await mockDecision(page, "reject", "rejected", 0);
	const panel = await armKillSwitch(page);
	const buy = panel.locator("[data-approval-id='ap_fixture_0001']");
	await expect(buy.getByRole("button", { name: "Reject", exact: true })).toBeEnabled();
	await buy.getByRole("button", { name: "Reject", exact: true }).click();
	const reason = panel.getByLabel("Why reject this order?");
	await expect(reason).toBeFocused();
	await reason.fill("kill switch armed, still rejecting");
	const rejectSent = page.waitForRequest("**/api/v1/paper/approvals/*/reject");
	await buy.getByRole("button", { name: "Reject order" }).click();
	await rejectSent;
	expect(rejectBody()).toEqual({ note: "kill switch armed, still rejecting" });
	await expect(panel.locator("[data-approval-id='ap_fixture_0001']")).toHaveCount(0);
});
