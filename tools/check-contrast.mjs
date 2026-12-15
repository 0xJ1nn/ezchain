// SPDX-License-Identifier: AGPL-3.0-or-later
// Gate the generated brand tokens against WCAG 2.1 AA for the pairs that carry
// product text. Values come from packages/ui/src/tokens.css, never from a second
// palette. A pair below 4.5 fails unless design/contrast-exceptions.json records
// that the board itself mandates the value and why it cannot be changed here.
// Usage: node tools/check-contrast.mjs [--css <file>]
import { readFileSync } from "node:fs";
import { join } from "node:path";

const args = process.argv.slice(2);
const cssPath = args[args.length - 2] === "--css" ? args[args.length - 1] : null;
const root = new URL("..", import.meta.url).pathname;
const css = readFileSync(cssPath ?? join(root, "packages/ui/src/tokens.css"), "utf8");

function block(start) {
	const open = css.indexOf(start);
	if (open < 0) throw new Error(`missing block ${start}`);
	const body = css.slice(open, css.indexOf("}", open));
	return Object.fromEntries(
		[...body.matchAll(/--([\w-]+):\s*([^;]+);/g)].map(([, name, value]) => [name, value.trim()]),
	);
}

// The approved tokens use glass backgrounds with alpha. Resolve them over the
// canvas before measuring, the way the browser paints them.
function rgba(value) {
	const hexMatch = /^#([0-9a-f]{6})$/i.exec(value);
	if (hexMatch) {
		return [...hexMatch[1].match(/../g)].map((part) => Number.parseInt(part, 16) / 255).concat(1);
	}
	const rgbMatch = /^rgba?\(\s*([\d.]+)[\s,]+([\d.]+)[\s,]+([\d.]+)(?:\s*\/\s*([\d.]+))?\s*\)$/.exec(value);
	if (!rgbMatch) throw new Error(`unsupported colour: ${value}`);
	return [
		Number(rgbMatch[1]) / 255,
		Number(rgbMatch[2]) / 255,
		Number(rgbMatch[3]) / 255,
		rgbMatch[4] === undefined ? 1 : Number(rgbMatch[4]),
	];
}

function over(foreground, background) {
	const alpha = foreground[3];
	return [0, 1, 2].map((index) => foreground[index] * alpha + background[index] * (1 - alpha));
}

function luminance(channels) {
	const linear = channels.map((channel) =>
		channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4,
	);
	return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
}

function ratio(foreground, background, canvas) {
	const canvasChannels = rgba(canvas);
	const backgroundChannels = over(rgba(background), canvasChannels);
	const foregroundChannels = over(rgba(foreground), backgroundChannels);
	const [high, low] = [luminance(foregroundChannels), luminance(backgroundChannels)].sort(
		(x, y) => y - x,
	);
	return (high + 0.05) / (low + 0.05);
}

const exceptions = JSON.parse(readFileSync(join(root, "design/contrast-exceptions.json"), "utf8"));
const pairs = [
	["text-1", "bg-0"],
	["text-1", "bg-1"],
	["text-1", "bg-2"],
	["text-2", "bg-0"],
	["text-2", "bg-1"],
	["text-2", "bg-2"],
	["text-3", "bg-1"],
	["text-3", "bg-2"],
	["green", "bg-1"],
	["red", "bg-1"],
	["amber", "bg-1"],
	["blue", "bg-1"],
	["violet", "bg-1"],
	["on-accent", "green"],
];

const themes = [
	["dark", block(":root {")],
	["light", block('[data-theme="light"] {')],
];
let failures = 0;
for (const [theme, tokens] of themes) {
	for (const [foreground, background] of pairs) {
		const value = ratio(tokens[foreground], tokens[background], tokens["bg-0"]);
		const ok = value >= 4.5;
		const excepted = !ok && Boolean(exceptions[`${theme}:${foreground}/${background}`]);
		if (!ok && !excepted) failures += 1;
		console.log(
			`${ok ? "ok  " : excepted ? "note" : "FAIL"} ${theme} ${foreground}/${background} ${value.toFixed(2)}:1`,
		);
	}
}
if (failures > 0) {
	console.error(`contrast: ${failures} pair(s) below AA without a recorded board exception`);
	process.exit(1);
}
console.log("contrast: ok");
