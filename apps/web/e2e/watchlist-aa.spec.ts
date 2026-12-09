// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The Watchlist's text pairs meet WCAG AA in both skins (issue #511). The check is
// computed from the rendered colours, not from a list of tokens: every leaf text node
// in the table and the filter row is measured against the first opaque background
// above it, at the AA threshold for its size.

const BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";

async function contrastFailures(page: import("@playwright/test").Page, selector: string) {
	return page.evaluate((root) => {
		type Rgba = { r: number; g: number; b: number; a: number };
		const parse = (color: string): Rgba | null => {
			const match = color.match(/rgba?\(([\d.]+)[, ]+([\d.]+)[, ]+([\d.]+)(?:[, /]+([\d.]+))?\)/);
			if (!match) return null;
			return {
				r: Number(match[1]),
				g: Number(match[2]),
				b: Number(match[3]),
				a: match[4] === undefined ? 1 : Number(match[4]),
			};
		};
		const background = (element: Element): Rgba => {
			let node: Element | null = element;
			while (node) {
				const color = parse(getComputedStyle(node).backgroundColor);
				if (color && color.a > 0.5) return color;
				node = node.parentElement;
			}
			return { r: 0, g: 0, b: 0, a: 1 };
		};
		const luminance = ({ r, g, b }: Rgba) => {
			const channel = (value: number) => {
				const v = value / 255;
				return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
			};
			return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
		};
		const ratio = (a: Rgba, b: Rgba) => {
			const first = Math.max(luminance(a), luminance(b));
			const second = Math.min(luminance(a), luminance(b));
			return (first + 0.05) / (second + 0.05);
		};
		const failures: { text: string; ratio: string; need: number }[] = [];
		for (const element of document.querySelectorAll(root)) {
			const text = element.textContent?.trim() ?? "";
			if (!text || element.children.length > 0) continue;
			const style = getComputedStyle(element);
			if (style.visibility === "hidden" || style.display === "none" || Number(style.opacity) === 0) continue;
			const foreground = parse(style.color);
			if (!foreground) continue;
			const size = Number.parseFloat(style.fontSize);
			const bold = Number(style.fontWeight) >= 700;
			const large = size >= 24 || (bold && size >= 18.66);
			const need = large ? 3 : 4.5;
			const got = ratio(foreground, background(element));
			if (got < need) failures.push({ text: text.slice(0, 40), ratio: got.toFixed(2), need });
		}
		return failures;
	}, selector);
}

test.beforeEach(async ({ page }) => {
	await page.goto("/markets");
	await page.evaluate(
		(mint) =>
			localStorage.setItem(
				"ezchain.watchlist.v1",
				JSON.stringify([
					{
						chain: "solana",
						base_token: mint,
						symbol: "BONK",
						name: "Bonk",
						added_at: "2026-01-01T00:00:00.000Z",
					},
				]),
			),
		BONK,
	);
});

for (const theme of ["dark", "light"] as const) {
	test("watchlist text meets AA in the " + theme + " skin", async ({ page }) => {
		await page.goto("/watchlist");
		// The default follows the system, which is light in the test browser: set the
		// skin explicitly or the dark case measures the light one.
		await page.evaluate((value) => {
			document.documentElement.dataset.theme = value;
		}, theme);
		await expect(page.locator("table").first().locator("tbody tr").first()).toBeVisible();
		await expect(page.locator("table").first().locator("tbody tr").first()).toContainText("BONK");
		const tableFailures = await contrastFailures(page, "table td *, table th *, .chip, .chip *");
		expect(tableFailures, JSON.stringify(tableFailures)).toEqual([]);
	});
}
