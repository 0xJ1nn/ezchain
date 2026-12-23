// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Page } from "@playwright/test";
import { fixtureAgentApprovals } from "../lib/agent-fixtures";
import { expect, test } from "./test";

const APPROVAL = fixtureAgentApprovals()[0];

const KILL_STATE = {
	active: true,
	reason: "e2e stops the agent",
	updated_at: "2026-12-07T09:41:00+00:00",
	scope: "global",
	scopes: ["global", "strategy"],
};

async function armKillSwitch(page: Page) {
	await page.route("**/api/v1/system/kill-switch", (route) =>
		route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify(KILL_STATE),
		}),
	);
	await page.goto("/agent");
	// Scoped to #main: the docked panel carries its own kill switch section.
	const kill = page.locator("#main").getByRole("region", { name: "Kill switch" });
	await kill.getByRole("button", { name: "Arm kill switch" }).click();
	await kill.getByLabel("Reason for the operator log").fill("e2e stops the agent");
	await kill.getByRole("button", { name: "Confirm arm" }).click();
	await expect(kill).toContainText("Armed · all agents stopped");
	return page.getByRole("region", { name: "Approval queue" });
}

test("the agent page lists the session tail, the approval queue and the settings", async ({
	page,
}) => {
	await page.goto("/agent?session=ses_fixture_0001");
	await expect(page.getByRole("heading", { name: "Agent", level: 1 })).toBeVisible();
	// The board's sessions list: the one named session as one row, no attach form.
	await expect(page.getByTestId("session-row")).toContainText("ses_fixt");
	await expect(page.getByLabel("Session id")).toHaveCount(0);
	await expect(page.getByText("Attach")).toHaveCount(0);
	// Scoped to #main: the docked panel has its own trace section.
	await expect(page.locator("#main").getByTestId("agent-trace").locator(".wf")).toHaveCount(4);
	await expect(page.getByText("View state")).toHaveCount(0);
	// The approval queue across agents.
	const queue = page.getByRole("region", { name: "Approval queue" });
	await expect(queue.getByText("2 pending · 3 total")).toBeVisible();
	await expect(queue.getByTestId("agent-approval")).toHaveCount(2);
	// A sell order's key names its own side, never "Approve buy" (#848 review).
	const sellCard = queue.getByTestId("agent-approval-card-ap_fixture_0002");
	await expect(sellCard.getByRole("button", { name: "Approve sell" })).toBeVisible();
	await expect(sellCard.getByRole("button", { name: "Approve buy" })).toHaveCount(0);
	// Settings: #359's permission mode control, the model catalog, the bucket
	// and the tool surface.
	const modeGroup = page.getByRole("group", { name: "Agent permission mode" });
	await expect(modeGroup.getByRole("button", { name: "Ask" })).toHaveAttribute(
		"aria-pressed",
		"true",
	);
	await expect(modeGroup.getByRole("button", { name: "Auto · smart" })).toBeVisible();
	await expect(modeGroup.getByRole("button", { name: "Bypass" })).toBeVisible();
	await expect(page.getByRole("button", { name: "Read-only" })).toHaveCount(0);
	// The header badge names the server's execution mode.
	await expect(page.getByText("PAPER", { exact: true }).first()).toBeVisible();
	await expect(page.getByText("Sonnet (fixture)")).toBeVisible();
	await expect(page.getByText("get_mode", { exact: true })).toBeVisible();
	await expect(page.getByText("2000.00", { exact: true })).toBeVisible();
	// Scoped keys are listed by metadata only.
	const keys = page.getByTestId("agent-keys");
	await expect(keys.getByText("agent:research")).toBeVisible();
	await expect(keys.getByText("agent:executor")).toBeVisible();
});

test("the trace paints the board's timing lanes and durations", async ({ page }) => {
	await page.goto("/agent?session=ses_fixture_0001");
	const trace = page.locator("#main").getByTestId("agent-trace");
	// No expand or copy affordances: the board trace is rows with lanes only.
	await expect(trace.locator(".wf-json")).toHaveCount(0);
	await expect(trace.getByRole("button", { name: /expand|copy/i })).toHaveCount(0);
	await expect(trace).toContainText("Trace · ses_fixt");
	await expect(trace).toContainText("4 steps");
	const toolRow = trace.locator(".wf", { hasText: "portfolio.summary" });
	await expect(toolRow.locator(".d")).toHaveText("212 ms");
	const width = await toolRow.locator(".lane i").evaluate((el) => (el as HTMLElement).style.width);
	expect(parseFloat(width)).toBeGreaterThan(0);
	const turnRow = trace.locator(".wf", { hasText: "turn 0" });
	await expect(turnRow.locator(".d")).toHaveText("1.2 s");
	// The row's detail separator is the middle dot itself, not a printed escape.
	await expect(trace.locator(".wf .m").first()).toBeVisible();
	await expect(trace).not.toContainText("\\u00b7");
});

