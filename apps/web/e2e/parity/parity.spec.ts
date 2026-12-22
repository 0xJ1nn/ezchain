// SPDX-License-Identifier: AGPL-3.0-or-later
import { execFileSync } from "node:child_process";
import { appendFileSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { axeFindings, contrastFindings, expectNoFindings } from "./a11y";
import { boardUrl, PAIRS, screenSelector, SKINS, VIEWPORTS, type Pair, type Skin } from "./board-map";

const OUT = path.resolve(process.env.EZCHAIN_PARITY_OUT ?? "test-results/parity");
const BASE_URL = `http://127.0.0.1:${process.env.EZCHAIN_PW_PORT ?? ""}`;
const DELTAS_FILE = path.resolve("../../design/OWNER-APPROVED-DELTAS.md");
// Known sub-AA text pairs. Every entry is a design-token pair the board itself
// carries, recorded with a reason instead of silently dropped; #344 tracks the light
// skin. A pair not in this file fails the run. EZCHAIN_PARITY_RECORD=1 records.
const BASELINE_FILE = path.resolve("../../design/parity-a11y-baseline.json");
const BASELINE = existsSync(BASELINE_FILE)
	? (JSON.parse(readFileSync(BASELINE_FILE, "utf8")) as { entries: string[] })
	: { entries: [] };
const RECORD = process.env.EZCHAIN_PARITY_RECORD === "1";
const CAPTURES = path.join(OUT, "captures.jsonl");
const SIGNATURES = path.join(OUT, "contrast-signatures.txt");

interface Capture {
	pair: Pair;
	viewport: { width: number; height: number };
	skin: Skin;
	board: string;
	build: string;
	missing: string[];
}

function slug(route: string): string {
	return route === "/" ? "home" : route.replace(/^\//, "").replace(/[/?&=]+/g, "-");
}

async function waitForHydration(page: Page): Promise<void> {
	await page.waitForFunction(() => document.documentElement.dataset.hydrated === "true", undefined, {
		timeout: 30_000,
	});
}

async function landmarks(page: Page): Promise<string[]> {
	return page.evaluate(() => {
		const order: string[] = [];
		for (const element of Array.from(document.querySelectorAll("aside, header, main"))) {
			const name = element.matches("aside")
				? "menu"
				: element.matches("header")
					? "topbar"
					: element.matches("main")
						? "main"
						: null;
			if (name && !order.includes(name)) order.push(name);
		}
		return order;
	});
}

// The board screen's card headings in board order, and which of them the build shows.
async function sections(page: Page, pair: Pair): Promise<{ missing: string[] }> {
	const selector = screenSelector(pair);
	if (!selector) return { missing: [] };
	const board = await page
		.locator(`${selector} h3`)
		.allInnerTexts()
		.then((texts) => texts.map((text) => text.trim()).filter(Boolean));
	const build = await page
		.locator("main h2, main h3")
		.allInnerTexts()
		.then((texts) => texts.map((text) => text.trim()).filter(Boolean));
	return {
		missing: board.filter(
			(heading) =>
				!build.some((text) => text.toLowerCase().includes(heading.toLowerCase())),
		),
	};
}

for (const pair of PAIRS) {
	for (const viewport of VIEWPORTS) {
		for (const skin of SKINS) {
			test(`${pair.label} ${pair.route} at ${viewport.width}×${viewport.height} ${skin}`, async ({
				page,
			}) => {
				mkdirSync(OUT, { recursive: true });
				const name = `${slug(pair.route)}-${viewport.width}-${skin}`;
				const boardShot = path.join(OUT, `${name}-board.png`);
				const buildShot = path.join(OUT, `${name}-build.png`);

				await page.setViewportSize({ width: viewport.width, height: viewport.height });
				await page.addInitScript(
					([theme]) => window.localStorage.setItem("ezchain.theme", theme),
					[skin],
				);
				const requests: string[] = [];
				page.on("request", (request) => requests.push(request.url()));

				const response = await page.goto(pair.route);
				expect(response, `${pair.route} response`).not.toBeNull();
				await waitForHydration(page);

				// Shell landmarks and their order, matching the board's shell.
				expect(await landmarks(page), `${pair.route} landmark order`).toEqual([
					"menu",
					"topbar",
					"main",
				]);
				const visible = (selector: string) =>
					page.locator(selector).filter({ visible: true }).first();
				await expect(visible("nav.sidebar"), `${pair.route} side menu`).toBeVisible();
				await expect(visible("header.topbar"), `${pair.route} top bar`).toBeVisible();
				await expect(visible("main#main"), `${pair.route} main`).toBeVisible();

				// The visible mode and kill controls. The board hides the mode chip on a
				// phone, so there it is the kill control that must stay reachable.
				if (viewport.width >= 641) {
					await expect(visible(".topbar .mode"), `${pair.route} mode`).toContainText(/PAPER|LIVE/);
				}
				await expect(visible(".topbar .kill-wrap button"), `${pair.route} kill`).toBeVisible();

				// The fixture label wherever fixture sample data is shown.
				if ((process.env.EZCHAIN_WEB_MODE ?? "fixture") === "fixture") {
					await expect(visible(".fixture-banner"), `${pair.route} fixture label`).toContainText(
						"Fixture preview",
					);
				}

				// Every focusable table region is keyboard reachable with a name, and its
				// header cells are scoped. Static tables outside a region are covered by
				// the axe scan, not by this contract.
				const tables = page.locator("main table");
				for (let index = 0; index < (await tables.count()); index += 1) {
					const table = tables.nth(index);
					const region = table.locator("xpath=ancestor::*[@role='region'][1]");
					if ((await region.count()) === 0) continue;
					await expect(region.first(), `${pair.route} table ${index} region`).toHaveAttribute(
						"tabindex",
						"0",
					);
					await expect(region.first(), `${pair.route} table ${index} region name`).toHaveAttribute(
						"aria-label",
						/.+/,
					);
					const headers = table.locator("thead th");
					for (let cell = 0; cell < (await headers.count()); cell += 1) {
						expect(
							await headers.nth(cell).getAttribute("scope"),
							`${pair.route} table ${index} header ${cell} scope`,
						).toBe("col");
					}
				}

				// No external font request: the app self-hosts Geist.
				const fonts = requests.filter((url) => /\.(woff2?|ttf|otf)(\?|$)/.test(url));
				for (const url of fonts) {
					expect(url.startsWith(BASE_URL), `${pair.route} external font ${url}`).toBe(true);
				}

				await page.screenshot({ path: buildShot });

				const axe = await axeFindings(page);
				const contrast = await contrastFindings(page);
				// axe's gradient-over-glass contrast estimate is replaced by the rendered
				// scan below, which composites the real background layers.
				expectNoFindings(
					axe.filter((finding) => finding.id !== "color-contrast"),
					`${pair.route} axe`,
				);
				const signatures = [...new Set(contrast.map((finding) => `contrast:${finding.selector}`))].sort();
				if (RECORD) {
					appendFileSync(SIGNATURES, `${signatures.join("\n")}\n`);
				} else {
					const known = new Set(BASELINE.entries);
					expect(
						signatures.filter((signature) => !known.has(signature)),
						`${pair.route} has sub-AA pairs not recorded in ${path.basename(BASELINE_FILE)}`,
					).toEqual([]);
				}

				// The board capture of the same screen, viewport and skin.
				await page.goto(boardUrl(pair, skin));
				const selector = screenSelector(pair);
				await expect(page.locator(selector ?? "body").first()).toBeVisible();
				await page.evaluate(() => document.fonts.ready);
				const capture: Capture = {
					pair,
					viewport,
					skin,
					board: boardShot,
					build: buildShot,
					missing: [],
				};
				if (selector) {
					await expect(page.locator(selector)).toHaveClass(/\bon\b/);
					capture.missing = (await sections(page, pair)).missing;
				}
				await page.screenshot({ path: boardShot });
				// Appended per test so a worker restart never loses an earlier route.
				appendFileSync(CAPTURES, `${JSON.stringify(capture)}\n`);
			});
		}
	}
}

test("the token contrast check passes", () => {
	execFileSync("node", ["../../tools/check-contrast.mjs"], { stdio: "pipe" });
});

test.afterAll(() => {
	mkdirSync(OUT, { recursive: true });
	if (RECORD && existsSync(SIGNATURES)) {
		const observed = readFileSync(SIGNATURES, "utf8")
			.split("\n")
			.map((line) => line.trim())
			.filter(Boolean);
		const entries = [...new Set([...BASELINE.entries, ...observed])].sort();
		writeFileSync(
			BASELINE_FILE,
			`${JSON.stringify(
				{
					reason:
						"Known sub-AA text pairs, each a design-token pair the board carries; #344 tracks the light skin. A pair not listed here fails the parity gate.",
					owner: "pending owner decision",
					entries,
				},
				null,
				2,
			)}\n`,
		);
	}

	const captures = existsSync(CAPTURES)
		? readFileSync(CAPTURES, "utf8")
				.split("\n")
				.filter(Boolean)
				.map((line) => JSON.parse(line) as Capture)
		: [];
	const rows = captures
		.map(
			(capture) =>
				`<h2>${capture.pair.label} ${capture.pair.route} · ${capture.viewport.width}×${capture.viewport.height} · ${capture.skin}</h2>` +
				`<div class="row"><div class="col"><div class="lbl">board (${capture.pair.board})</div><img src="${path.basename(capture.board)}"></div>` +
				`<div class="col"><div class="lbl">build</div><img src="${path.basename(capture.build)}"></div></div>`,
		)
		.join("\n");
	writeFileSync(
		path.join(OUT, "index.html"),
		`<!doctype html><meta charset="utf-8"><title>Parity captures</title><style>body{margin:0;padding:16px;background:#111;color:#eee;font:14px sans-serif}.row{display:flex;gap:12px;margin-bottom:20px;align-items:flex-start}.col{flex:1}.col img{max-width:100%;border:1px solid #333;display:block}.lbl{color:#bbb;font-size:12px;margin-bottom:4px}</style>\n${rows}\n`,
	);

	const withMissing = captures.filter((capture) => capture.missing.length > 0);
	writeFileSync(
		path.join(OUT, "observed-deltas.md"),
		[
			"# Observed board/build differences",
			"",
			`Board source: ${process.env.EZCHAIN_BOARD_URL ?? "http://127.0.0.1:8791"}`,
			`Deltas file: ${path.relative(process.cwd(), DELTAS_FILE)}`,
			"",
			"## Board headings the build does not show",
			"",
			...(withMissing.length > 0
				? withMissing.map(
						(capture) =>
							`- ${capture.pair.label} (${capture.pair.route}) ${capture.viewport.width}px ${capture.skin}: ${capture.missing.join(", ")}`,
					)
				: ["- none"]),
		].join("\n") + "\n",
	);
});
