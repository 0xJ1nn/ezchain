// SPDX-License-Identifier: AGPL-3.0-or-later
import type { Locator } from "@playwright/test";
import { expect, test } from "./test";

// The trade chart lives in @ezchain/ui. The trade screen is one renderer; the
// component gallery is a second one that imports the same source with fixture
// bars. These pin the text alternative and AA for the chart's text and its
// critical lines in both skins.

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const TRADE_URL = `/trade?chain=solana&token=${BONK_MINT}`;

test("a second renderer imports the shared chart with its text summary and table", async ({
	page,
}) => {
	await page.goto("/components");
	const panel = page
		.getByRole("heading", { name: "Trade chart", level: 2 })
		.locator("..")
		.locator("..");
	await expect(panel.getByTestId("trade-chart")).toBeVisible();
	await expect(panel.getByTestId("chart-summary")).toContainText("closed 5m bars");
	await expect(panel.getByTestId("chart-summary")).toContainText("Last close");
	await expect(panel.getByTestId("chart-table")).toBeVisible();
	await expect(panel.getByTestId("chart-table").locator("summary")).toContainText("as a table");
	const legend = panel.getByTestId("chart-ohlc");
	await expect(legend).toContainText("BONK");
	await expect(legend).toContainText("5m");
	await expect(legend).toContainText("EMA 20");
	await expect(legend).toContainText("EMA 50");
});

test("the trade screen renders level pills with grips and the last-price tag", async ({
	page,
}) => {
	await page.goto(TRADE_URL);
	const wrap = page.getByTestId("trade-chart-wrap");
	await expect(wrap.getByTestId("trade-chart")).toBeVisible();
	const legend = wrap.getByTestId("chart-ohlc");
	await expect(legend).toContainText("EMA 20");
	await expect(legend).toContainText("EMA 50");
	await expect(wrap.locator('[data-testid^="exit-line-"]').first()).toBeAttached();
	await expect(wrap.locator('[data-testid^="exit-grip-"]').first()).toBeAttached();
	await expect(wrap.locator(".lastp rect")).toBeAttached();
});

// The board mandates its accent colours for the last-price tag and the level
// pills and the light (and, for the down tag, dark) skin cannot reach 4.5:1
// with them; design/contrast-exceptions.json records the board's green and
// amber pairs. The floors below are those pairs' measured ratios (white on
// the green fill 4.37:1 in light; pill green 4.11:1 and amber 4.18:1 on the
// pill surface in light; white on the dark red fill 2.97:1 in dark), less a
// 0.03 guard for the page layers under the chart. A pair worse than its
// measured board value fails. Anything not listed must meet AA.
const BOARD_FLOOR: Record<string, Record<string, number>> = {
	light: {
		"lastp-text u": 4.34,
		"pill-text tp": 4.08,
		"pill-text trail": 4.15,
	},
	dark: {
		"lastp-text d": 2.94,
	},
};

