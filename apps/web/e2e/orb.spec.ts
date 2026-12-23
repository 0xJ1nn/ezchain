// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";
import type { Page } from "@playwright/test";

// The orb is one component with the board's frames. These tests read the real
// stylesheet through the gallery: every state renders, both skins colour it from
// tokens, the critical outlines clear AA, and reduced motion removes the loops
// without removing what tells one state from another.

const BOARD_STATES = [
	"idle",
	"listening",
	"speaking",
	"thinking",
	"working",
	"approval",
	"done",
	"stopped",
	"killed",
	"error",
	"budget",
	"unavailable",
];
const PANEL_ONLY = { streaming: "speaking", blocked: "killed" } as const;

function parseRgb(value: string): number[] {
	// color-mix() serialises as color(srgb 0..1 0..1 0..1) in Chrome; plain colours are rgb().
	const srgb = value.match(/color\(srgb ([^)]+)\)/);
	if (srgb) {
		return srgb[1]
			.split(/[\s/]+/)
			.filter(Boolean)
			.slice(0, 3)
			.map((part) => Number(part) * 255);
	}
	const parts = value.match(/\d+(\.\d+)?/g);
	if (!parts || parts.length < 3) throw new Error(`not a colour: ${value}`);
	return parts.slice(0, 3).map(Number);
}

function luminance(rgb: number[]): number {
	const [r, g, b] = rgb.map((raw) => {
		const v = raw / 255;
		return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
	});
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: number[], b: number[]): number {
	const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
	return (hi + 0.05) / (lo + 0.05);
}

async function setTheme(page: Page, theme: "dark" | "light") {
	await page.evaluate((next) => window.localStorage.setItem("ezchain.theme", next), theme);
	await page.reload();
	await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
	// The page starts dark and fades to the stored skin, so a colour read at once is still
	// the old one. Loops never finish; only the fades are waited for.
	await page.evaluate(async () => {
		const fades = document.getAnimations().filter((item) => item instanceof CSSTransition);
		await Promise.allSettled(fades.map((fade) => fade.finished));
	});
}

async function ground(page: Page): Promise<number[]> {
	return parseRgb(await page.locator("body").evaluate((el) => getComputedStyle(el).backgroundColor));
}

function orb(page: Page, state: string) {
	return page.locator(`[data-orb="${state}"] .orb`);
}

test("every board state and both panel-only states render", async ({ page }) => {
	await page.goto("/components");
	const gallery = page.getByTestId("orb-gallery");
	await expect(gallery).toBeVisible();

	const rendered = await gallery
		.locator("[data-orb]")
		.evaluateAll((nodes) => nodes.map((node) => node.getAttribute("data-orb")));
	expect(rendered).toEqual([...BOARD_STATES, ...Object.keys(PANEL_ONLY)]);

	for (const state of [...BOARD_STATES, ...Object.keys(PANEL_ONLY)]) {
		const element = orb(page, state);
		await expect(element).toBeVisible();
		const box = (await element.boundingBox())!;
		expect(Math.round(box.width)).toBe(72);
		await expect(element.locator("circle.a1")).toHaveCount(1);
	}
	// The panel's vocabulary is the board's frames, not a thirteenth drawing.
	await expect(orb(page, "streaming")).toHaveAttribute("data-state", "speaking");
	await expect(orb(page, "blocked")).toHaveAttribute("data-state", "killed");
	await expect(page.getByTestId("panel-orb-gallery").locator("[data-panel]")).toHaveCount(7);

	// Speaking and listening draw the board's voice bars at varied levels, not a
	// plain ring: the gallery passes the board's stand-in signal through voice.
	for (const state of ["listening", "speaking", "streaming"]) {
		const levels = await orb(page, state)
			.locator(".voice i")
			.evaluateAll((bars) =>
				bars.map((bar) => Number(bar.style.getPropertyValue("--v"))),
			);
		expect(levels, `${state} bar count`).toHaveLength(72);
		expect(Math.max(...levels), `${state} tallest bar`).toBeGreaterThan(0.5);
		expect(new Set(levels).size, `${state} varied levels`).toBeGreaterThan(10);
	}
});

