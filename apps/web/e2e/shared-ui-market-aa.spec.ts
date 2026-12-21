// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test, type Page } from "./test";

// The market table and movers are shared UI. Every text pair they paint must
// reach WCAG AA in both skins: the sweep composites each element's colour over
// its real stacked backgrounds rather than assuming a surface.
//
// The board mandates its accent colours as text (the green delta, the amber
// "unknown" badge) and the light skin cannot reach 4.5:1 with them: measured
// 4.14:1 and 3.68:1 on the built surfaces, and the token gate already records
// the green and amber pairs as board exceptions
// (design/contrast-exceptions.json). Those pairs are accepted at no worse
// than their measured board value, less a 0.02-0.03 guard for the
// translucent page layers the token-only composite cannot see (the merged
// position-tile spec floors the same measured pairs at 4.11 and 3.66): a
// pair that regresses past its measured value fails. Anything not listed
// must meet AA. Colours are the board's verbatim tokens.
const BOARD_ACCENT_FLOOR: Record<string, number> = {
	"delta up": 4.11,
	"badge warn": 3.66,
	// The movers' pill deltas are the same green/red tint pairs the tile spec
	// floors as badge ok/err: measured 3.61:1 green and 4.04:1 red in light.
	"delta up pill": 3.58,
	"delta down pill": 4.01,
};

async function sweep(page: Page, selector: string) {
	for (const theme of ["light", "dark"] as const) {
		await page.evaluate((value) => {
			document.documentElement.setAttribute("data-theme", value);
		}, theme);
		await page.waitForFunction((value) => document.documentElement.dataset.theme === value, theme);
		// A skin switch animates colour transitions, so a read taken in the next frame
		// measures the old skin's text on the new background. Wait for them to settle.
		// A cancelled transition rejects its promise, and a new one can start meanwhile, so
		// wait until none is left running.
		await page.evaluate(async () => {
			for (let round = 0; round < 20; round += 1) {
				const running = document.getAnimations().filter((animation) => animation instanceof CSSTransition);
				if (running.length === 0) return;
				await Promise.all(running.map((animation) => animation.finished.catch(() => undefined)));
			}
		});

		const failures = await page.evaluate((input) => {
			const rootSelector = input.selector;
			const boardFloor: Record<string, number> = input.boardFloor;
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
					const rawCls = element instanceof SVGElement ? (element.getAttribute("class") ?? "") : String(element.className);
					// Drop CSS-module hashed tokens so the floor keys by the shared class names.
					const cls = rawCls.split(/\s+/).filter((token) => token && !token.includes("__")).join(" ");
					const floor = document.documentElement.dataset.theme === "light" ? boardFloor[cls] : undefined;
					if (value < required && (floor === undefined || value < floor)) out.push(`${element.tagName.toLowerCase()}.${rawCls} "${ownText.slice(0, 40)}" ${value.toFixed(2)} < ${required}`);
				}
			}
			return out;
		}, { selector, boardFloor: BOARD_ACCENT_FLOOR });

		expect(failures, `${selector} ${theme}: ${failures.join("\n")}`).toEqual([]);
	}
}

test("every text pair in the market table and movers meets AA in both skins", async ({ page }) => {
	test.setTimeout(240_000);
	await page.goto("/markets");
	await expect(page.getByRole("region", { name: "Markets table" })).toBeVisible();
	await sweep(page, '[aria-label="Markets table"]');

	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Movers · 24h", level: 3 })).toBeVisible();
	await sweep(page, ".grid4 .mv");
});
