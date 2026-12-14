// SPDX-License-Identifier: AGPL-3.0-or-later
import { fixtureAgentApprovals } from "../lib/agent-fixtures";
import { expect, test } from "./test";

const APPROVAL = fixtureAgentApprovals()[0];

test("the agent page lists the session tail, the approval queue and the settings", async ({
	page,
}) => {
	await page.goto("/agent?session=ses_fixture_0001");
	await expect(page.getByRole("heading", { name: "Agent", level: 1 })).toBeVisible();
	// The board's sessions list: the one named session as one row, no attach form.
	await expect(page.getByTestId("session-row")).toContainText("ses_fixt");
	await expect(page.getByLabel("Session id")).toHaveCount(0);
	await expect(page.getByText("Attach")).toHaveCount(0);
	await expect(page.getByTestId("agent-trace").locator(".wf")).toHaveCount(4);
	await expect(page.getByText("View state")).toHaveCount(0);
	// The approval queue across agents.
	await expect(page.getByRole("region", { name: "Approval queue" }).getByText("2 pending · 3 total")).toBeVisible();
	await expect(page.getByTestId("agent-approval")).toHaveCount(2);
	// A sell order's key names its own side, never "Approve buy" (#848 review).
	const sellCard = page.getByTestId("agent-approval-card-ap_fixture_0002");
	await expect(sellCard.getByRole("button", { name: "Approve sell" })).toBeVisible();
	await expect(sellCard.getByRole("button", { name: "Approve buy" })).toHaveCount(0);
	// Settings: the permission mode, the model catalog, the bucket and the tool surface.
	await expect(
		page.getByRole("group", { name: "Agent permission mode" }).getByRole("button", { name: "Ask" }),
	).toHaveAttribute("aria-pressed", "true");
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
	const trace = page.getByTestId("agent-trace");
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
	const card = page.locator(`[data-approval-id='${APPROVAL.id}']`);
	const sent = page.waitForRequest("**/api/v1/paper/approvals/*/approve");
	await card.getByTestId("approval-confirm").focus();
	await page.keyboard.down("Space");
	await sent;
	await page.keyboard.up("Space");
	await expect(card.getByRole("alert")).toContainText("APPROVAL_EXPIRED");
	await expect(card.getByRole("alert")).toContainText("the approval window has passed");
});
