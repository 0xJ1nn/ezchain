// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Page } from "@playwright/test";
import { expect, test } from "./test";

// The alert rules section is a browser component over /api/v1/alerts through the
// Next proxy, so these tests mock the proxy route and exercise create, edit,
// delete, the On/Paused toggle and a reason-coded refusal without a running API.

const RULE = {
	id: "rule-1",
	name: "GLIM pull",
	chain: "solana",
	token_address: "So11111111111111111111111111111111111111112",
	metric: "price_change_pct",
	operator: "below",
	threshold: "-20",
	window_seconds: 300,
	enabled: true,
	cooldown_seconds: 60,
	last_evaluated_at: null,
	last_triggered_at: null,
	created_at: "2026-12-07T11:00:00Z",
	updated_at: "2026-12-07T11:00:00Z",
};

const EVENT = {
	id: "ev-1",
	rule_id: "rule-1",
	status: "failed",
	reason_code: "ALERT_DATA_UNAVAILABLE",
	message: "No market snapshot for solana:So11111111111111111111111111111111111111112; alert not evaluated.",
	observed_value: null,
	threshold: "-20",
	source: null,
	observed_at: null,
	created_at: "2026-12-07T12:00:00Z",
};

async function mockAlerts(
	page: Page,
	options: {
		rules?: unknown[];
		history?: unknown[];
		onPost?: () => { status: number; body: unknown };
		onPatch?: (patch: Record<string, unknown>) => void;
	} = {},
) {
	const rules = options.rules ?? [RULE];
	await page.route("**/api/v1/alerts/rules**", async (route) => {
		const request = route.request();
		const method = request.method();
		const path = new URL(request.url()).pathname;
		if (method === "GET" && path.endsWith("/rules")) {
			await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(rules) });
			return;
		}
		if (method === "POST") {
			const answer = options.onPost?.() ?? {
				status: 201,
				body: { ...RULE, id: "rule-2", name: null, threshold: "0.5", metric: "price_usd", operator: "above" },
			};
			await route.fulfill({
				status: answer.status,
				contentType: "application/json",
				body: JSON.stringify(answer.body),
			});
			return;
		}
		if (method === "PATCH") {
			const patch = request.postDataJSON() as Record<string, unknown>;
			options.onPatch?.(patch);
			await route.fulfill({
				status: 200,
				contentType: "application/json",
				body: JSON.stringify({ ...RULE, ...patch, id: "rule-1" }),
			});
			return;
		}
		if (method === "DELETE") {
			await route.fulfill({
				status: 200,
				contentType: "application/json",
				body: JSON.stringify({ deleted: true }),
			});
			return;
		}
		await route.continue();
	});
	await page.route("**/api/v1/alerts/history**", async (route) => {
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify(options.history ?? [EVENT]),
		});
	});
}

test("the board list shows each rule's sentence, delivery state and reason-coded failure", async ({
	page,
}) => {
	await mockAlerts(page);
	await page.goto("/alerts");

	const rule = page.locator(".myrules .r").first();
	await expect(rule).toBeVisible();
	await expect(rule).toContainText("On");
	await expect(rule).toContainText("change drops by -20% in 5 minutes");
	await expect(rule).toContainText("In-app · failed ALERT_DATA_UNAVAILABLE");
	await expect(rule.getByRole("switch", { name: "Pause alert" })).toHaveAttribute(
		"aria-checked",
		"true",
	);
});

test("a rule is edited and the saved answer replaces the row", async ({ page }) => {
	const patches: Record<string, unknown>[] = [];
	await mockAlerts(page, { onPatch: (patch) => patches.push(patch) });
	await page.goto("/alerts");

	const rule = page.locator(".myrules .r").first();
	await rule.getByRole("button", { name: "Edit" }).click();
	await expect(page.getByRole("heading", { name: "Edit alert" })).toBeVisible();
	await page.getByLabel("Threshold").fill("0.5");
	await page.getByRole("button", { name: "Save alert" }).click();

	await expect(page.getByText("Alert saved.")).toBeVisible();
	await expect(page.locator(".myrules .r").first()).toContainText("0.5");
	// Editing must not silently reset the rule's cooldown (RULE has 60 s).
	expect(patches).toHaveLength(1);
	expect(patches[0].cooldown_seconds).toBe(60);
});

test("a rule is created and then deleted after a second press", async ({ page }) => {
	await mockAlerts(page);
	await page.goto("/alerts");

	await page.getByLabel("Token address").fill("So11111111111111111111111111111111111111112");
	await page.getByLabel("Threshold").fill("0.5");
	await page.getByRole("button", { name: "Create alert" }).click();
	await expect(page.getByText("Alert created.")).toBeVisible();

	const created = page.locator(".myrules .r").filter({ hasText: "rises above 0.5" });
	await expect(created).toBeVisible();
	await created.getByRole("button", { name: "Delete" }).click();
	await expect(created.getByRole("button", { name: "Confirm delete" })).toBeVisible();
	await created.getByRole("button", { name: "Confirm delete" }).click();
	await expect(page.locator(".myrules .r").filter({ hasText: "rises above 0.5" })).toHaveCount(0);
	await expect(page.getByText("Alert deleted.")).toBeVisible();
});

test("the On/Paused toggle patches the rule's enabled state", async ({ page }) => {
	await mockAlerts(page);
	await page.goto("/alerts");

	const rule = page.locator(".myrules .r").first();
	await rule.getByRole("switch", { name: "Pause alert" }).click();
	await expect(page.locator(".myrules .r").first().getByText("Paused")).toBeVisible();
	await expect(
		page.locator(".myrules .r").first().getByRole("switch", { name: "Resume alert" }),
	).toHaveAttribute("aria-checked", "false");
});

test("a refused create shows the API's reason code, not a silent failure", async ({ page }) => {
	await mockAlerts(page, {
		onPost: () => ({
			status: 422,
			body: {
				detail: {
					code: "ALERT_RULE_INVALID",
					message: "threshold must be a finite number",
					retryable: false,
				},
			},
		}),
	});
	await page.goto("/alerts");

	await page.getByLabel("Token address").fill("So11111111111111111111111111111111111111112");
	await page.getByLabel("Threshold").fill("not-a-number");
	await page.getByRole("button", { name: "Create alert" }).click();

	const refusal = page.locator("section.rules").getByRole("alert");
	await expect(refusal).toContainText("ALERT_RULE_INVALID");
	await expect(refusal).toContainText("threshold must be a finite number");
});
