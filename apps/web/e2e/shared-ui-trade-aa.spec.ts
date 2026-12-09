// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test, type Page } from "./test";

// The quick-trade bar and the landed cost sheet are shared UI. Every text pair
// they paint must reach WCAG AA in both skins, composited over the real
// stacked backgrounds.

const BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";

async function sweep(page: Page, selector: string) {
	for (const theme of ["light", "dark"] as const) {
		await page.evaluate((value) => {
			document.documentElement.setAttribute("data-theme", value);
		}, theme);
		await page.waitForFunction((value) => document.documentElement.dataset.theme === value, theme);

		const failures = await page.evaluate((rootSelector) => {
			const parse = (value: string): [number, number, number, number] | null => {
				const match = /rgba?\(([\d.]+),? ([\d.]+),? ([\d.]+)(?:,? ([\d.]+))?\)/.exec(value);
				if (!match) return null;
				return [Number(match[1]), Number(match[2]), Number(match[3]), match[4] === undefined ? 1 : Number(match[4])];
			};
			const lin = (v: number) => {
				const c = v / 255;
				return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
			};
			const lum = ([r, g, b]: [number, number, number, number]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
			const over = (top: [number, number, number, number], bottom: [number, number, number, number]): [number, number, number, number] => {
				const a = top[3];
				return [top[0] * a + bottom[0] * (1 - a), top[1] * a + bottom[1] * (1 - a), top[2] * a + bottom[2] * (1 - a), 1];
			};
			const background = (element: Element): [number, number, number, number] => {
				const layers: [number, number, number, number][] = [];
				let node: Element | null = element;
				while (node) {
					const style = getComputedStyle(node);
					const color = parse(style.backgroundColor);
					if (color && color[3] > 0) layers.push(color);
					if (color && color[3] === 1) break;
					node = node.parentElement;
				}
				let result: [number, number, number, number] = [255, 255, 255, 1];
				for (let index = layers.length - 1; index >= 0; index -= 1) result = over(layers[index] as [number, number, number, number], result);
				return result;
			};

			const out: string[] = [];
			for (const root of document.querySelectorAll(rootSelector)) {
				for (const element of [root, ...root.querySelectorAll("*")]) {
					const ownText = [...element.childNodes]
						.filter((node) => node.nodeType === Node.TEXT_NODE)
						.map((node) => node.textContent ?? "")
						.join("")
						.trim();
					if (!ownText) continue;
					const style = getComputedStyle(element);
					if (style.visibility === "hidden" || style.display === "none") continue;
					if (element.getClientRects().length === 0) continue;
					if (element.closest("[disabled], [aria-disabled='true']")) continue;
					const raw = element instanceof SVGElement && style.fill !== "" ? parse(style.fill) : parse(style.color);
					if (!raw || raw[3] === 0) continue;
					const bg = background(element);
					const fg = over(raw, bg);
					const l1 = lum(fg);
					const l2 = lum(bg);
					const value = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
					const size = Number.parseFloat(style.fontSize);
					const weight = Number.parseInt(style.fontWeight, 10) || 400;
					const large = size >= 24 || (size >= 18.66 && weight >= 700);
					const required = large ? 3 : 4.5;
					if (value < required) out.push(`${element.tagName.toLowerCase()}.${String(element.className)} "${ownText.slice(0, 40)}" ${value.toFixed(2)} < ${required}`);
				}
			}
			return out;
		}, selector);

		expect(failures, `${selector} ${theme}: ${failures.join("\n")}`).toEqual([]);
	}
}

test("every text pair in the quick-trade bar and cost sheet meets AA in both skins", async ({ page }) => {
	test.setTimeout(240_000);
	await page.goto(`/tokens/solana/${BONK}`);
	const bar = page.getByTestId("quick-trade-bar");
	await expect(bar).toBeVisible();
	await bar.getByTestId("quick-trade-preset-250").click();
	const sheet = page.locator("#quote [data-testid='cost-sheet']");
	await expect(sheet).toBeVisible();

	await sweep(page, '[data-testid="quick-trade-bar"]');
	await sweep(page, "#quote [data-testid='cost-sheet']");
});
