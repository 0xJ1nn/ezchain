// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test, type Page } from "./test";

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const TRADE_URL = `/trade?chain=solana&token=${BONK_MINT}`;
const SETTINGS_URL = "/settings/general";

function filledOrder(id: string) {
	return {
		id,
		chain: "solana",
		token_address: BONK_MINT,
		side: "buy",
		amount_usd: "100",
		status: "filled",
		reason: null,
		quote_kind: "jupiter",
		created_at: "2026-11-09T10:00:00Z",
		filled_at: "2026-11-09T10:00:01Z",
	};
}

/** Count the paper orders the key actually posts; the fill stamp is API truth, not decoration. */
async function countOrders(page: Page) {
	const posted: Record<string, unknown>[] = [];
	await page.route("**/api/v1/paper/orders", async (route) => {
		posted.push(route.request().postDataJSON() as Record<string, unknown>);
		await route.fulfill({
			status: 201,
			contentType: "application/json",
			body: JSON.stringify(filledOrder(`ord_confirm_${posted.length}`)),
		});
	});
	return posted;
}

async function chooseMode(page: Page, name: string) {
	await page.goto(SETTINGS_URL);
	await page.getByRole("button", { name, exact: true }).click();
}

test("hold: 650 ms sends, an early release does not", async ({ page }) => {
	const posted = await countOrders(page);
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await expect(key).toContainText("Hold to buy");

	await key.scrollIntoViewIfNeeded();
	const box = (await key.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);

	// Hold timing runs on the page clock, not wall-clock waits, so a busy
	// runner cannot stretch a 250 ms press past the 650 ms hold (or shrink
	// an 800 ms hold under it). Under page.clock an event's timeStamp is
	// the fake performance.now() when its handler reads it, so advancing
	// the clock between down and up is the press's real held duration.
	await page.clock.install({ time: new Date("2026-01-01T00:00:00Z") });
	await page.clock.pauseAt(new Date("2026-01-01T00:01:00Z"));

	// Released before the hold completes: nothing is posted.
	await page.mouse.down();
	await page.clock.runFor(250);
	await page.mouse.up();
	await page.clock.runFor(500);
	await page.clock.resume();
	await page.waitForTimeout(500);
	expect(posted).toHaveLength(0);

	// Held past 650 ms: exactly one order and the fill stamp.
	await page.clock.pauseAt(new Date("2026-01-01T00:02:00Z"));
	await page.mouse.down();
	await page.clock.runFor(800);
	await page.mouse.up();
	await page.clock.resume();
	await expect(page.getByTestId("fill-stamp")).toBeVisible();
	expect(posted).toHaveLength(1);
});

