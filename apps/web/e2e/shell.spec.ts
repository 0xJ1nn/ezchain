// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "./test";

const sidebar = (page: import("@playwright/test").Page) =>
	page.getByRole("navigation", { name: "Primary navigation" });
const mobile = (page: import("@playwright/test").Page) =>
	page.getByRole("navigation", { name: "Primary mobile navigation" });

// A targeted responsive overflow matrix. Assertions are unchanged: the document
// must not scroll sideways at all.
const OVERFLOW_MATRIX = [
	{ width: 390, routes: ["/", "/markets", "/positions", "/portfolio", "/exits", "/more", "/m"] },
	{ width: 761, routes: ["/reports", "/markets"] },
	{ width: 768, routes: ["/mobile", "/m", "/markets", "/positions"] },
	{ width: 1100, routes: ["/", "/markets"] },
	{ width: 1440, routes: ["/", "/portfolio", "/trade"] },
];

test("the brand side menu follows the app map", async ({ page }) => {
	await page.goto("/");
	const entries = [
		["Home", "/"],
		["Markets", "/markets"],
		["Trade", "/trade"],
		["Watchlist", "/watchlist"],
		["Portfolio", "/portfolio"],
		["Wallets", "/wallets"],
		["Exits", "/exits"],
		["Automate", "/automate"],
	];
	for (const [label, href] of entries) {
		await expect(sidebar(page).getByRole("link", { name: label, exact: true })).toHaveAttribute("href", href);
	}
	// Reference galleries are documentation, not production navigation.
	await expect(sidebar(page).getByRole("link", { name: "State gallery" })).toHaveCount(0);
	await expect(sidebar(page).getByRole("link", { name: "Components" })).toHaveCount(0);
	await expect(sidebar(page).getByRole("link", { name: "Mobile" })).toHaveCount(0);
	await expect(sidebar(page).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/settings");
	await expect(sidebar(page).getByRole("button", { name: "Risk notice" })).toBeVisible();
});

test("the hamburger folds the menu to a rail, persists and keeps labels reachable", async ({ page }) => {
	await page.goto("/");
	const collapse = page.getByRole("button", { name: "Collapse menu" });
	await expect(collapse).toHaveAttribute("aria-controls", "primary-navigation-items");
	await expect(page.locator("#primary-navigation-items .nav-i")).toHaveCount(8);

	await collapse.click();
	await expect(page.locator(".app")).toHaveClass(/rail/);
	await expect(sidebar(page)).toHaveCSS("width", "64px");
	const markets = sidebar(page).getByRole("link", { name: "Markets" });
	await expect(markets).toHaveAttribute("data-tip", "Markets");
	await markets.focus();
	await expect(markets).toBeFocused();

	await page.reload();
	await expect(page.locator(".app")).toHaveClass(/rail/);
	await page.getByRole("button", { name: "Expand menu" }).focus();
	await page.keyboard.press("Enter");
	await expect(page.locator(".app")).not.toHaveClass(/rail/);
	await expect(sidebar(page)).toHaveCSS("width", "232px");
	await sidebar(page).getByRole("link", { name: "Markets" }).click();
	await expect(page).toHaveURL(/\/markets$/);
	await expect(page.locator(".app")).not.toHaveClass(/rail/);
});

test("trade folds to the rail while the docked agent needs the width", async ({ page }) => {
	await page.setViewportSize({ width: 1440, height: 900 });
	await page.goto(`/tokens/solana/DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263`);
	await expect(page.locator(".app")).toHaveClass(/autorail/);
	await expect(sidebar(page)).toHaveCSS("width", "64px");
	await expect(page.getByRole("button", { name: "Expand menu" })).toHaveAttribute(
		"aria-pressed",
		"true",
	);

	// The hamburger still opens the full menu on this route.
	await page.getByRole("button", { name: "Expand menu" }).click();
	await expect(page.locator(".app")).not.toHaveClass(/autorail/);
	await expect(sidebar(page)).toHaveCSS("width", "232px");
	await page.reload();
	await expect(page.locator(".app")).toHaveClass(/autorail/);

	// Closing the agent returns the width to the menu without persisting a choice.
	await page.getByRole("button", { name: "Close agent panel" }).click();
	await expect(page.locator(".app")).not.toHaveClass(/autorail/);
	await expect(sidebar(page)).toHaveCSS("width", "232px");

	await page.locator(".agentbtn[data-action='agent']").click();
	await page.reload();
	await expect(page.locator(".app")).toHaveClass(/autorail/);
});

test("the rail toggle settles instead of re-entering its own observer", async ({ page }) => {
	await page.goto("/trade");
	await expect(page.locator(".app")).toHaveClass(/autorail/);

	const mutations = await page.evaluate(async () => {
		const app = document.querySelector(".app")!;
		let count = 0;
		const observer = new MutationObserver((records) => {
			count += records.length;
		});
		observer.observe(app, { attributes: true, attributeFilter: ["class"] });
		(document.querySelector(".hamb") as HTMLElement).click();
		await new Promise((resolve) => setTimeout(resolve, 300));
		observer.disconnect();
		return count;
	});

	// One fold writes the rail on and the autorail off. A self-feeding observer
	// runs without bound and never lets the in-page timeout above fire.
	expect(mutations).toBeLessThan(10);
});

test("a persisted rail hydrates without a mismatch", async ({ page }) => {
	await page.goto("/");
	await page.evaluate(() => window.localStorage.setItem("ezchain.nav.collapsed", "1"));
	const problems: string[] = [];
	page.on("pageerror", (error) => problems.push(`pageerror: ${error.message}`));
	page.on("console", (message) => {
		if (message.type() !== "error" && message.type() !== "warning") return;
		if (/hydrat|extra attributes from the server|did not match the server/i.test(message.text())) {
			problems.push(`console.${message.type()}: ${message.text()}`);
		}
	});
	await page.reload();
	await expect(page.locator(".app")).toHaveClass(/rail/);
	await expect(sidebar(page)).toHaveCSS("width", "64px");
	expect(problems).toEqual([]);
});

test("topbar search searches markets only and says so", async ({ page }) => {
	await page.goto("/");
	const search = page.getByRole("searchbox", { name: "Search any asset, address or command" });
	await expect(search).toHaveAttribute("maxlength", "80");
	const form = page.locator("header.topbar form.search");
	await expect(form).not.toContainText(/wallet|strateg|position/i);

	await search.fill("bonk");
	await search.press("Enter");
	await expect(page).toHaveURL(/\/markets\?q=bonk$/);
	const rows = page.locator("main table tbody tr");
	await expect(rows.first()).toContainText("BONK");
	await rows.first().getByRole("link").click();
	await expect(page).toHaveURL(/\/tokens\/solana\/DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263$/);

	await page.goto("/markets?q=bonk");
	await page.getByRole("link", { name: /Remove filter Search/ }).click();
	await expect(page).not.toHaveURL(/q=bonk/);
});

test("a wallet-shaped term is a markets miss, not a global search", async ({ page }) => {
	for (const term of [
		"0x1111111111111111111111111111111111111111",
		"momentum-breakout",
		"<img src=x onerror=alert(1)>",
	]) {
		await page.goto("/");
		const search = page.getByRole("searchbox", { name: "Search any asset, address or command" });
		await search.fill(term);
		await search.press("Enter");
		await expect(page.getByText("EMPTY_RESULT")).toBeVisible();
		await expect(page.getByText(`Nothing matched “${term}”`)).toBeVisible();
		const main = page.getByRole("main");
		await expect(main).not.toContainText(/searched .*(wallet|strateg|position)/i);
	}
});

test("the topbar carries no chain control that cannot change scope", async ({ page }) => {
	for (const route of ["/", "/markets", "/portfolio"]) {
		await page.goto(route);
		const header = page.locator("header.topbar");
		await expect(header.getByText("All chains")).toHaveCount(0);
		await expect(header.locator(".chain")).toHaveCount(0);
		await expect(header.locator('[title="Active chain filter"]')).toHaveCount(0);
	}
});

test("the chain filter that does exist is URL-addressable and survives navigation", async ({ page }) => {
	await page.goto("/markets?chain=base");
	const chainTabs = page.getByRole("group", { name: "Market chains" });
	const baseTab = chainTabs.getByRole("link", { name: "Base" });
	await expect(baseTab).toHaveAttribute("aria-current", "page");
	await page.getByLabel("Sort markets").selectOption("liquidity");
	await page.getByRole("button", { name: "Apply" }).click();
	await expect(page).toHaveURL(/chain=base/);
	await expect(page).toHaveURL(/sort=liquidity/);
	await page.locator("main table tbody tr").first().getByRole("link").click();
	await expect(page).toHaveURL(/\/tokens\/base\//);
	await page.locator(".crumbs").getByRole("link", { name: "Base" }).click();
	await expect(page).toHaveURL(/chain=base/);
});

test("phone tabs follow the app map and keep one active target", async ({ page }) => {
	await page.setViewportSize({ width: 390, height: 844 });
	const tabs = mobile(page);
	await page.goto("/markets");
	await expect(tabs).toBeVisible();
	await expect(tabs.getByRole("link")).toHaveCount(5);
	for (const [label, href] of [
		["Home", "/"],
		["Markets", "/markets"],
		["Trade", "/trade"],
		["Watchlist", "/watchlist"],
		["Portfolio", "/portfolio"],
	]) {
		await expect(tabs.getByRole("link", { name: label })).toHaveAttribute("href", href);
	}
	await expect(tabs.getByRole("link", { name: "Markets" })).toHaveAttribute("aria-current", "page");

	for (const route of [
		"/", "/markets", "/trade", "/watchlist", "/portfolio", "/positions",
		"/performance", "/ledger", "/reports", "/wallets",
	]) {
		await page.goto(route);
		await expect(tabs.locator("a.on"), `${route} active tab`).toHaveCount(1);
		await expect(tabs.locator("a[aria-current]"), `${route} current tab`).toHaveCount(1);
	}
});

test("the reference gallery stays reachable from Settings", async ({ page }) => {
	await page.goto("/settings");
	await expect(page.getByRole("link", { name: /Reference galleries/ })).toHaveAttribute("href", "/gallery");
	await page.goto("/gallery");
	await expect(page.getByRole("heading", { name: "Reference galleries", level: 1 })).toBeVisible();
	for (const path of ["/components", "/states", "/mobile", "/more"]) {
		await expect(page.locator(`main a[href='${path}']`)).toHaveCount(1);
	}
});

test("sidebar fits its viewport at 1440x900 and 1100x900", async ({ page }) => {
	for (const width of [1440, 1100]) {
		await page.setViewportSize({ width, height: 900 });
		await page.goto("/");
		const nav = sidebar(page);
		const box = await nav.boundingBox();
		if (!box) throw new Error(`sidebar has no box at ${width}px`);
		const items = nav.locator(".nav-i");
		await expect(items).toHaveCount(10);
		for (let index = 0; index < 10; index += 1) {
			const item = await items.nth(index).boundingBox();
			if (!item) throw new Error(`nav item ${index} has no box at ${width}px`);
			expect(item.y).toBeGreaterThanOrEqual(box.y - 0.5);
			expect(item.y + item.height).toBeLessThanOrEqual(box.y + box.height + 0.5);
		}
		const overflow = await nav.evaluate((element) => element.scrollHeight - element.clientHeight);
		expect(overflow, `sidebar overflow at ${width}px`).toBeLessThanOrEqual(1);
	}
});

test("numeric table cells stay on one line at 390px and 761px", async ({ page }) => {
	test.setTimeout(300_000);
	for (const width of [390, 761]) {
		await page.setViewportSize({ width, height: 900 });
		for (const route of ["/markets", "/positions"]) {
			await page.goto(route);
			const cells = page.locator("main table tbody tr:first-child td.num");
			await expect(cells.first()).toBeVisible();
			const wrapped = await cells.evaluateAll((nodes) =>
				nodes.flatMap((node) => {
					if (!node.textContent?.trim()) return [];
					// Count the lines the text itself occupies: an icon centred beside the
					// text has its own top edge, and a wrapper's box spans every line.
					const tops = new Set<number>();
					const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
					for (let text = walker.nextNode(); text; text = walker.nextNode()) {
						const range = document.createRange();
						range.selectNodeContents(text);
						for (const rect of range.getClientRects()) if (rect.width > 0) tops.add(Math.round(rect.top));
					}
					const lines = tops.size;
					return lines > 1 ? [{ text: node.textContent.trim(), lines }] : [];
				}),
			);
			expect(wrapped).toEqual([]);
		}
	}
});

for (const { width, routes } of OVERFLOW_MATRIX) {
	test(`reviewed routes have no page-level overflow at ${width}px`, async ({ page }) => {
		test.setTimeout(180_000);
		await page.setViewportSize({ width, height: 900 });
		for (const route of routes) {
			await page.goto(route, { waitUntil: "domcontentloaded" });
			const { scrollWidth, clientWidth } = await page.evaluate(() => ({
				scrollWidth: document.documentElement.scrollWidth,
				clientWidth: document.documentElement.clientWidth,
			}));
			expect(scrollWidth, `${route} overflows at ${width}px`).toBeLessThanOrEqual(clientWidth);
		}
	});
}

test("loading and error boundaries are wired", async () => {
	const app = join(__dirname, "..", "app");
	for (const [route, active, skeleton] of [
		["(dashboard)", "dashboard", "GenericSkeleton"],
		["positions/(list)", "positions", "PositionsSkeleton"],
		["markets", "markets", "MarketsSkeleton"],
		["performance", "performance", "PerformanceSkeleton"],
		["portfolio", "portfolio", "GenericSkeleton"],
	]) {
		const source = readFileSync(join(app, route, "loading.tsx"), "utf8");
		expect(source, `${route} loading boundary`).toContain(skeleton);
		expect(source, `${route} loading keeps the shell`).toContain("AppShell");
		expect(source, `${route} loading active state`).toContain(`active="${active}"`);
	}
	const error = readFileSync(join(app, "error.tsx"), "utf8");
	expect(error).toContain('"use client"');
	expect(error).toContain("Try again");
	expect(error).toContain("RENDER_FAILED");
});
