// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Locator, Page } from "@playwright/test";
import { expect, test } from "./test";

// The agent panel's permission control against the API contract: the current
// mode is the server's answer, Ask and Auto are one immediate write, Bypass is a
// 650 ms hold (and the PIN when one is set), and the red banner is read from the
// saved mode rather than from the click.

type Mode = "ask" | "auto" | "bypass";
type Written = { mode: Mode; pin?: string };

const BYPASS_NOTE =
	"Bypass is on. The agent acts without asking, inside the hard risk rails.";

function json(body: unknown, status = 200) {
	return {
		status,
		contentType: "application/json",
		body: JSON.stringify(body),
	};
}

// The panel on every page reads the mode and the PIN state. `state` is the saved
// server state the mock answers with, so a test asserts what a reload would see.
async function mockAgentApi(
	page: Page,
	options: { mode: Mode; pinSet: boolean; writes?: Written[]; pin?: string },
) {
	const state = { user_id: "alex", mode: options.mode, pin_set: options.pinSet };
	await page.route("**/api/v1/agent/permission-mode", async (route) => {
		const request = route.request();
		if (request.method() === "GET") {
			await route.fulfill(json(state));
			return;
		}
		const body = request.postDataJSON() as Written;
		options.writes?.push(body);
		if (body.mode === "bypass" && options.pinSet) {
			if (!body.pin) {
				await route.fulfill(
					json(
						{
							detail: {
								code: "PERMISSION_PIN_REQUIRED",
								message: "this action needs the PIN set on this account",
								retryable: false,
							},
						},
						403,
					),
				);
				return;
			}
			if (body.pin !== (options.pin ?? "4321")) {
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
		}
		state.mode = body.mode;
		await route.fulfill(json(state));
	});
	await page.route("**/api/v1/agent/pin", async (route) => {
		await route.fulfill(json({ user_id: "alex", set: options.pinSet }));
	});
	await page.route("**/api/v1/paper/limits", async (route) => {
		await route.fulfill(
			json({
				mode: "paper",
				max_order_usd: "2500.00",
				max_position_usd: "5000.00",
				max_daily_loss_usd: "750.00",
			}),
		);
	});
	return state;
}

function modeButton(page: Page, mode: Mode) {
	return page.locator(`#amode button[data-m="${mode}"]`);
}

function bypassDialog(page: Page) {
	return page.getByRole("dialog", { name: "Turn on Bypass?" });
}

function holdButton(page: Page, name: RegExp | string) {
	return page.getByRole("button", { name });
}

// Press and hold a key for `ms` inside the page. Two driver round trips must
// not stretch the gesture: under load the keyup itself took 500 ms and a 180 ms
// release arrived after the 650 ms key had already fired. Running the wait in
// the page keeps the release ahead of the key's own timer, and the events are
// still the ones a person's keyboard sends.
async function hold(button: Locator, ms: number) {
	await button.evaluate(async (node, holdMs) => {
		const el = node as HTMLElement;
		el.focus();
		el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
		await new Promise((resolve) => setTimeout(resolve, holdMs));
		el.dispatchEvent(new KeyboardEvent("keyup", { key: "Enter", bubbles: true }));
	}, ms);
}

test("the segmented control shows the server's mode and writes Ask and Auto at once", async ({
	page,
}) => {
	const writes: Written[] = [];
	await mockAgentApi(page, { mode: "ask", pinSet: false, writes });
	await page.goto("/");

	await expect(modeButton(page, "ask")).toHaveAttribute("aria-pressed", "true");
	await expect(modeButton(page, "auto")).toHaveAttribute("aria-pressed", "false");

	await modeButton(page, "auto").click();
	await expect(modeButton(page, "auto")).toHaveAttribute("aria-pressed", "true");
	await expect(modeButton(page, "ask")).toHaveAttribute("aria-pressed", "false");

	await modeButton(page, "ask").click();
	await expect(modeButton(page, "ask")).toHaveAttribute("aria-pressed", "true");

	expect(writes).toEqual([{ mode: "auto" }, { mode: "ask" }]);
});

test("Bypass confirms nothing on a short hold and sends only after 650 ms", async ({ page }) => {
	const writes: Written[] = [];
	await mockAgentApi(page, { mode: "ask", pinSet: false, writes });
	await page.goto("/");

	await modeButton(page, "bypass").click();
	const dialog = bypassDialog(page);
	await expect(dialog).toBeVisible();
	expect(writes, "opening the dialog writes nothing").toEqual([]);
	await expect(dialog).toContainText("a $2,500 order cap");
	await expect(dialog).toContainText("the $750 daily loss stop");
	// The board names the largest-position rail with no figure.
	await expect(dialog).toContainText("your largest-position limit");
	await expect(dialog).not.toContainText("$5,000");
	// The warning border is red; the title keeps the normal title ink, not amber.
	const title = dialog.getByRole("heading", { name: "Turn on Bypass?" });
	const ink = await page.locator("body").evaluate((el) => getComputedStyle(el).color);
	await expect(title).toHaveCSS("color", ink);

	const confirm = holdButton(page, /hold to turn on bypass/i);
	await hold(confirm, 180);
	await page.waitForTimeout(700);
	expect(writes, "an early release confirms nothing").toEqual([]);
	await expect(dialog).toBeVisible();

	await hold(confirm, 750);
	await expect(dialog).toHaveCount(0);
	await expect(modeButton(page, "bypass")).toHaveAttribute("aria-pressed", "true");
	expect(writes).toEqual([{ mode: "bypass" }]);
});

test("a missing or wrong PIN keeps the dialog open with the API's reason code", async ({
	page,
}) => {
	const writes: Written[] = [];
	await mockAgentApi(page, { mode: "ask", pinSet: true, writes });
	await page.goto("/");

	await modeButton(page, "bypass").click();
	const dialog = bypassDialog(page);
	const pin = dialog.getByLabel("Enter your PIN");
	await expect(pin).toBeVisible();
	await expect(pin).toHaveAttribute("type", "password");

	// A PIN is set, so an empty field is refused by the API, not by the browser.
	await hold(holdButton(page, /hold to turn on bypass/i), 750);
	await expect(dialog).toBeVisible();
	await expect(dialog).toContainText("PERMISSION_PIN_REQUIRED");

	await pin.fill("1234");
	await hold(holdButton(page, /hold to turn on bypass/i), 750);
	await expect(dialog).toBeVisible();
	await expect(dialog).toContainText("PERMISSION_PIN_INVALID");
	await expect(page.getByTestId("bypass-banner")).toHaveCount(0);

	await dialog.getByLabel("Enter your PIN").fill("4321");
	await hold(holdButton(page, /hold to turn on bypass/i), 750);
	await expect(dialog).toHaveCount(0);
	expect(writes).toEqual([
		{ mode: "bypass" },
		{ mode: "bypass", pin: "1234" },
		{ mode: "bypass", pin: "4321" },
	]);
});

test("the red banner is the saved Bypass state and survives the panel closing", async ({
	page,
}) => {
	const writes: Written[] = [];
	await mockAgentApi(page, { mode: "bypass", pinSet: false, writes });
	await page.goto("/");

	const banner = page.getByTestId("bypass-banner");
	await expect(banner).toBeVisible();
	await expect(banner).toContainText(BYPASS_NOTE);

	await page.keyboard.press("Meta+j");
	await expect(banner).toBeHidden();
	await page.keyboard.press("Meta+j");
	await expect(banner).toBeVisible();

	await banner.getByRole("button", { name: "Turn off" }).click();
	await expect(banner).toHaveCount(0);
	await expect(modeButton(page, "ask")).toHaveAttribute("aria-pressed", "true");
	expect(writes).toEqual([{ mode: "ask" }]);
});

test("a fresh read without Bypass shows no banner", async ({ page }) => {
	await mockAgentApi(page, { mode: "ask", pinSet: false });
	await page.goto("/");
	await expect(modeButton(page, "ask")).toHaveAttribute("aria-pressed", "true");
	await expect(page.getByTestId("bypass-banner")).toHaveCount(0);
});

test("a rail the server did not send is named unknown, never a number", async ({ page }) => {
	await mockAgentApi(page, { mode: "ask", pinSet: false });
	// The limits read fails: the dialog must say so, not print a zero.
	await page.route("**/api/v1/paper/limits", (route) =>
		route.fulfill(json({ detail: { code: "UPSTREAM_UNREACHABLE" } }, 503)),
	);
	await page.goto("/");
	await modeButton(page, "bypass").click();
	const dialog = bypassDialog(page);
	await expect(dialog).toContainText("an unknown order cap");
	await expect(dialog).toContainText("the unknown daily loss stop");
	await expect(dialog).toContainText("your largest-position limit");
});
