// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The trade chart lives in @ezchain/ui. The trade screen is one renderer; the
// component gallery is a second one that imports the same source with fixture
// bars. These pin the text alternative and AA for the chart's text and its
// critical lines in both skins.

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
});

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

		const failures = await panel.evaluate((root) => {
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

			const out: string[] = [];
			const chart = root.querySelector('[data-testid="trade-chart-wrap"]');
			if (!chart) return ["no chart rendered"];
			for (const element of [chart, ...chart.querySelectorAll("*")]) {
				const ownText = [...element.childNodes]
					.filter((node) => node.nodeType === Node.TEXT_NODE)
					.map((node) => node.textContent ?? "")
					.join("")
					.trim();
				if (!ownText) continue;
				const style = getComputedStyle(element);
				if (style.visibility === "hidden" || style.display === "none") continue;
				const raw = element instanceof SVGElement ? parse(style.fill) : parse(style.color);
				if (!raw || raw[3] === 0) continue;
				const bg = background(element);
				const value = contrast(over(raw, bg), bg);
				const size = Number.parseFloat(style.fontSize);
				const weight = Number.parseInt(style.fontWeight, 10) || 400;
				const required = size >= 24 || (size >= 18.66 && weight >= 700) ? 3 : 4.5;
				if (value < required) {
					out.push(`text ${element.tagName.toLowerCase()} "${ownText.slice(0, 30)}" ${value.toFixed(2)} < ${required}`);
				}
			}
			// Non-text graphics need 3:1 against what they sit on.
			for (const selector of [".candle-up", ".candle-down", ".series", ".series-2", ".level-stop", ".level-trail"]) {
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
		});

		expect(failures, `${theme} skin: ${failures.join("\n")}`).toEqual([]);
	}
});
