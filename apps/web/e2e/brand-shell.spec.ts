// SPDX-License-Identifier: AGPL-3.0-or-later
import { existsSync } from "node:fs";
import { join } from "node:path";
import { test as rawTest } from "@playwright/test";
import { expect, test } from "./test";

const board = process.env.EZCHAIN_BOARD_DIR ?? "";

test("the brand shell keeps the side menu, mode chip and kill switch on every route", async ({ page }) => {
	await page.goto("/");
	const menu = page.getByRole("navigation", { name: "Primary navigation" });
	for (const [label, href] of [
		["Home", "/"],
		["Markets", "/markets"],
		["Trade", "/trade"],
		["Watchlist", "/watchlist"],
		["Portfolio", "/portfolio"],
		["Wallets", "/wallets"],
		["Exits", "/exits"],
		["Automate", "/automate"],
	]) {
		await expect(menu.getByRole("link", { name: label, exact: true })).toHaveAttribute("href", href);
	}
	await expect(page.locator(".mode")).toBeVisible();
	await expect(page.locator(".kill, .kill-wrap").first()).toBeVisible();
	await expect(page.getByRole("button", { name: /donate/i })).toBeVisible();
});

test("the shell shortcuts are keyboard operable and reduced motion is honoured", async ({ page }) => {
	await page.goto("/");
	const search = page.locator(".top input[type='search']");
	await page.keyboard.press("Meta+k");
	await expect(search).toBeFocused();

	await page.keyboard.press("Meta+j");
	await expect(page.locator(".app")).toHaveClass(/noagent/);
	await page.keyboard.press("Meta+j");
	await expect(page.locator(".app")).not.toHaveClass(/noagent/);

	const toggle = page.getByRole("button", { name: "Collapse menu" });
	await toggle.focus();
	await expect(toggle).toBeVisible();
	await toggle.press("Enter");
	await expect(page.locator(".app")).toHaveClass(/rail/);

	await page.emulateMedia({ reducedMotion: "reduce" });
	await expect(page.locator(".nav-i").first()).toHaveCSS("transition-duration", /^0s(, 0s)*$/);
});

test("a designed offline state appears without changing any displayed number", async ({ page, context }) => {
	await page.goto("/portfolio");
	const before = await page.getByTestId("valued-cell").first().innerText();
	await context.setOffline(true);
	await page.evaluate(() => window.dispatchEvent(new Event("offline")));
	await expect(page.getByTestId("offline-notice")).toBeVisible();
	expect(await page.getByTestId("valued-cell").first().innerText()).toBe(before);
	await context.setOffline(false);
	await page.evaluate(() => window.dispatchEvent(new Event("online")));
	await expect(page.getByTestId("offline-notice")).toHaveCount(0);
});

test("dialogs open from the menu and close with Escape", async ({ page }) => {
	await page.goto("/settings");
	await page.getByRole("button", { name: "Open risk notice" }).click();
	await expect(page.getByRole("dialog", { name: "Risk notice" })).toBeVisible();
	await page.keyboard.press("Escape");
	await expect(page.getByRole("dialog", { name: "Risk notice" })).toBeHidden();
});

test("new surfaces render real reads and carry mode, source and age on numbers", async ({ page }) => {
	for (const route of ["/portfolio", "/exits", "/automate", "/sign-in", "/onboarding", "/gallery"]) {
		await page.goto(route);
		await expect(page.locator(".app > .main h1").first()).toBeVisible();
		await expect(page.locator(".app")).toHaveCount(1);
	}
	await page.goto("/portfolio");
	const values = page.getByTestId("valued-cell");
	await expect(values.first()).toBeVisible();
	for (const attribute of ["mode", "source", "age"]) {
		await expect(values.first()).toHaveAttribute(`data-${attribute}`, /.+/);
	}
});

test.describe("board parity", () => {
	test.skip(!board || !existsSync(join(board, "app.html")), "EZCHAIN_BOARD_DIR is not set to the private brand boards");

	rawTest("capture the app map and the built shell at the same viewport", async ({ page }, testInfo) => {
		await page.setViewportSize({ width: 1440, height: 900 });
		await page.goto(`file://${join(board, "app.html")}?noagent`);
		await page.screenshot({ path: testInfo.outputPath("board-app-1440.png") });
		await page.goto("/");
		await page.screenshot({ path: testInfo.outputPath("built-app-1440.png") });
	});

	// Every changed product route is captured at the same viewport, with the
	// board's app screen as the reference where the board draws one.
	for (const route of [
		"/",
		"/markets",
		"/watchlist",
		"/portfolio",
		"/exits",
		"/automate",
		"/wallets",
		"/settings",
	]) {
		rawTest(`capture ${route} for board comparison`, async ({ page }, testInfo) => {
			await page.setViewportSize({ width: 1440, height: 900 });
			await page.goto(route, { waitUntil: "domcontentloaded" });
			await page.waitForFunction(() => document.documentElement.dataset.hydrated === "true");
			const name = route === "/" ? "root" : route.slice(1).replaceAll("/", "-");
			await page.screenshot({ path: testInfo.outputPath(`built-${name}-1440.png`) });
		});
	}
});

