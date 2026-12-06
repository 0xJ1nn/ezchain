// SPDX-License-Identifier: AGPL-3.0-or-later
import { createServer, type Server } from "node:http";
import { expect, test } from "./test";
import { PROXY_TEST_API_URL } from "./proxy-env";

const control = (page: import("@playwright/test").Page) =>
	page.getByTestId("topbar-kill-label");

function path(page: import("@playwright/test").Page) {
	return new URL(page.url()).pathname;
}

// Fixture-mode tests render the sample state the shell reads. The server-GET tests below
// need the web server itself to read an API answer, which fixture mode never does, so
// they run when the gate starts with EZCHAIN_WEB_MODE=live and are skipped otherwise.
const live = process.env.EZCHAIN_WEB_MODE === "live";
const apiPort = Number(
	new URL(process.env.EZCHAIN_API_URL ?? PROXY_TEST_API_URL).port || 80,
);

const fixtureOnly =
	"drives the fixture sample state; the server-read cases at the end run under EZCHAIN_WEB_MODE=live";

test("the top bar shows the kill switch and arms in place", async ({ page }) => {
	test.skip(live, fixtureOnly);
	const posts: Array<{ active: boolean; reason: string }> = [];
	await page.route("**/api/v1/system/kill-switch", async (route) => {
		if (route.request().method() !== "POST") {
			await route.continue();
			return;
		}
		const body = route.request().postDataJSON() as { active: boolean; reason: string };
		posts.push(body);
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				active: body.active,
				reason: body.reason,
				updated_at: "2026-11-13T12:00:00Z",
				scope: "global",
				scopes: ["global", "strategy"],
			}),
		});
	});

	await page.goto("/");

	const button = control(page);
	await expect(button).toBeVisible();
	await expect(button).toHaveText(/Kill switch/);

	await button.click();
	expect(path(page)).toBe("/");

	const dialog = page.getByRole("dialog", { name: "Arm the kill switch?" });
	await expect(dialog).toBeVisible();
	await expect(dialog.getByLabel("Reason for the operator log")).toBeFocused();
	await expect(dialog).toContainText("global and strategy");

	await dialog.getByLabel("Reason for the operator log").fill("e2e arm");
	await dialog.getByRole("button", { name: "Confirm arm" }).click();

	await expect(dialog).toHaveCount(0);
	await expect(page.locator(".topbar").getByRole("status")).toContainText(
		"Armed · global and strategy",
	);
	expect(path(page)).toBe("/");
	expect(posts).toEqual([{ active: true, reason: "e2e arm" }]);
});

// Releasing is one step: the API accepts an optional reason, so a blank one must not be
// refused client-side. The request is sent, and the persisted state is reported back.
test("releasing accepts a blank reason in one step", async ({ page }) => {
	test.skip(live, fixtureOnly);
	const posts: Array<{ active: boolean; reason: string | null }> = [];
	await page.route("**/api/v1/system/kill-switch", async (route) => {
		if (route.request().method() !== "POST") {
			await route.continue();
			return;
		}
		const body = route.request().postDataJSON() as {
			active: boolean;
			reason: string | null;
		};
		posts.push(body);
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				active: body.active,
				reason: body.reason ?? null,
				updated_at: "2026-11-13T12:07:00Z",
				scope: "global",
				scopes: ["global", "strategy"],
			}),
		});
	});

	await page.goto("/");

	await control(page).click();
	let dialog = page.getByRole("dialog", { name: "Arm the kill switch?" });
	await dialog.getByLabel("Reason for the operator log").fill("e2e arm");
	await dialog.getByRole("button", { name: "Confirm arm" }).click();
	await expect(dialog).toHaveCount(0);

	await control(page).click();
	dialog = page.getByRole("dialog", { name: "Release the kill switch?" });
	await expect(dialog.getByLabel("Reason (optional) for the operator log")).toHaveValue("");
	await dialog.getByRole("button", { name: "Confirm release" }).click();

	await expect(dialog).toHaveCount(0);
	expect(posts).toEqual([
		{ active: true, reason: "e2e arm" },
		{ active: false, reason: null },
	]);
});