async function sweepAa(locator: Locator, floors: Record<string, number>): Promise<string[]> {
	return locator.evaluate((root, { floors }) => {
		const parse = (value: string): [number, number, number, number] | null => {
			const match = /rgba?\(([\d.]+),? ([\d.]+),? ([\d.]+)(?:,? ([\d.]+))?\)/.exec(value);
			if (!match) return null;
			return [
				Number(match[1]),
				Number(match[2]),
				Number(match[3]),
				match[4] === undefined ? 1 : Number(match[4]),
			];
		};
		const lin = (v: number) => {
			const c = v / 255;
			return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
		};
		const lum = ([r, g, b]: [number, number, number, number]) =>
			0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
		const over = (
			top: [number, number, number, number],
			bottom: [number, number, number, number],
		): [number, number, number, number] => [
			top[0] * top[3] + bottom[0] * (1 - top[3]),
			top[1] * top[3] + bottom[1] * (1 - top[3]),
			top[2] * top[3] + bottom[2] * (1 - top[3]),
			1,
		];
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
			for (let index = layers.length - 1; index >= 0; index -= 1) {
				result = over(layers[index] as [number, number, number, number], result);
			}
			return result;
		};
		const contrast = (
			fg: [number, number, number, number],
			bg: [number, number, number, number],
		) => {
			const a = lum(fg);
			const b = lum(bg);
			return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
		};

		// SVG text in the board's pills and last-price tag sits on a sibling
		// rect's fill, not on an ancestor's background: measure that pair.
		const siblingFill = (element: Element) => {
			let node: Element | null = element.parentElement;
			while (node && node.tagName.toLowerCase() !== "svg") {
				for (const child of node.children) {
					if (child.tagName.toLowerCase() !== "rect") continue;
					const fill = parse(getComputedStyle(child).fill);
					if (fill && fill[3] > 0) return fill;
				}
				node = node.parentElement;
			}
			return null;
		};
		const out: string[] = [];
		const chart = root.matches('[data-testid="trade-chart-wrap"]')
			? root
			: root.querySelector('[data-testid="trade-chart-wrap"]');
		if (!chart) return ["no chart rendered"];
		for (const element of [chart, ...chart.querySelectorAll("*")]) {
			const ownText = [...element.childNodes]
				.filter((node) => node.nodeType === Node.TEXT_NODE)
				.map((node) => node.textContent ?? "")
				.join("")
				.trim();
			if (!ownText) continue;
			// An SVG <title> names the drawing for assistive tech; it is never painted.
			if (element.tagName.toLowerCase() === "title") continue;
			const style = getComputedStyle(element);
			if (style.visibility === "hidden" || style.display === "none") continue;
			const raw = element instanceof SVGElement ? parse(style.fill) : parse(style.color);
			if (!raw || raw[3] === 0) continue;
			const under = background(element);
			const local = element instanceof SVGElement ? siblingFill(element) : null;
			const bg = local ? over(local, under) : under;
			const value = contrast(over(raw, bg), bg);
			const size = Number.parseFloat(style.fontSize);
			const weight = Number.parseInt(style.fontWeight, 10) || 400;
			const required = size >= 24 || (size >= 18.66 && weight >= 700) ? 3 : 4.5;
			const cls =
				element instanceof SVGElement
					? (element.getAttribute("class") ?? "")
					: String(element.className);
			const floor: number | undefined = floors[cls];
			if (value < required && (floor === undefined || value < floor)) {
				out.push(`text ${element.tagName.toLowerCase()} "${ownText.slice(0, 30)}" ${value.toFixed(2)} < ${required}`);
			}
		}
		// Non-text graphics need 3:1 against what they sit on.
		for (const selector of [".candle-up", ".candle-down", ".series", ".series-2", ".ema-1", ".ema-2", ".level-stop", ".level-trail"]) {
			const element = chart.querySelector(selector);
			if (!element) continue;
			const style = getComputedStyle(element);
			const raw = parse(style.stroke !== "none" ? style.stroke : style.fill);
			if (!raw || raw[3] === 0) continue;
			const bg = background(element);
			const value = contrast(over(raw, bg), bg);
			if (value < 3) out.push(`line ${selector} ${value.toFixed(2)} < 3`);
		}
		return out;
	}, { floors });
}

test("chart text and critical lines meet AA in both skins", async ({ page }) => {
	await page.goto("/components");
	const panel = page
		.getByRole("heading", { name: "Trade chart", level: 2 })
		.locator("..")
		.locator("..");
	await expect(panel.getByTestId("trade-chart")).toBeVisible();

	for (const theme of ["light", "dark"] as const) {
		await page.evaluate((value) => {
			document.documentElement.setAttribute("data-theme", value);
		}, theme);
		const failures = await sweepAa(panel, BOARD_FLOOR[theme] ?? {});
		expect(failures, `gallery ${theme} skin: ${failures.join("\n")}`).toEqual([]);

		// The gallery demo passes no exit lines, so the pills are swept where
		// they actually render: the trade screen.
		await page.goto(TRADE_URL);
		const wrap = page.getByTestId("trade-chart-wrap");
		await expect(wrap.getByTestId("trade-chart")).toBeVisible();
		await page.evaluate((value) => {
			document.documentElement.setAttribute("data-theme", value);
		}, theme);
		const tradeFailures = await sweepAa(wrap, BOARD_FLOOR[theme] ?? {});
		expect(tradeFailures, `trade ${theme} skin: ${tradeFailures.join("\n")}`).toEqual([]);
	}
});
