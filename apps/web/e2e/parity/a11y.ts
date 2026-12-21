// SPDX-License-Identifier: AGPL-3.0-or-later
import path from "node:path";
import { expect, type Page } from "@playwright/test";

const AXE = path.resolve("node_modules/axe-core/axe.min.js");

export interface AxeFinding {
	id: string;
	impact: string | null;
	help: string;
	nodes: string[];
}

/**
 * Runs axe with the WCAG 2.1 A/AA rules and returns the serious and critical
 * findings. The scan runs on the product route, not the board: the board is the
 * reference, the build is what ships.
 */
export async function axeFindings(page: Page): Promise<AxeFinding[]> {
	await page.addScriptTag({ path: AXE });
	return page.evaluate(async () => {
		const axe = (
			window as unknown as {
				axe: {
					run: (
						context: Document,
						options: Record<string, unknown>,
					) => Promise<{
						violations: Array<{
							id: string;
							impact: string | null;
							help: string;
							nodes: Array<{ target: string[] }>;
						}>;
					}>;
				};
			}
		).axe;
		const results = await axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
		});
		return results.violations
			.filter((violation) => violation.impact === "serious" || violation.impact === "critical")
			.map((violation) => ({
				id: violation.id,
				impact: violation.impact,
				help: violation.help,
				nodes: violation.nodes.slice(0, 5).map((node) => node.target.join(" ")),
			}));
	});
}

export interface ContrastFinding {
	selector: string;
	text: string;
	ratio: number;
	required: number;
	foreground: string;
	background: string;
}

/**
 * Measures the rendered text pairs: foreground over the composited background
 * (glass layers included, over the canvas), at AA for the element's size and
 * weight. Background images (the aurora) are not measured; the token-level
 * check in tools/check-contrast.mjs is the authority for those pairs.
 */
export async function contrastFindings(page: Page): Promise<ContrastFinding[]> {
	return page.evaluate(() => {
		type Channels = [number, number, number, number];
		const parse = (value: string): Channels | null => {
			const match = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:\s*[/,]\s*([\d.]+))?\s*\)$/.exec(
				value,
			);
			if (!match) return null;
			return [
				Number(match[1]) / 255,
				Number(match[2]) / 255,
				Number(match[3]) / 255,
				match[4] === undefined ? 1 : Number(match[4]),
			];
		};
		const over = (foreground: Channels, background: Channels): Channels => {
			const alpha = foreground[3];
			return [
				foreground[0] * alpha + background[0] * (1 - alpha),
				foreground[1] * alpha + background[1] * (1 - alpha),
				foreground[2] * alpha + background[2] * (1 - alpha),
				1,
			];
		};
		const luminance = (channels: Channels): number => {
			const linear = channels.slice(0, 3).map((channel) =>
				channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4,
			);
			return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
		};
		const ratio = (foreground: Channels, background: Channels): number => {
			const [high, low] = [luminance(foreground), luminance(background)].sort((a, b) => b - a);
			return (high + 0.05) / (low + 0.05);
		};

		const canvas = parse(getComputedStyle(document.body).backgroundColor) ?? [0, 0, 0, 1];
		const findings: Array<{
			selector: string;
			text: string;
			ratio: number;
			required: number;
			foreground: string;
			background: string;
		}> = [];

		for (const element of Array.from(document.querySelectorAll("body *"))) {
			const directText = Array.from(element.childNodes)
				.filter((node) => node.nodeType === Node.TEXT_NODE)
				.map((node) => node.textContent?.trim() ?? "")
				.join(" ")
				.trim();
			if (!directText) continue;
			const rect = element.getBoundingClientRect();
			if (rect.width < 1 || rect.height < 1) continue;
			const style = getComputedStyle(element);
			if (style.visibility === "hidden" || style.display === "none") continue;
			if (Number(style.opacity) === 0) continue;
			if (element.closest('[aria-hidden="true"], [hidden]')) continue;
			// WCAG does not measure disabled controls, and a logotype is exempt.
			if (element.closest(":disabled, [aria-disabled='true'], .lg")) continue;

			const foreground = parse(style.color);
			if (!foreground) continue;

			// Composite every translucent background layer up to the first opaque one,
			// then over the canvas, the way the browser paints glass.
			const layers: Channels[] = [];
			for (let node: Element | null = element; node; node = node.parentElement) {
				const layer = parse(getComputedStyle(node).backgroundColor);
				if (layer && layer[3] > 0) layers.push(layer);
				if (layer && layer[3] === 1) break;
			}
			let background: Channels = canvas;
			for (const layer of layers.reverse()) background = over(layer, background);
			const painted = over(foreground, background);

			const size = Number.parseFloat(style.fontSize);
			const weight = Number(style.fontWeight);
			const large = size >= 24 || (weight >= 700 && size >= 18.66);
			const required = large ? 3 : 4.5;
			const measured = ratio(painted, background);
			if (measured + 0.005 < required) {
				// A stable name: the nearest ancestor with a class, then the element.
				const parts: string[] = [];
				for (let node: Element | null = element; node && parts.length < 2; node = node.parentElement) {
					const classes =
						typeof node.className === "string"
							? node.className.trim().split(/\s+/).filter(Boolean)
							: [];
					parts.unshift(node.tagName.toLowerCase() + classes.map((name) => `.${name}`).join(""));
					if (classes.length > 0) break;
				}
				findings.push({
					selector: parts.join(" > "),
					text: directText.slice(0, 60),
					ratio: Math.round(measured * 100) / 100,
					required,
					foreground: style.color,
					background: `rgb(${background.slice(0, 3).map((c) => Math.round(c * 255)).join(", ")})`,
				});
			}
		}
		return findings;
	});
}

export function expectNoFindings(findings: unknown[], message: string): void {
	expect(findings, `${message}\n${JSON.stringify(findings, null, 2)}`).toEqual([]);
}
