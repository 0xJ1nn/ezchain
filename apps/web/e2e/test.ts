// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test as base } from "@playwright/test";
import { CONSENT_KEYS } from "../lib/consent";
import { DISCLAIMER_VERSION } from "../lib/disclaimer";

function json(body: unknown) {
	return { status: 200, contentType: "application/json", body: JSON.stringify(body) };
}

// The docked agent panel reads the permission mode and the PIN state on every page.
// The gate runs in fixture mode, where nothing listens behind the web proxy, so an
// unstubbed read paints the panel's "UPSTREAM_UNREACHABLE" note -- a second
// role="status" region -- onto every page and makes a page-level status assertion
// ambiguous. Answer both reads for the whole shell here; a spec that tests the panel
// registers its own routes, which take precedence over these.
const AGENT_MODE = { user_id: "e2e", mode: "ask", pin_set: false };
const AGENT_PIN = { user_id: "e2e", set: false };

/**
 * Browser tests wait for hydration before they click or press a shortcut.
 *
 * The page is server-rendered, so links and buttons are visible before React attaches
 * their handlers. On a busy machine a click in that window can be ignored by the
 * router, and a document shortcut such as the top bar's k is lost until the listener
 * behind its Suspense boundary binds. Wrapping `page.goto` gives every spec one place
 * to wait for the root marker and the shortcut signal instead of racing the compiler
 * in each test.
 */
export const test = base.extend<{ firstRunNotice: boolean }>({
	// The first-run notice opens once per browser. Specs start as a returning reader;
	// the disclaimer spec turns this on to exercise the notice itself.
	firstRunNotice: [false, { option: true }],
	page: async ({ page, firstRunNotice }, provide) => {
		if (!firstRunNotice) {
			await page.addInitScript(
				({ key, version }) => {
					try {
						if (!window.localStorage.getItem(key)) {
							window.localStorage.setItem(
								key,
								JSON.stringify({ version, acceptedAt: "2026-12-07T00:00:00.000Z" }),
							);
						}
					} catch {
						// Storage can be blocked; the notice then simply stays visible.
					}
				},
				{ key: CONSENT_KEYS.firstRun, version: DISCLAIMER_VERSION },
			);
		}
		await page.route("**/api/v1/agent/permission-mode", async (route) => {
			if (route.request().method() !== "GET") return route.continue();
			await route.fulfill(json(AGENT_MODE));
		});
		await page.route("**/api/v1/agent/pin", async (route) => {
			if (route.request().method() !== "GET") return route.continue();
			await route.fulfill(json(AGENT_PIN));
		});
		const ready = () =>
			page
				.waitForFunction(
					() => {
						if (document.documentElement.dataset.hydrated !== "true") return false;
						// The root marker can precede a listener behind a Suspense boundary. Where
						// the shell's kill switch is present, wait for the signal its keydown
						// effect publishes so a following key press finds the handler attached.
						const kill = document.querySelector(".kill-wrap");
						return !kill || document.documentElement.dataset.killShortcutReady === "true";
					},
					undefined,
					{ timeout: 30_000 },
				)
				.catch(() => {
					// A page that intentionally fails to boot still has server HTML to assert on.
				});
		const goto = page.goto.bind(page);
		page.goto = async (url, options) => {
			const response = await goto(url, options);
			await ready();
			return response;
		};
		// A reload renders from the server again, so it has the same window.
		const reload = page.reload.bind(page);
		page.reload = async (options) => {
			const response = await reload(options);
			await ready();
			return response;
		};
		await provide(page);
	},
});

export { expect };
