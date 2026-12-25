// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";
import { CONSENT_KEYS } from "../lib/consent";
import {
	BYPASS_CONSENT,
	DISCLAIMER_VERSION,
	FIRST_RUN_INTRO,
	FIRST_RUN_POINTS,
	REVIEW_MARKER,
	RISK_INTRO,
	RISK_NOTICE_POINTS,
	STRATEGY_CONSENT,
} from "../lib/disclaimer";

// The notices are generated from DISCLAIMER.md. These cases prove the app renders
// that text, that the first-run notice is held rather than clicked, and that the
// acceptance is recorded with its version and time.

test.describe("first run", () => {
	test.use({ firstRunNotice: true });

	test("the first-run notice holds the canonical text and records its version", async ({
		page,
	}) => {
		await page.goto("/");

		const dialog = page.locator("#dialog-firstrun");
		await expect(dialog).toBeVisible();
		await expect(dialog).toContainText(FIRST_RUN_INTRO);
		for (const point of FIRST_RUN_POINTS) await expect(dialog).toContainText(point);
		// The maintainer/lawyer marker stays in DISCLAIMER.md; it is never shown.
		await expect(dialog).not.toContainText(REVIEW_MARKER);

		// A click is not the consent gesture: the held key is.
		const hold = dialog.getByRole("button", { name: /Hold to continue/ });
		await hold.click();
		await expect(dialog).toBeVisible();

		await hold.focus();
		await page.keyboard.down("Space");
		await page.waitForTimeout(800);
		await page.keyboard.up("Space");
		await expect(dialog).toBeHidden();

		const record = await page.evaluate(
			(key) => window.localStorage.getItem(key),
			CONSENT_KEYS.firstRun,
		);
		expect(record).not.toBeNull();
		const parsed = JSON.parse(record ?? "{}") as { version?: string; acceptedAt?: string };
		expect(parsed.version).toBe(DISCLAIMER_VERSION);
		expect(parsed.acceptedAt).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/);

		await page.goto("/");
		await expect(page.locator("#dialog-firstrun")).toBeHidden();
	});
});

test("the side-menu risk notice renders the canonical text", async ({ page }) => {
	await page.goto("/");
	await page.locator("button[data-dialog='risk']").click();

	const dialog = page.locator("#dialog-risk");
	await expect(dialog).toBeVisible();
	await expect(dialog).toContainText(RISK_INTRO);
	for (const point of RISK_NOTICE_POINTS) await expect(dialog).toContainText(point);
	await expect(dialog).not.toContainText(REVIEW_MARKER);
});

test("strategy and Bypass dialogs read the same consent source", async ({ page }) => {
	await page.goto("/settings?strategy");
	const strategy = page.locator("#dialog-strategy");
	await expect(strategy).toBeVisible();
	await expect(strategy).toContainText(STRATEGY_CONSENT);
	await expect(strategy).not.toContainText(REVIEW_MARKER);

	// The strategy hold records the consent before the dialog closes; a click
	// records nothing and leaves it open.
	const hold = strategy.getByRole("button", { name: /Hold to accept/ });
	await hold.click();
	await expect(strategy).toBeVisible();
	expect(
		await page.evaluate((key) => window.localStorage.getItem(key), CONSENT_KEYS.strategy),
	).toBeNull();

	await hold.focus();
	// Held until the dialog answers: a fixed wait can end before a busy page's hold timer.
	await page.keyboard.down("Space");
	await expect(strategy).toBeHidden();
	await page.keyboard.up("Space");

	const record = await page.evaluate(
		(key) => window.localStorage.getItem(key),
		CONSENT_KEYS.strategy,
	);
	expect(record).not.toBeNull();
	const parsed = JSON.parse(record ?? "{}") as { version?: string; acceptedAt?: string };
	expect(parsed.version).toBe(DISCLAIMER_VERSION);
	expect(parsed.acceptedAt).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/);

	await page.goto("/settings");
	await page.locator("button[data-dialog='bypass']").click();
	const bypass = page.locator("#dialog-bypass");
	await expect(bypass).toBeVisible();
	await expect(bypass).toContainText(BYPASS_CONSENT);
	await expect(bypass).not.toContainText(REVIEW_MARKER);
	// The warn frame recolours only the border, as on the board; the dialog text
	// keeps the page colour instead of the generic warn amber.
	const dlgColor = await bypass
		.locator(".dlg")
		.evaluate((el) => getComputedStyle(el).color);
	const bodyColor = await page.locator("body").evaluate((el) => getComputedStyle(el).color);
	expect(dlgColor).toBe(bodyColor);
});