test("the agent page fits the width the main column has, panel docked or not", async ({
	page,
}) => {
	await page.goto("/agent?session=ses_fixture_0001");
	const trace = page.locator("#main").getByTestId("agent-trace");
	await expect(trace).toBeVisible();
	// 1440 with the agent panel docked leaves the main column 752px: the page's
	// two columns stack to one and nothing is wider than the column it sits in.
	const main = page.locator("#main");
	await expect(main.locator(".agent-page > .col")).toHaveCount(2);
	const { pageWidth, firstCol, scroll, client } = await main.evaluate((el) => {
		const style = getComputedStyle(el);
		return {
			pageWidth:
				el.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight),
			firstCol: Math.round(el.querySelector(".agent-page > .col")!.getBoundingClientRect().width),
			scroll: el.scrollWidth,
			client: el.clientWidth,
		};
	});
	expect(firstCol).toBe(pageWidth);
	expect(scroll).toBeLessThanOrEqual(client);
});

test("a new key's token is shown once and never again", async ({ page }) => {
	const TOKEN = "ezk_fixture_token_shown_once";
	await page.route("**/api/v1/agent/keys", async (route) => {
		if (route.request().method() !== "POST") return route.continue();
		await route.fulfill({
			status: 201,
			contentType: "application/json",
			body: JSON.stringify({
				id: "key_fixture_new",
				subject: "agent:new",
				label: null,
				scopes: ["read"],
				allowed_resources: [],
				max_notional_usd: null,
				write_rate_limit_per_minute: null,
				created_at: "2026-12-07T09:41:00+00:00",
				last_used_at: null,
				expires_at: null,
				revoked_at: null,
				token: TOKEN,
				warning: "store this token now; it cannot be shown again",
			}),
		});
	});
	await page.goto("/agent");
	const keys = page.getByTestId("agent-keys");
	await keys.getByLabel("Subject").fill("agent:new");
	const sent = page.waitForRequest("**/api/v1/agent/keys");
	const hold = keys.getByRole("button", { name: "Hold to mint" });
	await hold.focus();
	await page.keyboard.down("Space");
	await sent;
	await page.keyboard.up("Space");
	const dialog = keys.getByTestId("key-token");
	await expect(dialog).toBeVisible();
	await expect(dialog.getByText(TOKEN)).toBeVisible();
	await expect(keys.getByText("agent:new")).toBeVisible();
	await dialog.getByRole("button", { name: "I stored it" }).click();
	await expect(keys.getByTestId("key-token")).toHaveCount(0);
	await expect(page.getByText(TOKEN)).toHaveCount(0);
});

test("revoking a key asks once and then removes it", async ({ page }) => {
	await page.route("**/api/v1/agent/keys/key_fixture_read01", (route) =>
		route.fulfill({ status: 204, body: "" }),
	);
	await page.goto("/agent");
	const keys = page.getByTestId("agent-keys");
	const row = keys.locator("tr", { hasText: "agent:research" });
	await row.getByRole("button", { name: "Revoke" }).click();
	await expect(row.getByRole("button", { name: "Confirm revoke" })).toBeVisible();
	await row.getByRole("button", { name: "Confirm revoke" }).click();
	await expect(keys.getByText("agent:research")).toHaveCount(0);
});

test("an approval decided on the page leaves the pending queue", async ({ page }) => {
	await page.route("**/api/v1/paper/approvals/*/approve", (route) =>
		route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({ ...APPROVAL, status: "executed", next_action: "none" }),
		}),
	);
	await page.goto("/agent");
	const queue = page.getByRole("region", { name: "Approval queue" });
	await expect(queue.getByTestId("agent-approval")).toHaveCount(2);
	const card = queue.locator(`[data-approval-id='${APPROVAL.id}']`);
	const sent = page.waitForRequest("**/api/v1/paper/approvals/*/approve");
	await card.getByTestId("approval-confirm").focus();
	await page.keyboard.down("Space");
	await sent;
	await page.keyboard.up("Space");
	await expect(queue.getByTestId("agent-approval")).toHaveCount(1);
});