test("both skins colour the states, and the critical outlines clear AA", async ({ page }) => {
	await page.goto("/components");
	const strokes: Record<string, Record<string, string>> = {};
	const amber: Record<string, string> = {};

	for (const theme of ["dark", "light"] as const) {
		await setTheme(page, theme);
		const bg = await ground(page);
		strokes[theme] = {};

		for (const state of [...BOARD_STATES, ...Object.keys(PANEL_ONLY)]) {
			const root = orb(page, state);
			strokes[theme][state] = await root
				.locator("circle")
				.first()
				.evaluate((el) => getComputedStyle(el).stroke);
			expect(strokes[theme][state]).not.toBe("none");

			// Every caption is a text pair on the page ground.
			const caption = page.locator(`[data-orb="${state}"] figcaption`);
			const captionColor = parseRgb(await caption.evaluate((el) => getComputedStyle(el).color));
			expect(
				contrast(captionColor, bg),
				`${theme} ${state} caption ${contrast(captionColor, bg).toFixed(2)}`,
			).toBeGreaterThanOrEqual(4.5);
		}

		// The rings that carry a decision at full opacity, against the page ground.
		// The board keeps its agent palette (sky/violet/pink) in the light skin, so
		// the decorative arcs sit below 3:1 there by design — the state is carried
		// by the label, the core and the dash patterns, not by arc contrast. The
		// decision rings (the amber count ring, the error arc, the kill core) are
		// the ones that must clear AA, in both skins.
		for (const [state, selector] of [
			["approval", "circle.count"],
			["budget", "circle.count"],
			["error", "circle.a1"],
		] as const) {
			const colour = await orb(page, state)
				.locator(selector)
				.evaluate((el) => getComputedStyle(el).stroke);
			if (state === "approval") amber[theme] = colour;
			const stroke = parseRgb(colour);
			expect(
				contrast(stroke, bg),
				`${theme} ${state} ${selector} ${contrast(stroke, bg).toFixed(2)}`,
			).toBeGreaterThanOrEqual(3);
		}

		// The kill frame's signal is the flattened core, whose glow is the red token.
		const core = orb(page, "blocked").locator(".core");
		await expect(core).toHaveCSS("border-radius", "999px");
		const glow = parseRgb(await core.evaluate((el) => getComputedStyle(el).boxShadow));
		expect(contrast(glow, bg), `${theme} kill core`).toBeGreaterThanOrEqual(3);
	}

	// Amber is a different token in each skin, so the approval ring proves the skin
	// actually reaches the orb rather than staying on its dark values.
	expect(amber.dark).not.toBe(amber.light);
	expect(strokes.dark.approval).not.toBe(strokes.light.approval);
});

test("reduced motion removes the loops and keeps the state information", async ({ page }) => {
	await page.goto("/components");
	await page.emulateMedia({ reducedMotion: "reduce" });

	for (const state of [...BOARD_STATES, ...Object.keys(PANEL_ONLY)]) {
		const root = orb(page, state);
		for (const selector of ["circle.a1", "circle.count", ".aura"]) {
			const animation = await root
				.locator(selector)
				.evaluate((el) => getComputedStyle(el).animationName);
			expect(animation, `${state} ${selector}`).toBe("none");
		}
	}

	// Colour and shape still separate the states: approval keeps its full count
	// ring, the kill frame stays a red line, and idle stays a blue arc.
	await expect(orb(page, "approval").locator("circle.count")).toHaveCSS("opacity", "1");
	await expect(orb(page, "idle").locator("circle.count")).toHaveCSS("opacity", "0");
	await expect(orb(page, "blocked").locator(".core")).toHaveCSS("border-radius", "999px");
	const idle = parseRgb(await orb(page, "idle").locator("circle.a1").evaluate((el) => getComputedStyle(el).stroke));
	const approval = parseRgb(
		await orb(page, "approval").locator("circle.count").evaluate((el) => getComputedStyle(el).stroke),
	);
	expect(idle).not.toEqual(approval);
});