test("hold: a short pointer press released while the page is blocked does not send", async ({ page }) => {
	const posted = await countOrders(page);
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await expect(key).toContainText("Hold to buy");

	await key.scrollIntoViewIfNeeded();
	const box = (await key.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await page.mouse.down();
	await page.waitForTimeout(200);
	// Block the main thread well past the 650 ms hold time. The evaluate is not
	// awaited yet: it only resolves once the loop ends, by design.
	const blocking = page.evaluate(() => {
		const end = Date.now() + 1500;
		while (Date.now() < end) {
			// Busy loop: the release below is queued while the page cannot run.
		}
	});
	await page.mouse.up();
	await blocking;
	await page.waitForTimeout(500);
	expect(posted).toHaveLength(0);
});

test("hold: a short Space press released while the page is blocked does not send", async ({ page }) => {
	const posted = await countOrders(page);
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await expect(key).toContainText("Hold to buy");

	await key.focus();
	await page.keyboard.down("Space");
	await page.waitForTimeout(200);
	// Block the main thread well past the 650 ms hold time. The evaluate is not
	// awaited yet: it only resolves once the loop ends, by design.
	const blocking = page.evaluate(() => {
		const end = Date.now() + 1500;
		while (Date.now() < end) {
			// Busy loop: the release below is queued while the page cannot run.
		}
	});
	await page.keyboard.up("Space");
	await blocking;
	await page.waitForTimeout(500);
	expect(posted).toHaveLength(0);
});

test("hold time follows the Settings choice", async ({ page }) => {
	const posted = await countOrders(page);
	await page.goto(SETTINGS_URL);
	await page.getByTestId("confirm-hold-ms-400").click();
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await expect(key).toContainText("Hold to buy");

	// The note under the key quotes the chosen time, not the 650 ms default.
	await expect(page.locator(".panel-foot").filter({ hasText: "Confirm with" })).toContainText(
		"A trade sends after 400 ms of holding.",
	);

	await key.scrollIntoViewIfNeeded();
	const box = (await key.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await page.mouse.down();
	// Past the chosen 400 ms, short of the 650 ms default.
	await page.waitForTimeout(500);
	await page.mouse.up();
	await expect(page.getByTestId("fill-stamp")).toBeVisible();
	expect(posted).toHaveLength(1);
});

test("the ticket note follows the board's wording, never a held gesture", async ({ page }) => {
	await chooseMode(page, "Slide");
	await page.goto(TRADE_URL);
	await expect(page.getByTestId("hold-submit")).toContainText("Slide to buy");

	const note = page.locator(".panel-foot").filter({ hasText: "Confirm with" });
	await expect(note).toContainText("Hold, don't tap (the default).");
	await expect(note).toContainText(
		"Settings → General → Confirm with can make it a double tap, a slide or a single tap; the key and its label follow.",
	);
	await expect(note).not.toContainText("held gesture");
});

test("double tap: the first tap arms for 2 s, the second sends", async ({ page }) => {
	const posted = await countOrders(page);
	await chooseMode(page, "Double tap");
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await expect(key).toContainText("Double-tap to buy");

	await key.click();
	await expect(key).toContainText("Tap again to buy");
	expect(posted).toHaveLength(0);
	await key.click();
	await expect(page.getByTestId("fill-stamp")).toBeVisible();
	expect(posted).toHaveLength(1);
});

test("double tap: the arm lapses after 2 s", async ({ page }) => {
	const posted = await countOrders(page);
	await chooseMode(page, "Double tap");
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await expect(key).toContainText("Double-tap to buy");

	await key.click();
	await expect(key).toContainText("Tap again to buy");
	await page.waitForTimeout(2150);
	await expect(key).toContainText("Double-tap to buy");
	await key.click();
	await page.waitForTimeout(300);
	expect(posted).toHaveLength(0);
});

test("slide: a short drag springs home, a drag past 92 % sends", async ({ page }) => {
	const posted = await countOrders(page);
	await chooseMode(page, "Slide");
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await expect(key).toContainText("Slide to buy");

	await key.scrollIntoViewIfNeeded();
	const keyBox = (await key.boundingBox())!;
	const knobBox = (await page.getByTestId("hold-submit-knob").boundingBox())!;
	const y = knobBox.y + knobBox.height / 2;

	// Halfway: no act, and the knob glides home.
	await page.mouse.move(knobBox.x + knobBox.width / 2, y);
	await page.mouse.down();
	await page.mouse.move(keyBox.x + keyBox.width / 2, y, { steps: 8 });
	await page.mouse.up();
	await page.waitForTimeout(700);
	expect(posted).toHaveLength(0);

	// Past 92 % of the well.
	await key.scrollIntoViewIfNeeded();
	const rested = (await page.getByTestId("hold-submit-knob").boundingBox())!;
	await page.mouse.move(rested.x + rested.width / 2, y);
	await page.mouse.down();
	await page.mouse.move(keyBox.x + keyBox.width - 4, y, { steps: 12 });
	await page.mouse.up();
	await expect(page.getByTestId("fill-stamp")).toBeVisible();
	expect(posted).toHaveLength(1);
});

test("slide: arrow keys move the knob and Enter sends", async ({ page }) => {
	const posted = await countOrders(page);
	await chooseMode(page, "Slide");
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await expect(key).toContainText("Slide to buy");

	await key.focus();
	await key.press("ArrowRight");
	await key.press("ArrowRight");
	await expect(key).toHaveAttribute("style", /--x: [1-9]/);
	expect(posted).toHaveLength(0);
	await key.press("Enter");
	await expect(page.getByTestId("fill-stamp")).toBeVisible();
	expect(posted).toHaveLength(1);
});

test("the label keeps the board's computed weight and size in every mode", async ({ page }) => {
	// Measured on the pinned board (9fb2b400, the <b id="golab"> inside #buy): the label
	// computes bolder than its key, 900 over the 600 key in hold, double and tap, and
	// 700 over the 500 slide key. The size is 15px in every mode.
	for (const [mode, weight] of [
		["hold", "900"],
		["double", "900"],
		["slide", "700"],
		["tap", "900"],
	] as const) {
		await page.goto(TRADE_URL);
		await page.evaluate((m) => localStorage.setItem("ez-confirm", m), mode);
		await page.reload();
		const label = page.getByTestId("hold-submit").locator("span").first();
		await expect(label).toHaveCSS("font-weight", weight);
		await expect(label).toHaveCSS("font-size", "15px");
	}
});

test("the buy key keeps the board's label colour and shadow in both themes", async ({ page }) => {
	// Measured on the pinned board (9fb2b400): the green Buy key is the board's
	// .btn.buy, so its label is --on-accent and its shadow is the white top inset,
	// the dark bottom inset and the green lift. The light rim regressed once, so
	// both themes are pinned here for the three modes that use the solid key.
	const board = [
		["dark", "hold", "rgb(4, 19, 13)", "rgba(255, 255, 255, 0.38) 0px 1px 0px 0px inset, rgba(0, 0, 0, 0.12) 0px -1px 0px 0px inset, rgb(46, 230, 160) 0px 8px 22px -12px"],
		["dark", "double", "rgb(4, 19, 13)", "rgba(255, 255, 255, 0.38) 0px 1px 0px 0px inset, rgba(0, 0, 0, 0.12) 0px -1px 0px 0px inset, rgb(46, 230, 160) 0px 8px 22px -12px"],
		["dark", "tap", "rgb(4, 19, 13)", "rgba(255, 255, 255, 0.38) 0px 1px 0px 0px inset, rgba(0, 0, 0, 0.12) 0px -1px 0px 0px inset, rgb(46, 230, 160) 0px 8px 22px -12px"],
		["light", "hold", "rgb(255, 255, 255)", "rgba(255, 255, 255, 0.38) 0px 1px 0px 0px inset, rgba(0, 0, 0, 0.12) 0px -1px 0px 0px inset, rgb(7, 138, 95) 0px 8px 22px -12px"],
		["light", "double", "rgb(255, 255, 255)", "rgba(255, 255, 255, 0.38) 0px 1px 0px 0px inset, rgba(0, 0, 0, 0.12) 0px -1px 0px 0px inset, rgb(7, 138, 95) 0px 8px 22px -12px"],
		["light", "tap", "rgb(255, 255, 255)", "rgba(255, 255, 255, 0.38) 0px 1px 0px 0px inset, rgba(0, 0, 0, 0.12) 0px -1px 0px 0px inset, rgb(7, 138, 95) 0px 8px 22px -12px"],
	] as const;
	await page.goto(TRADE_URL);
	for (const [theme, mode, labelColour, shadow] of board) {
		await page.evaluate(
			([t, m]) => {
				localStorage.setItem("ezchain.theme", t);
				localStorage.setItem("ez-confirm", m);
			},
			[theme, mode],
		);
		await page.reload();
		await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
		const key = page.getByTestId("hold-submit");
		await expect(key.locator("span").first()).toHaveCSS("color", labelColour);
		await expect(key).toHaveCSS("box-shadow", shadow);
	}
});

test("at phone width every mode's label fits, as it does on the board", async ({ page }) => {
	// Measured on the pinned board (9fb2b400) at 390x844: the Buy key is 324px and
	// every mode's label fits. The web ticket must not ellipsize where the board does not.
	await page.setViewportSize({ width: 390, height: 844 });
	for (const mode of ["hold", "double", "slide", "tap"] as const) {
		await page.goto(TRADE_URL);
		await page.evaluate((m) => localStorage.setItem("ez-confirm", m), mode);
		await page.reload();
		const label = page.getByTestId("hold-submit").locator("span").first();
		await expect(label).toBeVisible();
		const overflow = await label.evaluate((el) => el.scrollWidth - el.clientWidth);
		expect(overflow, `${mode} label is truncated at 390`).toBeLessThanOrEqual(0);
	}
});

test("single tap is selectable only through the warning dialog", async ({ page }) => {
	const posted = await countOrders(page);
	await page.goto(SETTINGS_URL);
	await page.getByTestId("confirm-mode-tap").click();

	const dialog = page.getByTestId("confirm-tap-dialog");
	await expect(dialog).toBeVisible();
	await expect(dialog).toContainText("Confirm with a single tap?");
	await expect(dialog).toContainText("A stray tap or a press in your pocket can place a trade.");
	await expect(dialog).toContainText("You can switch back in Settings → General at any time.");
	await expect(page.getByTestId("confirm-mode-hold")).toHaveAttribute("aria-pressed", "true");

	// Closing the warning leaves the mode alone.
	await dialog.getByRole("button", { name: "Close" }).click();
	await expect(dialog).toHaveCount(0);
	await expect(page.getByTestId("confirm-mode-hold")).toHaveAttribute("aria-pressed", "true");

	// The dialog's own confirm key is the way through.
	await page.getByTestId("confirm-mode-tap").click();
	await expect(dialog).toBeVisible();
	const accept = page.getByTestId("confirm-tap-accept");
	await expect(accept).toContainText("Hold to switch to single tap");
	const box = (await accept.boundingBox())!;
	await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
	await page.mouse.down();
	await page.waitForTimeout(800);
	await page.mouse.up();
	await expect(dialog).toHaveCount(0);
	await expect(page.getByTestId("confirm-mode-tap")).toHaveAttribute("aria-pressed", "true");

	// One press of the Buy key now sends.
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await expect(key).toContainText("Buy $100.00 of BONK");
	await key.click();
	await expect(page.getByTestId("fill-stamp")).toBeVisible();
	expect(posted).toHaveLength(1);
});

test("?confirm= overrides the stored choice, and a bad value falls back to it", async ({ page }) => {
	await page.goto(TRADE_URL);
	await page.evaluate(() => localStorage.setItem("ez-confirm", "tap"));
	await page.goto(`${TRADE_URL}&confirm=double`);
	await expect(page.getByTestId("hold-submit")).toContainText("Double-tap to buy");
	// The stored choice is tap, so falling back to it is visibly not the hold default.
	await page.goto(`${TRADE_URL}&confirm=bogus`);
	await expect(page.getByTestId("hold-submit")).toContainText("Buy $100.00 of BONK");
});

test("a bad stored confirm choice reads as hold", async ({ page }) => {
	await page.goto(TRADE_URL);
	await page.evaluate(() => localStorage.setItem("ez-confirm", "legacy"));
	await page.reload();
	const key = page.getByTestId("hold-submit");
	await expect(key).toHaveAttribute("data-confirm", "hold");
	await expect(key).toContainText("Hold to buy");
});

test("keyboard: a held Space sends after the hold", async ({ page }) => {
	const posted = await countOrders(page);
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await key.focus();
	await page.keyboard.down("Space");
	await page.waitForTimeout(800);
	await page.keyboard.up("Space");
	await expect(page.getByTestId("fill-stamp")).toBeVisible();
	expect(posted).toHaveLength(1);
});

test("keyboard: Enter arms and confirms a double tap", async ({ page }) => {
	const posted = await countOrders(page);
	await chooseMode(page, "Double tap");
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await key.focus();
	await key.press("Enter");
	await expect(key).toContainText("Tap again to buy");
	await key.press("Enter");
	await expect(page.getByTestId("fill-stamp")).toBeVisible();
	expect(posted).toHaveLength(1);
});

test("keyboard: Space sends in single tap", async ({ page }) => {
	const posted = await countOrders(page);
	await page.goto(TRADE_URL);
	await page.evaluate(() => localStorage.setItem("ez-confirm", "tap"));
	await page.reload();
	const key = page.getByTestId("hold-submit");
	await expect(key).toContainText("Buy $100.00 of BONK");
	await key.focus();
	await key.press("Space");
	await expect(page.getByTestId("fill-stamp")).toBeVisible();
	expect(posted).toHaveLength(1);
});

test("slide: a second key or click inside the home window confirms once", async ({ page }) => {
	const posted = await countOrders(page);
	await chooseMode(page, "Slide");
	await page.goto(TRADE_URL);
	const key = page.getByTestId("hold-submit");
	await expect(key).toContainText("Slide to buy");

	await key.focus();
	// One gesture: the knob reaches the end and confirms, then a second key press
	// and a pointer click land inside the 500 ms glide home. Everything is fired in
	// one turn, before a render could clear the window or disable the key.
	await key.evaluate((el) => {
		const fire = (type: string, init: KeyboardEventInit | PointerEventInit) => {
			const event = type.startsWith("key")
				? new KeyboardEvent(type, { bubbles: true, cancelable: true, ...init })
				: new PointerEvent(type, { bubbles: true, cancelable: true, ...init });
			el.dispatchEvent(event);
		};
		fire("keydown", { key: "End" });
		fire("keydown", { key: "Enter" });
		fire("keydown", { key: " " });
		fire("pointerdown", { pointerId: 1, clientX: 400 });
		fire("pointerup", { pointerId: 1, clientX: 400 });
	});

	await expect(page.getByTestId("fill-stamp")).toBeVisible();
	expect(posted).toHaveLength(1);
});

test("the single-tap warning traps focus and restores it on close", async ({ page }) => {
	await page.goto(SETTINGS_URL);
	const tap = page.getByTestId("confirm-mode-tap");
	await tap.click();
	const dialog = page.getByTestId("confirm-tap-dialog");
	await expect(dialog).toBeVisible();

	// The controls behind the warning are inert.
	expect(
		await page.getByTestId("confirm-mode-hold").evaluate((el) => el.closest("[inert]") !== null),
	).toBe(true);

	const close = dialog.getByRole("button", { name: "Close" });
	const accept = page.getByTestId("confirm-tap-accept");
	await page.keyboard.press("Tab");
	await expect(close).toBeFocused();
	await page.keyboard.press("Tab");
	await expect(accept).toBeFocused();
	await page.keyboard.press("Tab");
	await expect(close).toBeFocused();
	await page.keyboard.press("Shift+Tab");
	await expect(accept).toBeFocused();

	// Escape closes and returns focus to the option that opened it.
	await page.keyboard.press("Escape");
	await expect(dialog).toHaveCount(0);
	await expect(tap).toBeFocused();
});

test("the migrated hold keys keep main's label weight", async ({ page }) => {
	// origin/main renders each label as a <b> inside a 500 .btn, so it computes 700.
	// The setting changes the gesture, not the label style.
	await page.goto("/components");
	await expect(page.getByTestId("approval-confirm").locator("span").first()).toHaveCSS("font-weight", "700");

	await page.goto("/exits");
	await expect(page.getByTestId("exits-save").locator("span").first()).toHaveCSS("font-weight", "700");

	await page.goto("/settings");
	await page.getByRole("button", { name: "Bypass consent" }).click();
	await expect(page.getByTestId("bypass-confirm").locator("span").first()).toHaveCSS("font-weight", "700");
});

test("the bypass dialog names the active confirm mode and confirms in it", async ({ page }) => {
	await page.goto("/settings");
	await page.evaluate(() => localStorage.setItem("ez-hold-ms", "400"));
	await page.reload();
	await page.getByRole("button", { name: "Bypass consent" }).click();
	const dialog = page.locator("#dialog-bypass section.dlg");
	await expect(dialog).toContainText("Confirming follows your Confirm with setting: Hold (400 ms)");
	await expect(dialog).not.toContainText("650 ms");
	await dialog.getByRole("button", { name: "Close" }).click();

	await page.evaluate(() => localStorage.setItem("ez-confirm", "double"));
	await page.reload();
	await page.getByRole("button", { name: "Bypass consent" }).click();
	await expect(dialog).toContainText("Confirming follows your Confirm with setting: Double tap");

	const key = page.getByTestId("bypass-confirm");
	await expect(key).toHaveAttribute("aria-label", "Double-tap to confirm");
	await key.click();
	await expect(key).toHaveAttribute("aria-label", "Tap again to confirm");
	await key.click();
	// The second press ran the armed branch, so the arm is consumed.
	await expect(key).toHaveAttribute("aria-label", "Double-tap to confirm");
});