test("an approval asks for the PIN when the account has one and sends it once typed", async ({ page }) => {
	const pins: (string | undefined)[] = [];
	await page.route("**/api/v1/paper/approvals/*/approve", async (route) => {
		const pin = route.request().headers()["x-ezchain-pin"];
		pins.push(pin);
		expect(route.request().postData() ?? "").not.toContain("4321");
		if (pin === "4321") {
			return route.fulfill({
				status: 200,
				contentType: "application/json",
				body: JSON.stringify({ ...APPROVAL, status: "executed", next_action: "none" }),
			});
		}
		await route.fulfill({
			status: 403,
			contentType: "application/json",
			body: JSON.stringify({
				detail: pin
					? { code: "PERMISSION_PIN_INVALID", message: "the PIN did not match" }
					: {
							code: "PERMISSION_PIN_REQUIRED",
							message: "this action needs the PIN set on this account",
						},
			}),
		});
	});
	await page.goto("/agent");
	const queue = page.getByRole("region", { name: "Approval queue" });
	const card = queue.locator(`[data-approval-id='${APPROVAL.id}']`);
	await card.getByTestId("approval-confirm").focus();
	await page.keyboard.down("Space");
	const dialog = page.getByRole("dialog", { name: "Approve this order?" });
	await expect(dialog).toBeVisible();
	await page.keyboard.up("Space");
	// Asking for the PIN is not a refusal: the order is still waiting.
	await expect(card.getByRole("alert")).toHaveCount(0);

	const hold = dialog.getByRole("button", { name: "Hold to approve" });
	await dialog.getByLabel("Enter your PIN").fill("9999");
	await hold.focus();
	await page.keyboard.down("Space");
	await expect(dialog.getByRole("alert")).toContainText("PERMISSION_PIN_INVALID");
	await page.keyboard.up("Space");

	await dialog.getByLabel("Enter your PIN").fill("4321");
	await hold.focus();
	await page.keyboard.down("Space");
	await expect(dialog).toHaveCount(0);
	await page.keyboard.up("Space");
	await expect(queue.getByTestId("agent-approval")).toHaveCount(1);
	expect(pins).toEqual([undefined, "9999", "4321"]);
});

test("a refused approval keeps the server's reason on the card", async ({ page }) => {
	await page.route("**/api/v1/paper/approvals/*/approve", (route) =>
		route.fulfill({
			status: 409,
			contentType: "application/json",
			body: JSON.stringify({
				detail: { code: "APPROVAL_EXPIRED", message: "the approval window has passed" },
			}),
		}),
	);
	await page.goto("/agent");
	const card = page
		.getByRole("region", { name: "Approval queue" })
		.locator(`[data-approval-id='${APPROVAL.id}']`);
	const sent = page.waitForRequest("**/api/v1/paper/approvals/*/approve");
	await card.getByTestId("approval-confirm").focus();
	await page.keyboard.down("Space");
	await sent;
	await page.keyboard.up("Space");
	await expect(card.getByRole("alert")).toContainText("APPROVAL_EXPIRED");
	await expect(card.getByRole("alert")).toContainText("the approval window has passed");
});

test("the queue re-reads while the page is open", async ({ page }) => {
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
	await page.goto("/agent");
	const queue = page.getByRole("region", { name: "Approval queue" });
	// The 5 s re-read brings the raised approval in without a reload. (No
	// initial-count assertion: on a slow runner the first tick may already
	// have landed by the time this line runs.)
	await expect(queue.locator("[data-approval-id='ap_fixture_0004']")).toBeVisible();
	await expect(queue.getByTestId("agent-approval")).toHaveCount(3);
});

test("an armed kill switch blocks approving a buy here, with the reason shown", async ({
	page,
}) => {
	const queue = await armKillSwitch(page);
	const buy = queue.locator("[data-approval-id='ap_fixture_0001']");
	await expect(buy.getByTestId("approval-confirm")).toBeDisabled();
	await expect(buy).toContainText("Kill switch armed: this order cannot be approved.");
	await expect(buy.getByRole("button", { name: "Reject", exact: true })).toBeEnabled();
});

test("an armed kill switch never blocks a reduce-only sell or a rejection here", async ({
	page,
}) => {
	await page.route("**/api/v1/paper/approvals/*/approve", (route) =>
		route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				...fixtureAgentApprovals()[1],
				status: "executed",
				next_action: "none",
			}),
		}),
	);
	await page.route("**/api/v1/paper/approvals/*/reject", (route) =>
		route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({ ...APPROVAL, status: "rejected", next_action: "none" }),
		}),
	);
	const queue = await armKillSwitch(page);
	const sell = queue.locator("[data-approval-id='ap_fixture_0002']");
	await expect(sell.getByTestId("approval-confirm")).toBeEnabled();
	await sell.getByTestId("approval-confirm").focus();
	const approveSent = page.waitForRequest("**/api/v1/paper/approvals/*/approve");
	await page.keyboard.down("Space");
	await approveSent;
	await page.keyboard.up("Space");
	await expect(queue.locator("[data-approval-id='ap_fixture_0002']")).toHaveCount(0);

	const buy = queue.locator("[data-approval-id='ap_fixture_0001']");
	await expect(buy.getByRole("button", { name: "Reject", exact: true })).toBeEnabled();
	await buy.getByRole("button", { name: "Reject", exact: true }).click();
	await queue.getByLabel("Why reject this order?").fill("still rejecting while armed");
	const rejectSent = page.waitForRequest("**/api/v1/paper/approvals/*/reject");
	await buy.getByRole("button", { name: "Reject order" }).click();
	await rejectSent;
	await expect(queue.locator("[data-approval-id='ap_fixture_0001']")).toHaveCount(0);
});