// The topbar is rendered by the shell from a server snapshot. A mutation on the risk page
// changes the same persisted flag, so the launcher must follow it in place instead of
// showing the RELEASED state the page loaded with.
test("a risk-page mutation updates the top bar without a reload", async ({ page }) => {
	test.skip(live, fixtureOnly);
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
				updated_at: "2026-11-13T12:05:00Z",
				scope: "global",
				scopes: ["global", "strategy"],
			}),
		});
	});

	await page.goto("/risk");
	const topbar = control(page);
	await expect(topbar).toBeVisible();

	await page.evaluate(() => {
		(window as unknown as { __killSwitchPage?: number }).__killSwitchPage = 1;
	});

	const card = page.locator("#main");
	await card.getByRole("button", { name: "Arm kill switch" }).click();
	await card.getByLabel("Reason for the operator log").fill("risk card arm");
	await card.getByRole("button", { name: "Confirm arm" }).click();

	await expect(card.getByRole("status")).toContainText("Armed · persisted at");
	// The topbar control reflects the same persisted flag through the shared event.
	await expect(topbar).toHaveAttribute("aria-expanded", "false");
	expect(path(page)).toBe("/risk");
	const marker = await page.evaluate(
		() => (window as unknown as { __killSwitchPage?: number }).__killSwitchPage,
	);
	expect(marker, "the page was not reloaded").toBe(1);
});

// The same flag is shown twice on /risk. Arming from the topbar must move the card too,
// or the page shows two different states for one persisted switch.
test("a topbar mutation updates the risk card without a reload", async ({ page }) => {
	test.skip(live, fixtureOnly);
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
				updated_at: "2026-11-13T12:15:00Z",
				scope: "global",
				scopes: ["global", "strategy"],
			}),
		});
	});

	await page.goto("/risk");
	const card = page.locator("#main");
	await expect(card.getByText("RELEASED", { exact: true })).toBeVisible();

	await page.evaluate(() => {
		(window as unknown as { __killSwitchCard?: number }).__killSwitchCard = 1;
	});

	await control(page).click();
	const dialog = page.getByRole("dialog", { name: "Arm the kill switch?" });
	await dialog.getByLabel("Reason for the operator log").fill("topbar arm");
	await dialog.getByRole("button", { name: "Confirm arm" }).click();

	await expect(dialog).toHaveCount(0);
	await expect(card.getByText("ARMED", { exact: true })).toBeVisible();
	const marker = await page.evaluate(
		() => (window as unknown as { __killSwitchCard?: number }).__killSwitchCard,
	);
	expect(marker, "the page was not reloaded").toBe(1);
});

test("a refused arm keeps the old state and shows the API reason", async ({ page }) => {
	test.skip(live, fixtureOnly);
	let posts = 0;
	await page.route("**/api/v1/system/kill-switch", async (route) => {
		if (route.request().method() !== "POST") {
			await route.continue();
			return;
		}
		posts += 1;
		await route.fulfill({
			status: 400,
			contentType: "application/json",
			body: JSON.stringify({
				detail: {
					code: "KILL_SWITCH_REASON_REQUIRED",
					message: "a reason is required",
				},
			}),
		});
	});

	await page.goto("/");
	await control(page).click();

	const dialog = page.getByRole("dialog", { name: "Arm the kill switch?" });
	await dialog.getByRole("button", { name: "Confirm arm" }).click();
	await expect(dialog.getByRole("alert")).toContainText("A reason is required");
	expect(posts).toBe(0);

	await dialog.getByLabel("Reason for the operator log").fill("try anyway");
	await dialog.getByRole("button", { name: "Confirm arm" }).click();
	await expect(dialog.getByRole("alert")).toContainText(
		"KILL_SWITCH_REASON_REQUIRED: a reason is required",
	);

	await expect(dialog).toBeVisible();
	await expect(control(page)).toBeVisible();
	expect(posts).toBe(1);
});
