// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, type Page } from "@playwright/test";

/**
 * Press timing runs on the page clock, not on wall-clock waits, so a busy runner
 * cannot stretch a short press past the hold time or let a 2 s window lapse between
 * two taps. Real input still arrives through the browser; only time is driven.
 */
const installed = new WeakSet<Page>();

export async function pauseClock(page: Page) {
	if (!installed.has(page)) {
		await page.clock.install();
		installed.add(page);
	}
	// A minute ahead of the page's own time, so the jump can never land in its past.
	const now = await page.evaluate(() => Date.now());
	await page.clock.pauseAt(now + 60_000);
}

/** Hold the pointer, already over the key, for exactly `ms` of page time. */
export async function holdPointer(page: Page, ms: number) {
	await pauseClock(page);
	await page.mouse.down();
	await page.clock.runFor(ms);
	await page.mouse.up();
	await page.clock.resume();
}

/** Hold a keyboard key for exactly `ms` of page time. */
export async function holdKey(page: Page, key: string, ms: number) {
	await pauseClock(page);
	await page.keyboard.down(key);
	await page.clock.runFor(ms);
	await page.keyboard.up(key);
	await page.clock.resume();
}

type Press = { down: number; up: number; handled: number };

/**
 * One real-time press whose release arrives while the page cannot run. This is the one
 * case the page clock cannot drive: it is about the browser's own order of a late timer
 * and a queued release. The page blocks itself as the last step of handling the press,
 * and the release is sent without waiting for that, so it is always queued behind the
 * block. The browser stamps when the input really happened, so the caller learns how
 * long the press truly was and when the page got to see its end.
 */
export async function pressWhileBlocked(
	page: Page,
	input: { x: number; y: number } | "Space",
): Promise<{ heldMs: number; seenMs: number }> {
	const [downType, upType] =
		input === "Space" ? (["keydown", "keyup"] as const) : (["pointerdown", "pointerup"] as const);
	await page.evaluate(
		([down, up]) => {
			const press = { down: 0, up: 0, handled: 0 };
			(window as unknown as { __press: typeof press }).__press = press;
			window.addEventListener(down, (e) => { press.down = e.timeStamp; }, { capture: true, once: true });
			window.addEventListener(
				up,
				(e) => {
					press.up = e.timeStamp;
					press.handled = performance.now();
				},
				{ capture: true, once: true },
			);
			// The window hears the press last, after the key has handled it.
			window.addEventListener(
				down,
				() => {
					const end = Date.now() + 1500;
					while (Date.now() < end) {
						// Busy loop: the release below is queued while the page cannot run.
					}
				},
				{ once: true },
			);
		},
		[downType, upType] as const,
	);
	const browser = await page.context().newCDPSession(page);
	const send = (phase: "down" | "up") =>
		input === "Space"
			? browser.send("Input.dispatchKeyEvent", {
					type: phase === "down" ? "keyDown" : "keyUp",
					key: " ",
					code: "Space",
					windowsVirtualKeyCode: 32,
					...(phase === "down" ? { text: " " } : {}),
				})
			: browser.send("Input.dispatchMouseEvent", {
					type: phase === "down" ? "mousePressed" : "mouseReleased",
					x: input.x,
					y: input.y,
					button: "left",
					buttons: phase === "down" ? 1 : 0,
					clickCount: 1,
				});
	// Neither is awaited on its own: each resolves only once the page has handled it.
	const down = send("down");
	await new Promise((resolve) => setTimeout(resolve, 100));
	await Promise.all([down, send("up")]);
	await browser.detach();
	await expect
		.poll(() => page.evaluate(() => (window as unknown as { __press: Press }).__press.handled))
		.toBeGreaterThan(0);
	const press = await page.evaluate(() => (window as unknown as { __press: Press }).__press);
	return { heldMs: press.up - press.down, seenMs: press.handled - press.down };
}
