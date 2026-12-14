// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// An irreversible approval must be reachable without a pointer. The hold is a
// deliberate 650 ms commitment: a tap or a short key press confirms nothing.

test("the approval card confirms on a held key and ignores a short press", async ({ page }) => {
	await page.goto("/components");

	const card = page.getByTestId("approval-card");
	await expect(card).toBeVisible();
	const approve = card.getByRole("button", { name: /hold to approve/i });
	await expect(approve).toHaveAttribute("aria-keyshortcuts", "Space Enter");

	// Hold timing runs on the page clock, not wall-clock waits, so a busy
	// runner cannot stretch a 180 ms press past the 650 ms hold. Under
	// page.clock an event's timeStamp is the fake performance.now() when
	// its handler reads it, so advancing the clock between down and up is
	// the press's real held duration.
	await approve.focus();
	await page.clock.install({ time: new Date("2026-01-01T00:00:00Z") });
	await page.clock.pauseAt(new Date("2026-01-01T00:01:00Z"));

	await page.keyboard.down("Space");
	await page.clock.runFor(180);
	await page.keyboard.up("Space");
	await page.clock.runFor(500);
	await page.clock.resume();
	await expect(card).not.toContainText("Approved");

	await approve.focus();
	await page.clock.pauseAt(new Date("2026-01-01T00:02:00Z"));
	await page.keyboard.down("Enter");
	await page.clock.runFor(800);
	await page.clock.resume();
	await expect(card).toContainText("Approved", { timeout: 3000 });
	await page.keyboard.up("Enter");
});

test("the approval card exposes its risk and reason as text", async ({ page }) => {
	await page.goto("/components");
	const card = page.getByTestId("approval-card");
	await expect(card.getByText("Risk", { exact: true })).toBeVisible();
	await expect(card.getByText("Why", { exact: true })).toBeVisible();
	await expect(card.getByRole("button", { name: /cancel/i })).toBeVisible();
});

test("the approval key follows the Confirm with setting", async ({ page }) => {
	await page.goto("/components");
	await page.evaluate(() => localStorage.setItem("ez-confirm", "double"));
	await page.reload();
	const card = page.getByTestId("approval-card");
	const approve = card.getByTestId("approval-confirm");
	await expect(approve).toHaveAttribute("aria-label", "Double-tap to approve");
	await approve.click();
	await expect(approve).toHaveAttribute("aria-label", "Tap again to approve");
	await approve.click();
	await expect(card).toContainText("Approved");
});
