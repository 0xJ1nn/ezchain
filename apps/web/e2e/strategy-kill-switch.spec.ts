// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// One persisted flag has two scopes the API reports. The board's Home Risk card names the
// switch and its state; the risk page spells out the scopes and the manual-order caveat.
// Both must avoid a deployment-wide risk verdict and must keep the caveat visible.

test("released: the home risk card names the switch and /risk names its scopes", async ({
	page,
}) => {
	await page.goto("/");
	const card = page.locator(".card").filter({ has: page.getByRole("heading", { name: "Risk", level: 3 }) });
	await expect(card.getByText("Kill switch")).toBeVisible();
	await expect(card.getByText("Off", { exact: true })).toBeVisible();
	await expect(card).toContainText("Blocks new entries when armed");
	// The whole-picture word is not used as a verdict for this one flag.
	await expect(page.getByText("HALTED", { exact: true })).toHaveCount(0);

	await page.goto("/risk");
	const risk = page.locator("section.panel").filter({ hasText: "Kill switch" }).first();
	await expect(risk).toContainText("global and strategy scope");
	await expect(risk).toContainText("Manual paper orders are entries");
	await expect(risk).toContainText("exits, stops and reduce-only sells still settle");
});

test("armed: the home card reads armed and /risk keeps the manual-order caveat", async ({
	page,
}) => {
	await page.route("**/api/v1/system/kill-switch", async (route) => {
		if (route.request().method() !== "POST") {
			await route.continue();
			return;
		}
		const body = route.request().postDataJSON() as { active: boolean; reason: string };
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				active: body.active,
				reason: body.reason,
				updated_at: "2026-11-13T12:09:00Z",
				scope: "global",
				scopes: ["global", "strategy"],
			}),
		});
	});

	await page.goto("/");
	const control = page.locator(".topbar").getByRole("button", { name: /Kill switch:/ });
	await control.click();
	const dialog = page.getByRole("dialog", { name: "Arm the kill switch?" });
	await dialog.getByLabel("Reason for the operator log").fill("e2e: strategy scope wording");
	await dialog.getByRole("button", { name: "Confirm arm" }).click();

	const card = page.locator(".card").filter({ has: page.getByRole("heading", { name: "Risk", level: 3 }) });
	await expect(card.getByText("Armed", { exact: true })).toBeVisible();
	await expect(page.getByText("HALTED", { exact: true })).toHaveCount(0);

	await page.goto("/risk");
	const risk = page.locator("section.panel").filter({ hasText: "Kill switch" }).first();
	await expect(risk).toContainText("Manual paper orders are entries");
	await expect(risk).toContainText("exits, stops and reduce-only sells still settle");
});
