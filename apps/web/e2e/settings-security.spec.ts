// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Page } from "@playwright/test";
import { expect, test } from "./test";

// Settings → Security: the optional PIN is off by default, setting and clearing
// it are 650 ms holds, and the value is never echoed back or kept in the browser.

function json(body: unknown, status = 200) {
	return {
		status,
		contentType: "application/json",
		body: JSON.stringify(body),
	};
}

async function mockPinApi(
	page: Page,
	options: { pinSet: boolean; current?: string; writes?: Array<{ method: string; pin: string }> },
) {
	let pinSet = options.pinSet;
	await page.route("**/api/v1/agent/pin", async (route) => {
		const request = route.request();
		if (request.method() === "GET") {
			await route.fulfill(json({ user_id: "alex", set: pinSet }));
			return;
		}
		const body = request.postDataJSON() as { pin: string };
		options.writes?.push({ method: request.method(), pin: body.pin });
		if (request.method() === "DELETE") {
			if (body.pin !== (options.current ?? "1234")) {
				await route.fulfill(
					json(
						{
							detail: {
								code: "PERMISSION_PIN_INVALID",
								message: "the PIN did not match",
								retryable: false,
							},
						},
						403,
					),
				);
				return;
			}
			pinSet = false;
			await route.fulfill(json({ user_id: "alex", set: false, code: "PERMISSION_PIN_CLEARED" }));
			return;
		}
		pinSet = true;
		await route.fulfill(json({ user_id: "alex", set: true, code: "PERMISSION_PIN_SET" }));
	});
	// The docked agent panel reads the mode too; answer it so it stays quiet.
	await page.route("**/api/v1/agent/permission-mode", async (route) => {
		await route.fulfill(json({ user_id: "alex", mode: "ask", pin_set: pinSet }));
	});
}

function pinDialog(page: Page) {
	return page.getByRole("dialog", { name: /PIN/ });
}

async function hold(page: Page, button: ReturnType<Page["getByRole"]>, ms: number) {
	await button.focus();
	await page.keyboard.down("Enter");
	await page.waitForTimeout(ms);
	await page.keyboard.up("Enter");
}

test("the PIN is Off by default and saving it needs a held key", async ({ page }) => {
	const writes: Array<{ method: string; pin: string }> = [];
	await mockPinApi(page, { pinSet: false, writes });
	await page.goto("/settings/security");

	await expect(page.getByRole("heading", { name: "Security", level: 1 })).toBeVisible();
	await expect(page.getByTestId("pin-state")).toHaveText("Off");

	await page.getByRole("button", { name: "Set a PIN" }).click();
	const dialog = pinDialog(page);
	await expect(dialog.getByRole("heading", { name: "Set a PIN" })).toBeVisible();
	const field = dialog.getByLabel("New PIN");
	await expect(field).toHaveAttribute("type", "password");

	await field.fill("1234");
	await hold(page, dialog.getByRole("button", { name: /hold to save pin/i }), 180);
	await page.waitForTimeout(700);
	expect(writes, "an early release saves nothing").toEqual([]);
	await expect(dialog).toBeVisible();

	await hold(page, dialog.getByRole("button", { name: /hold to save pin/i }), 750);
	await expect(dialog).toHaveCount(0);
	await expect(page.getByTestId("pin-state")).toHaveText("On");
	expect(writes).toEqual([{ method: "PUT", pin: "1234" }]);

	// The PIN is never written into browser storage and never read back.
	const stored = await page.evaluate(() =>
		JSON.stringify({ local: { ...localStorage }, session: { ...sessionStorage } }),
	);
	expect(stored).not.toContain("1234");
	await page.getByRole("button", { name: "Change" }).click();
	await expect(pinDialog(page).getByLabel("New PIN")).toHaveValue("");
});

test("clearing the PIN needs the current one and a held key", async ({ page }) => {
	const writes: Array<{ method: string; pin: string }> = [];
	await mockPinApi(page, { pinSet: true, current: "1234", writes });
	await page.goto("/settings/security");

	await expect(page.getByTestId("pin-state")).toHaveText("On");
	await page.getByRole("button", { name: "Clear" }).click();
	const dialog = pinDialog(page);
	await expect(dialog.getByRole("heading", { name: "Clear PIN" })).toBeVisible();

	await dialog.getByLabel("Current PIN").fill("0000");
	await hold(page, dialog.getByRole("button", { name: /hold to clear pin/i }), 750);
	await expect(dialog).toBeVisible();
	await expect(dialog).toContainText("PERMISSION_PIN_INVALID");
	await expect(page.getByTestId("pin-state")).toHaveText("On");

	await dialog.getByLabel("Current PIN").fill("1234");
	await hold(page, dialog.getByRole("button", { name: /hold to clear pin/i }), 750);
	await expect(dialog).toHaveCount(0);
	await expect(page.getByTestId("pin-state")).toHaveText("Off");
	expect(writes).toEqual([
		{ method: "DELETE", pin: "0000" },
		{ method: "DELETE", pin: "1234" },
	]);
});
