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
 * and a queued release. The browser stamps when the input really happened, so the caller
 * learns how long the press truly was and when the page got to see its end.
 */
export async function pressWhileBlocked(
	page: Page,
	gesture: { down: () => Promise<void>; up: () => Promise<void> },
): Promise<{ heldMs: number; seenMs: number }> {
	await page.evaluate(() => {
		const press = { down: 0, up: 0, handled: 0 };
		(window as unknown as { __press: typeof press }).__press = press;
		for (const type of ["pointerdown", "keydown"])
			window.addEventListener(type, (e) => { press.down ||= e.timeStamp; }, { capture: true });
		for (const type of ["pointerup", "keyup"])
			window.addEventListener(
				type,
				(e) => {
					press.up ||= e.timeStamp;
					press.handled ||= performance.now();
				},
				{ capture: true },
			);
	});
	await gesture.down();
	// Not awaited yet: it only resolves once the loop ends, by design.
	const blocking = page.evaluate(() => {
		const end = Date.now() + 1500;
		while (Date.now() < end) {
			// Busy loop: the release below is queued while the page cannot run.
		}
	});
	await gesture.up();
	await blocking;
	await expect
		.poll(() => page.evaluate(() => (window as unknown as { __press: Press }).__press.handled))
		.toBeGreaterThan(0);
	const press = await page.evaluate(() => (window as unknown as { __press: Press }).__press);
	return { heldMs: press.up - press.down, seenMs: press.handled - press.down };
}
