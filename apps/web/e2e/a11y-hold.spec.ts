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

	await approve.focus();
	await page.keyboard.down("Space");
	await page.waitForTimeout(180);
	await page.keyboard.up("Space");
	await expect(card).not.toContainText("Approved");

	await approve.focus();
	await page.keyboard.down("Enter");
	await expect(card).toContainText("Approved", { timeout: 3000 });
	await page.keyboard.up("Enter");
});

test("the approval card exposes its risk and reason as text", async ({ page }) => {
	await page.goto("/components");
	const card = page.getByTestId("approval-card");
	await expect(card.getByText("Risk", { exact: true })).toBeVisible();
	await expect(card.getByText("Why", { exact: true })).toBeVisible();
	await expect(card.getByRole("button", { name: /cancel/i })).toBeVisible();
	// The server's choice findings are rows with their reason code, kept apart from
	// the agent's own words, and they never add a second confirmation.
	const warnings = card.getByTestId("approval-warnings");
	await expect(warnings).toContainText("POSITION_LIMIT");
	await expect(warnings).toContainText("Position size would exceed the configured limit.");
	await expect(warnings).toContainText("PRICE_IMPACT_TOO_HIGH");
	const warningBox = (await warnings.boundingBox())!;
	const whyBox = (await card.getByText("Why", { exact: true }).boundingBox())!;
	expect(warningBox.y + warningBox.height).toBeLessThanOrEqual(whyBox.y);
});

test("the approval key follows the Confirm with setting", async ({ page }) => {
	await page.goto("/components");
	await page.evaluate(() => localStorage.setItem("ez-confirm", "double"));
	await page.reload();
	const card = page.getByTestId("approval-card");
	const approve = card.getByTestId("approval-confirm");
	await expect(approve).toHaveAttribute("aria-label", "Double-tap to approve");
	// Two quick taps approve in double mode; in hold mode neither tap is a hold. The
	// intermediate armed label is not asserted because its 2 s window is the gesture's
	// own timer, not a test clock.
	await approve.click();
	await approve.click();
	await expect(card).toContainText("Approved");
});