test("keyboard focus and reduced motion hold on every changed route", async ({ page }) => {
	await page.emulateMedia({ reducedMotion: "reduce" });
	for (const route of ["/", "/markets", "/watchlist", "/portfolio", "/exits", "/automate", "/settings"]) {
		await page.goto(route);
		await page.keyboard.press("Tab");
		const focus = await page.evaluate(() => {
			const element = document.activeElement as HTMLElement | null;
			if (!element) return null;
			const style = getComputedStyle(element);
			return { tag: element.tagName, outline: style.outlineStyle, shadow: style.boxShadow };
		});
		expect(focus, `${route} has a focusable first target`).not.toBeNull();
		expect(
			focus?.outline !== "none" || (focus?.shadow && focus.shadow !== "none"),
			`${route} shows a focus ring`,
		).toBe(true);
		await expect(page.locator(".nav-i").first(), `${route} reduced motion`).toHaveCSS(
			"transition-duration",
			/^0s(, 0s)*$/,
		);
	}
});

test("every changed product route keeps the board geometry and an accessible heading", async ({ page }) => {
	await page.setViewportSize({ width: 1440, height: 900 });
	for (const route of [
		"/",
		"/markets",
		"/watchlist",
		"/portfolio",
		"/exits",
		"/automate",
		"/wallets",
		"/settings",
		"/sign-in",
		"/onboarding",
		"/gallery",
	]) {
		await page.goto(route);
		await expect(page.locator("main h1").first(), `${route} heading`).toBeVisible();
		await expect(page.getByRole("link", { name: "Skip to content" }), `${route} skip link`).toHaveAttribute("href", "#main");
		const geometry = await page.evaluate(() => {
			const width = (selector: string) => {
				const box = document.querySelector(selector)?.getBoundingClientRect();
				return box ? Math.round(box.width) : -1;
			};
			return {
				nav: width(".app > .sidenav"),
				top: width(".app > .top"),
				panel: width(".app > .panel"),
				main: width(".app > .main"),
				overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
			};
		});
		expect(geometry.nav, `${route} side menu`).toBe(232);
		expect(geometry.top, `${route} top bar`).toBe(1208);
		expect(geometry.panel, `${route} agent panel`).toBe(400);
		expect(geometry.main, `${route} main`).toBe(808);
		expect(geometry.overflow, `${route} overflow`).toBeLessThanOrEqual(0);
	}
});

test("the selected side-menu row is the raised pill only, with no leading bar", async ({ page }) => {
	await page.setViewportSize({ width: 1440, height: 900 });
	await page.goto("/");
	const selected = page.locator(".sidenav .nav-i.on").first();
	await expect(selected).toHaveAttribute("aria-current", "page");
	// The board's selected row is a raised pill and nothing else: no ::before
	// strip, in the active state or on hover.
	const leadingBar = () =>
		selected.evaluate((element) => {
			const style = getComputedStyle(element, "::before");
			return { content: style.content, width: style.width };
		});
	expect(await leadingBar()).toEqual({ content: "none", width: "auto" });
	await selected.hover();
	expect(await leadingBar()).toEqual({ content: "none", width: "auto" });
});

test("a zero or unknown side-menu count renders no badge", async ({ page }) => {
	await page.goto("/");
	const watchlist = page.getByRole("link", { name: "Watchlist", exact: true });
	await page.evaluate(() => window.localStorage.removeItem("ezchain.watchlist.v1"));
	await page.reload();
	await expect(watchlist.locator(".n")).toHaveCount(0);

	await page.evaluate(() =>
		window.localStorage.setItem(
			"ezchain.watchlist.v1",
			JSON.stringify([{ chain: "eip155:1", base_token: "0x0000000000000000000000000000000000000000" }]),
		),
	);
	await page.reload();
	await expect(watchlist.locator(".n")).toHaveText("1");

	// Exits has no count source, so its count is unknown and shows nothing.
	await expect(page.getByRole("link", { name: "Exits", exact: true }).locator(".n")).toHaveCount(0);
});
