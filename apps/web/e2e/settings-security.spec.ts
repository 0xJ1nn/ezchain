// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Locator, Page } from "@playwright/test";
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
	options: { pinSet: boolean; writes?: Array<{ method: string; pin: string }> },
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

// Hold a key for `ms` inside the page. Two driver round trips must not stretch
// the gesture: under load the keyup itself took 500 ms and a 180 ms release
// arrived after the 650 ms key had already fired. The page's own timers keep the
// release ahead of the key, and the events are still the keyboard's.
async function hold(button: Locator, ms: number) {
	await button.evaluate(async (node, holdMs) => {
		const el = node as HTMLElement;
		el.focus();
		el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
		await new Promise((resolve) => setTimeout(resolve, holdMs));
		el.dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", bubbles: true }));
	}, ms);
}

test("the PIN is Off by default and saving it needs a held key", async ({ page }) => {
	const writes: Array<{ method: string; pin: string }> = [];
	await mockPinApi(page, { pinSet: false, writes });
	await page.goto("/settings/security");

	await expect(page.getByRole("heading", { name: "Security", level: 1 })).toBeVisible();
	// The board's Security is the section title above the card, and a PIN that is
	// off shows no badge at all: only "Set a PIN".
	await expect(page.getByRole("heading", { name: "Security", level: 2 })).toBeVisible();
	await expect(page.locator("section.panel .panel-head")).toHaveCount(0);
	await expect(page.getByTestId("pin-state")).toHaveCount(0);
	await expect(page.getByRole("button", { name: "Clear" })).toHaveCount(0);
	await expect(page.locator(".panel-foot")).toHaveCount(0);

	await page.getByRole("button", { name: "Set a PIN" }).click();
	const dialog = pinDialog(page);
	await expect(dialog.getByRole("heading", { name: "Set a PIN" })).toBeVisible();
	const field = dialog.getByLabel("New PIN");
	await expect(field).toHaveAttribute("type", "password");

	// The board's four boxes, growing only when a fifth digit is typed.
	const boxes = dialog.locator(".pin span");
	await expect(boxes).toHaveCount(4);
	await field.fill("12345");
	await expect(boxes).toHaveCount(5);
	await field.fill("1234");

	await hold(dialog.getByRole("button", { name: /hold to save pin/i }), 180);
	await page.waitForTimeout(700);
	expect(writes, "an early release saves nothing").toEqual([]);
	await expect(dialog).toBeVisible();

	await hold(dialog.getByRole("button", { name: /hold to save pin/i }), 750);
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

test("changing the PIN needs the new one and a held key", async ({ page }) => {
	const writes: Array<{ method: string; pin: string }> = [];
	await mockPinApi(page, { pinSet: true, writes });
	await page.goto("/settings/security");

	await expect(page.getByTestId("pin-state")).toHaveText("On");
	await page.getByRole("button", { name: "Change" }).click();
	const dialog = pinDialog(page);
	await expect(dialog.getByRole("heading", { name: "Set a PIN" })).toBeVisible();

	await dialog.getByLabel("New PIN").fill("5678");
	await hold(dialog.getByRole("button", { name: /hold to save pin/i }), 750);
	await expect(dialog).toHaveCount(0);
	await expect(page.getByTestId("pin-state")).toHaveText("On");
	expect(writes).toEqual([{ method: "PUT", pin: "5678" }]);
});
