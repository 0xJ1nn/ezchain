// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The position tile now lives in @ezchain/ui. These tests pin the two things the
// extraction must not change: every state still renders from the one view model,
// and every text pair in the tile meets WCAG AA in both skins.
//
// Both reference surfaces render the same shared component with different data:
// /states uses the eleven-state fixture set, /components one sample. Neither
// copies tile source.

test("the shared tile renders every state on both reference surfaces", async ({ page }) => {
	await page.goto("/states");
	const gallery = page.getByRole("region", { name: "Position tile states" });
	await expect(gallery.locator("article.tile")).toHaveCount(11);

	await page.goto("/components");
	const panel = page.getByRole("heading", { name: "Position tile", level: 2 }).locator("..").locator("..");
	await expect(panel.locator("article.tile")).toHaveCount(1);
});

// The board mandates its accent colours as text on their own tints and the
// light skin cannot reach 4.5:1 with them. The token gate already records the
// green and amber pairs as board exceptions (design/contrast-exceptions.json),
// so the tile check accepts the same pairs at no worse than their measured
// value: a new or worse pair still fails. Anything not listed must meet AA.
//
// The floors are the token pairs' measured light-skin ratios, composited from
// packages/ui/src/tokens.css (--green #078a5f over the tile's --bg-2 on --bg-0
// measures 4.14:1; the badge tints on the same stack measure 3.61:1 green,
// 3.68:1 amber, 4.04:1 red), less a 0.02 guard for the translucent layers the
// page stacks between the tile and the canvas, which the token-only composite
// cannot see. A pair that regresses past its measured board value fails.
const BOARD_ACCENT_FLOOR: Record<string, number> = {
	ok: 4.11,
	"pct ok": 4.11,
	"v ok": 4.11,
	"sub ok": 4.11,
	"net ok": 4.11,
	"badge ok": 3.58,
	"badge warn": 3.66,
	"badge err": 4.01,
};

test("every text pair in the tile meets AA in both skins", async ({ page }) => {
	test.setTimeout(240_000);
	await page.goto("/states");
	await expect(page.getByRole("region", { name: "Position tile states" })).toBeVisible();

	for (const theme of ["light", "dark"] as const) {
		await page.evaluate((value) => {
			document.documentElement.setAttribute("data-theme", value);
		}, theme);
		await page.waitForFunction((value) => document.documentElement.dataset.theme === value, theme);

		const failures = await page.evaluate((boardFloor) => {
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
			): [number, number, number, number] => {
				const a = top[3];
				return [
					top[0] * a + bottom[0] * (1 - a),
					top[1] * a + bottom[1] * (1 - a),
					top[2] * a + bottom[2] * (1 - a),
					1,
				];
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
				for (let index = layers.length - 1; index >= 0; index -= 1) {
					result = over(layers[index] as [number, number, number, number], result);
				}
				return result;
			};

			const out: string[] = [];
			const tiles = document.querySelectorAll("article.tile");
			for (const tile of tiles) {
				const elements = [tile, ...tile.querySelectorAll("*")];
				for (const element of elements) {
					const ownText = [...element.childNodes]
						.filter((node) => node.nodeType === Node.TEXT_NODE)
						.map((node) => node.textContent ?? "")
						.join("")
						.trim();
					if (!ownText) continue;
					const style = getComputedStyle(element);
					if (style.visibility === "hidden" || style.display === "none") continue;
					// Never-painted text (an SVG <title>, a hidden option) has no text pair to measure.
					if (element.getClientRects().length === 0) continue;
					// WCAG 1.4.3 exempts inactive controls; the gallery renders its actions inactive on purpose.
					if (element.closest("[disabled], [aria-disabled='true']")) continue;
					const raw =
						element instanceof SVGElement && style.fill !== ""
							? parse(style.fill)
							: parse(style.color);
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
					const cls =
						element instanceof SVGElement
							? (element.getAttribute("class") ?? "")
							: String(element.className);
					const floor =
						document.documentElement.dataset.theme === "light"
							? boardFloor[cls]
							: undefined;
					if (value < required && (floor === undefined || value < floor)) {
						out.push(
							`${element.tagName.toLowerCase()}.${cls} "${ownText.slice(0, 40)}" ${value.toFixed(2)} < ${required}`,
						);
					}
				}
			}
			return out;
		}, BOARD_ACCENT_FLOOR);

		expect(failures, `${theme} skin: ${failures.join("\n")}`).toEqual([]);
	}
});
