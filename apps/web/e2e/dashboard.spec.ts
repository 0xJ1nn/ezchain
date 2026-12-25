// SPDX-License-Identifier: AGPL-3.0-or-later
import { createServer, type Server } from "node:http";
import { dailyLossLabel, realizedToday } from "../lib/home-risk";
import { formatPercent } from "../lib/live-format";
import { expect, test } from "./test";
import { PROXY_TEST_API_URL } from "./proxy-env";

// Fixture-mode cases render the sample shell. The mode chip cases need the web server to
// read an API answer, which fixture mode never does, so they run under
// EZCHAIN_WEB_MODE=live and are skipped otherwise — the same gate the topbar kill-switch
// cases use.
const live = process.env.EZCHAIN_WEB_MODE === "live";
const apiPort = Number(new URL(process.env.EZCHAIN_API_URL ?? PROXY_TEST_API_URL).port || 80);

// These cases drive the fixture sample state; the server-read cases at the end run under
// EZCHAIN_WEB_MODE=live and are skipped otherwise, and vice versa.
const fixtureOnly =
	"drives the fixture sample state; server-read behaviour is covered by the EZCHAIN_WEB_MODE=live cases";

test("dashboard renders from fixtures with no external requests", async ({ page }) => {
	const external: string[] = [];
	page.on("request", (request) => {
		const url = new URL(request.url());
		if (url.protocol === "http:" || url.protocol === "https:") {
			if (url.hostname !== "127.0.0.1" && url.hostname !== "localhost") {
				external.push(request.url());
			}
		}
	});

	await page.goto("/");
	await expect(page.getByRole("heading", { name: "Holdings", level: 3 })).toBeVisible();
	await expect(page.locator(".summary .v.xl")).toHaveText("—");
	await expect(page.getByText(/1 holding unpriced/i).first()).toBeVisible();
	await expect(
		page.locator(".topbar").getByRole("button", { name: /Kill switch: RELEASED/ }),
	).toBeVisible();

	// Equity is a composition, not a single understated number: the unknown asset is
	// preserved with nulls, and no share or fake total is invented.
	await expect(page.getByRole("heading", { name: "Allocation", level: 3 })).toBeVisible();
	// An unpriced holding is never a segment nor part of a total, but the board's list
	// still names it with a dashed swatch and an em dash carrying its reason.
	const allocationCard = page
		.locator(".card")
		.filter({ has: page.getByRole("heading", { name: "Allocation" }) });
	const unpricedRow = allocationCard.locator(".alloc .alist .r").filter({ hasText: "unpriced" });
	await expect(unpricedRow).toHaveCount(1);
	await expect(unpricedRow.locator("b")).toHaveText("—");
	// The 24h change needs the performance read, which fixture mode never fakes.
	const changeTile = page.locator(".summary .label", { hasText: "24h change" }).locator("..");
	await expect(changeTile.locator(".v")).toHaveText("—");
	await expect(changeTile.locator("small")).toHaveText("24h portfolio change not reported");
	const assets = page.getByRole("table", { name: "Holdings" });
	await expect(assets.locator("tbody tr")).toHaveCount(4);
	const mochi = assets.locator("tbody tr").filter({ hasText: "MOCHI" });
	// Value, P&L and Share stay unknown for an unpriced holding (no invented number).
	await expect(mochi.locator("td").nth(1)).toHaveText("—"); // Value
	await expect(mochi.locator("td").nth(2)).toHaveText("—"); // P&L
	await expect(mochi.locator("td").nth(3)).toHaveText("—"); // Share
	await expect(page.getByText("$9,870.80")).toHaveCount(0);
	await expect(page.getByText("unknown mark excluded")).toHaveCount(0);

	expect(external, `unexpected external requests: ${external.join(", ")}`).toEqual([]);
});

// The board's Home is a two-column page: the left column holds the portfolio card and
// Holdings, and the right column holds Allocation, Risk and Today.
test("the home renders the board's right column and the 1W default range", async ({ page }) => {
	await page.goto("/");

	await expect(page.locator(".two > .col.side3 h3")).toHaveText([
		"Allocation",
		"Risk",
		"Today",
	]);
	const ranges = page.locator(".card.pv .seg a");
	await expect(ranges).toHaveText(["1D", "1W", "1M", "1Y", "All"]);
	await expect(page.locator('.card.pv .seg a[aria-current="page"]')).toHaveText("1W");
});

// A range control that changes the highlighted button but not the line would be inert.
// Each selection filters the series to its own window, so the plotted point count moves.
test("the range buttons redraw the equity series", async ({ page }) => {
	await page.goto("/");

	const line = page.getByTestId("equity-series");
	const countPoints = async () => {
		const d = await line.getAttribute("d");
		return d === null ? 0 : (d.match(/[ML]/g) ?? []).length;
	};
	expect(await countPoints()).toBe(6);

	await page.locator('.card.pv .seg a[data-range="1D"]').click();
	await page.waitForURL(/range=1D/);
	await expect(page.locator('.card.pv .seg a[aria-current="page"]')).toHaveText("1D");
	expect(await countPoints()).toBe(2);

	await page.locator('.card.pv .seg a[data-range="All"]').click();
	await page.waitForURL(/range=All/);
	expect(await countPoints()).toBe(6);
});

// The board's Holdings table has these columns in this order; an extra or missing column
// is a port defect, so the whole row is pinned.
test("the holdings table has exactly the board's columns", async ({ page }) => {
	await page.goto("/");
	const table = page.getByRole("table", { name: "Holdings" });
	expect(await table.locator("thead th").allTextContents()).toEqual([
		"Asset",
		"Value",
		"P&L",
		"Share",
		"Liquidity",
		"Exits",
	]);
	// The board's header: its title at the card size, then Customize with the sliders
	// icon and Portfolio with its chevron.
	const card = page.locator(".card").filter({ has: table });
	const customize = card.getByRole("button", { name: "Customize" });
	await expect(customize).toBeVisible();
	await expect(customize.locator("svg")).toHaveCount(1);
	const portfolio = card.getByRole("link", { name: "Portfolio" });
	await expect(portfolio).toBeVisible();
	await expect(portfolio.locator("svg")).toHaveCount(1);
	// The board's .tbl th is sentence case on the card, not an uppercase band.
	const header = table.locator("thead th").first();
	expect(await header.evaluate((el) => getComputedStyle(el).textTransform)).toBe("none");
	expect(await header.evaluate((el) => getComputedStyle(el).backgroundColor)).toBe(
		"rgba(0, 0, 0, 0)",
	);
	// The board's .tbl td is mono (numbers, share, liquidity), so the cell font is Geist Mono.
	const numeric = await table
		.locator("tbody tr")
		.first()
		.locator("td")
		.nth(1)
		.evaluate((el) => getComputedStyle(el).fontFamily);
	expect(numeric.toLowerCase()).toMatch(/geist\s*mono/);
	// The asset cell is the board's ezAsset: full name over SYM · [chain mark] Chain.
	const asset = table.locator("tbody tr").first().locator("td").first();
	await expect(asset.locator(".nm")).not.toHaveText("");
	await expect(asset.locator(".where .chain .chimg")).toHaveCount(1);
});

// The board's Holdings header Customize shows and hides its columns and remembers the
// choice; a button that does nothing would be the dead control the review rejects.
test("customize toggles the board's holdings columns", async ({ page }) => {
	await page.goto("/");
	const table = page.getByRole("table", { name: "Holdings" });
	await expect(table.locator("thead th")).toHaveCount(6);

	await page.getByRole("button", { name: "Customize" }).click();
	const menu = page.getByRole("menu", { name: "Holdings fields" });
	await expect(menu).toBeVisible();
	await menu.getByLabel("Balance").check();
	await expect(table.locator("thead th")).toHaveCount(7);
	await expect(table.locator("thead th").nth(1)).toHaveText("Balance");

	await menu.getByRole("button", { name: "Reset" }).click();
	await expect(table.locator("thead th")).toHaveCount(6);
});

// The board's portfolio chart is an area with its own axis, not a bare line: gridlines,
// a right-hand price axis, short date ticks, the fill and the last-value tag.
test("the equity chart draws the board's area, grid and axis", async ({ page }) => {
	await page.goto("/");

	const chart = page.locator(".card.pv svg.ezc");
	await expect(chart).toBeVisible();
	await expect(chart.locator(".lineview path.f")).toHaveAttribute("fill", /^url\(#/);
	await expect(chart.locator(".lineview path.l")).toHaveAttribute("d", /^M/);
	// The board's price ticks at its own one-decimal formatter, thinned when a narrow
	// range would repeat a label, plus one date tick per plotted window label.
	const axis = await chart.locator(".axis text").allTextContents();
	const prices = axis.filter((text) => /^\$-?\d+\.\dK$/.test(text));
	expect(prices.length).toBeGreaterThanOrEqual(2);
	expect(new Set(prices).size).toBe(prices.length);
	await expect(chart.locator(".axis text").nth(prices.length)).toHaveText(/^[A-Z][a-z]{2} \d{1,2}$/);
	await expect(chart.locator(".grid line")).toHaveCount(prices.length + 6);
	// The plot spans its full width: the line starts at the left edge and its last point
	// meets the price-tag column, with no half-candle gap after it.
	const d = await chart.locator(".lineview path.l").getAttribute("d");
	const xs = [...(d ?? "").matchAll(/[ML]([\d.]+) /g)].map((match) => Number(match[1]));
	expect(xs[0]).toBe(0);
	expect(xs[xs.length - 1]).toBe(638);
	// The fixture series ends below its previous point, so the tag is the red one.
	await expect(chart.locator(".lastp.d rect")).toHaveCount(1);
	await expect(chart.locator(".lastp text")).toHaveText(/^\$-?[\d.]+K$/);
});

// Board Home's Risk card carries no kill switch row: the switch lives in the top bar.
test("the home risk card carries no kill switch row", async ({ page }) => {
	test.skip(live, fixtureOnly);
	await page.goto("/");

	const risk = page.locator(".card").filter({ has: page.getByRole("heading", { name: "Risk", level: 3 }) });
	await expect(risk).toBeVisible();
	await expect(risk).not.toContainText("Kill switch");
	await expect(page.locator(".topbar").getByRole("button", { name: /Kill switch:/ })).toBeVisible();
});

// A failed performance read is unknown, never zero: the loss-limit line must not print
// "$0.00 used today" when the realized figure did not answer. The fixture page cannot
// reach that pair (its limits read always fails), so the mapping is pinned directly.
test("the daily loss line is unknown, never zero, when the performance read fails", () => {
	expect(dailyLossLabel("750", null)).toBe("Used today: — · performance read unavailable");
	expect(dailyLossLabel("750", "-12.5")).toBe("$12.50 used today");
	expect(dailyLossLabel("750", "3")).toBe("$0.00 used today");
	expect(dailyLossLabel(null, null)).toBe("The limit read is unavailable");
});

// "Realized today" is the server's own row for its UTC day (the window the daily-loss
// check counts), never the all-time realized total.
test("realized today reads the server's today row", () => {
	const asOf = "2026-12-07T02:35:40+00:00";
	const daily = [
		{ date: "2026-12-06", realized_usd: "-40.00", fees_usd: "0" },
		{ date: "2026-12-07", realized_usd: "-12.5", fees_usd: "0" },
	];
	expect(realizedToday(asOf, daily)).toBe("-12.5");
	// No row for today means no group booked today: a known zero, not a guess.
	expect(realizedToday(asOf, daily.slice(0, 1))).toBe("0");
	// A group that started yesterday is yesterday's, exactly as the server counts it.
	expect(realizedToday("2026-12-08T00:00:01+00:00", daily)).toBe("0");
});

// The board labels the tile "Win rate · 30d", so the value must be the unit-bearing
// server percentage and never a bare number.
test("the win rate tile formats the server percent with its unit", () => {
	expect(formatPercent("62.5")).toBe("62.5%");
	expect(formatPercent("0")).toBe("0%");
	expect(formatPercent(null)).toBe("—");
});

// The board's Home carries a Risk card, not the old two-level switch panel. Arming from
// the topbar must still move the switch, and the level detail and manual-order caveat
// must still be reachable on /risk.
test("arming from the topbar updates the switch", async ({ page }) => {
	test.skip(live, fixtureOnly);
	await page.route("**/api/v1/system/kill-switch", async (route) => {
		if (route.request().method() !== "POST") {
			await route.continue();
			return;
		}
		const body = route.request().postDataJSON() as { active: boolean; reason: string };
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				active: body.active,
				reason: body.reason,
				updated_at: "2026-11-13T12:09:00Z",
				scope: "global",
				scopes: ["global", "strategy"],
			}),
		});
	});

	await page.goto("/");
	const card = page.locator(".card").filter({ has: page.getByRole("heading", { name: "Risk", level: 3 }) });
	const control = page.locator(".topbar").getByRole("button", { name: /Kill switch:/ });
	await expect(control).toHaveAttribute("aria-label", /Kill switch: RELEASED/);

	await control.click();
	const dialog = page.getByRole("dialog", { name: "Arm the kill switch?" });
	await dialog.getByLabel("Reason for the operator log").fill("e2e: topbar scope");
	await dialog.getByRole("button", { name: "Confirm arm" }).click();

	await expect(control).toHaveAttribute("aria-label", /Kill switch: ARMED/);
	await expect(card).not.toContainText("Kill switch");
	await expect(page.getByText("HALTED", { exact: true })).toHaveCount(0);

	// The levels and the manual-order caveat live on /risk, not on the board's Home card.
	await page.goto("/risk");
	await expect(page.getByText("Global", { exact: true })).toBeVisible();
	await expect(page.getByText("Strategy", { exact: true })).toBeVisible();
	await expect(page.getByText("KILL_SWITCH_ACTIVE", { exact: true })).toBeVisible();
	await expect(page.getByText(/Manual paper orders are entries/)).toBeVisible();
	await expect(page.getByText(/exits, stops and reduce-only sells still settle/i)).toBeVisible();
});

test("dashboard renders a complete server composition with shares", async ({ page }) => {
	await page.goto("/?state=complete");

	await expect(page.locator(".summary .v.xl")).toHaveText("$9,845.80");
	await expect(page.getByText(/equity unavailable/i)).toHaveCount(0);
	await expect(page.getByRole("heading", { name: "Holdings", level: 3 })).toBeVisible();

	const assets = page.getByRole("table", { name: "Holdings" });
	await expect(assets.locator("tbody tr")).toHaveCount(3);
	// BONK share is the server-computed share (0.64%).
	await expect(
		assets.locator("tbody tr").filter({ hasText: "BONK" }).locator("td").nth(3),
	).toHaveText("0.64%");
	// Cash is surfaced in the summary strip (board Home shows cash there, not as a holdings row).
	await expect(page.locator(".summary")).toContainText("$9,709.36");

	// Allocation is the board's segmented bar: cash plus each holding chain, and the
	// board's list repeats every segment with its money value and share.
	const allocation = page.locator(".card").filter({ has: page.getByRole("heading", { name: "Allocation" }) });
	await expect(allocation).toBeVisible();
	await expect(allocation.locator(".alloc .stack i")).toHaveCount(3);
	await expect(allocation.locator(".alloc .alist .r")).toHaveCount(3);
	await expect(allocation.locator(".alloc .alist .r").first().locator("b")).toHaveText(/^\$/);
	await expect(allocation.locator(".alloc .alist .r").first().locator("small")).toHaveText(/%$/);
	// The bar is an image with a text alternative naming each segment and its share.
	const bar = allocation.locator(".alloc .stack");
	await expect(bar).toHaveAttribute("role", "img");
	await expect(bar).toHaveAttribute("aria-label", /^Allocation by chain: .+ \d+(\.\d+)?%/);

	// The stale SCAM mark is still rendered as a position row with its values (no fake freshness).
	const scam = assets.locator("tbody tr").filter({ hasText: "SCAM" });
	await expect(scam).toContainText("SCAM");
	await expect(scam.locator("td").nth(1)).toHaveText("$5.70"); // Value
	await expect(scam.locator("td").nth(3)).toHaveText("0.06%"); // Share
});

// Invariant 10: the server owns the position model. The position read carries no P&L
// percentage, so a known P&L shows its money line and the percentage line is the unknown
// dash; the page must never derive one from avg cost × quantity.
test("the holdings P&L percentage is never derived from cost basis", async ({ page }) => {
	await page.goto("/?state=complete");

	const assets = page.getByRole("table", { name: "Holdings" });
	const bonk = assets.locator("tbody tr").filter({ hasText: "BONK" }).locator("td").nth(2);
	await expect(bonk).toContainText("$"); // the server's money line is shown
	await expect(bonk).not.toContainText("%");
	await expect(bonk).toContainText("—"); // the percentage line is unknown, not computed
});

// The board's Allocation is one segmented bar and its By chain / By type switch regroups
// it. An inert switch would be a port defect.
test("the allocation switch regroups the bar", async ({ page }) => {
	await page.goto("/?state=complete");
	const card = page
		.locator(".card")
		.filter({ has: page.getByRole("heading", { name: "Allocation" }) });
	const stack = card.locator(".alloc .stack");
	await expect(stack.locator("i")).toHaveCount(3);
	// The board's bar: 8 px tall with a 2 px gap between the coloured segments.
	expect(await stack.evaluate((el) => getComputedStyle(el).height)).toBe("8px");
	expect(await stack.evaluate((el) => getComputedStyle(el).gap)).toBe("2px");
	const widths = await stack
		.locator("i")
		.evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().width));
	expect(widths.every((width) => width > 0)).toBe(true);
	expect(widths[0]).toBeGreaterThan(widths[1]);

	await card.getByRole("button", { name: "By type" }).click();
	await expect(card.getByRole("button", { name: "By type" })).toHaveAttribute(
		"aria-pressed",
		"true",
	);
	await expect(stack.locator("i")).toHaveCount(2);
	await expect(card.locator(".alloc .alist .r")).toHaveCount(2);

	await card.getByRole("button", { name: "By chain" }).click();
	await expect(stack.locator("i")).toHaveCount(3);
	await expect(card.locator(".alloc .alist .r")).toHaveCount(3);
});

test("an unmarked row never shows a source or age as its mark", async ({ page }) => {
	await page.goto("/?state=unpriced-source");

	const assets = page.getByRole("table", { name: "Holdings" });
	const mochi = assets.locator("tbody tr").filter({ hasText: "MOCHI" });
	await expect(mochi).toBeVisible();
	await expect(mochi.locator("td").nth(1)).toHaveText("—"); // Value
	await expect(mochi.locator("td").nth(2)).toHaveText("—"); // P&L
	await expect(mochi.locator("td").nth(3)).toHaveText("—"); // Share
	// No source or age is shown as a mark for an unmarked row.
	await expect(mochi).not.toContainText("dexscreener");
	await expect(mochi).not.toContainText("ago");
});

test("eleven positions across chains render every row without overflow", async ({ page }) => {
	await page.goto("/?state=many");

	await expect(page.getByText(/equity unavailable/i)).toHaveCount(0);
	const assets = page.getByRole("table", { name: "Holdings" });
	await expect(assets.locator("tbody tr")).toHaveCount(11); // eleven positions (cash is shown in summary on board Home)
	await expect(assets.locator('tbody tr a[href^="/tokens/"]')).toHaveCount(11);
	// No exit is armed in the fixture, so every row offers the board's "Add exits".
	await expect(assets.locator('tbody tr a[href="/exits"]')).toHaveCount(11);
	await expect(assets.locator("thead th").last()).toHaveText("Exits");
	await expect(assets.locator("tbody tr").first().locator("td").last()).toHaveText("Add exits");
	for (const symbol of ["ABT", "SOLA", "ETHA", "BCP", "JUP", "UNI", "DEG", "PYT", "MKR", "TOS", "ORC"]) {
		await expect(assets.locator("tbody tr").filter({ hasText: symbol }).first()).toBeVisible();
	}
	await expect(assets.locator("tbody tr").filter({ hasText: "ABT" }).locator("td").nth(3)).toHaveText(
		"1.00%",
	);
	await expect(page.getByRole("heading", { name: "Allocation", level: 3 })).toBeVisible();

	const overflow = await page.evaluate(
		() => document.documentElement.scrollWidth - document.documentElement.clientWidth,
	);
	expect(overflow).toBeLessThanOrEqual(1);
});

test("a single position renders its row and settlement cash without overflow", async ({ page }) => {
	await page.goto("/?state=single");

	await expect(page.getByText(/equity unavailable/i)).toHaveCount(0);
	const assets = page.getByRole("table", { name: "Holdings" });
	await expect(assets.locator("tbody tr")).toHaveCount(1);
	await expect(assets.locator('tbody tr a[href^="/tokens/"]')).toHaveCount(1);
	await expect(assets.locator('tbody tr a[href="/exits"]')).toHaveCount(1);
	const aero = assets.locator("tbody tr").filter({ hasText: "AERO" });
	await expect(aero).toBeVisible();
	await expect(aero.locator("td").nth(3)).toHaveText("0.15%");
	// Cash is shown in the summary strip on board Home (not as a holdings row).
	await expect(page.locator(".summary")).toContainText("$9,990.00");
	await expect(page.getByRole("heading", { name: "Allocation", level: 3 })).toBeVisible();

	const overflow = await page.evaluate(
		() => document.documentElement.scrollWidth - document.documentElement.clientWidth,
	);
	expect(overflow).toBeLessThanOrEqual(1);
});

test("a flat account has a cash-only composition and no invented total", async ({ page }) => {
	await page.goto("/?state=flat");

	await expect(page.locator(".summary .v.xl")).toHaveText("$10,000.00");
	await expect(page.getByText(/equity unavailable/i)).toHaveCount(0);
	await expect(page.getByText("The paper account is flat. No holdings to display.")).toBeVisible();
	await expect(page.locator(".summary")).toContainText("$10,000.00");
});

test("fixture mode is labelled and never claims live data", async ({ page }) => {
	await page.goto("/");
	await expect(page.getByText("FIXTURE", { exact: true }).first()).toBeVisible();
	// The shell banner and the Home note both say "Fixture preview"; exact matches the
	// banner's own label, not the longer note sentence.
	await expect(page.getByText("Fixture preview", { exact: true })).toBeVisible();
	await expect(page.getByText("LIVE PAPER API")).toHaveCount(0);
	await expect(page.getByText("live checks")).toHaveCount(0);
});

test("unknown routes return 404 with the shell", async ({ page }) => {
	const response = await page.goto("/not-a-route");
	expect(response?.status()).toBe(404);
	await expect(page.getByRole("heading", { name: "Not found", level: 1 })).toBeVisible();
});

// The widest fixture equity, so every layout case is measured against the real worst case
// the sample data can produce.
const WIDEST_FIXTURE_EQUITY = "$10,000.00";

/** Measure the hero glyphs, its tile and the band with rects, not scroll geometry. */
async function heroGeometry(equity: import("@playwright/test").Locator) {
	return equity.evaluate((node) => {
		const style = getComputedStyle(node);
		const range = document.createRange();
		range.selectNodeContents(node);
		const text = range.getBoundingClientRect();
		const tile = (node.parentElement as HTMLElement).getBoundingClientRect();
		const band = (node.closest(".summary") ?? node.closest(".kpi-band") ?? node.parentElement) as HTMLElement;
		const bandRect = band.getBoundingClientRect();
		const rect = node.getBoundingClientRect();
		return {
			lineHeight: Number.parseFloat(style.lineHeight),
			height: rect.height,
			label: node.textContent ?? "",
			text: { left: text.left, right: text.right, width: text.width },
			tile: { left: tile.left, right: tile.right, width: tile.width },
			band: { left: bandRect.left, right: bandRect.right },
			overflow:
				document.documentElement.scrollWidth - document.documentElement.clientWidth,
		};
	});
}

// the equity number is the hero of the KPI band, so it must stay on one line at
// the desktop gate widths. A wrapped currency string reads as two numbers. Containment is
// measured on rects: on a nowrap node scrollWidth always equals clientWidth, so the old
// "not clipped" check could never fail.
test("the equity value stays on one line inside its tile at the desktop widths", async ({
	page,
}) => {
	for (const width of [1440, 1200]) {
		await page.setViewportSize({ width, height: 900 });

		for (const state of ["many", "complete", "flat"]) {
			await page.goto(`/?state=${state}`);

			const equity = page.locator(".summary .v.xl").first();
			await expect(equity).toBeVisible();

			const metrics = await heroGeometry(equity);

			const lines = Math.round(metrics.height / metrics.lineHeight);
			expect(lines, `equity wraps: ${metrics.label} at ${width}/state=${state}`).toBe(1);
			expect(metrics.height, "the value stayed on one line").toBeLessThan(
				metrics.lineHeight * 1.5,
			);
			expect(
				metrics.text.left,
				`the value starts inside its tile at ${width}`,
			).toBeGreaterThanOrEqual(metrics.tile.left - 1);
			expect(
				metrics.text.right,
				`the value ends inside its tile at ${width}`,
			).toBeLessThanOrEqual(metrics.tile.right + 1);
			expect(
				metrics.tile.right,
				`the tile stays inside the band at ${width}`,
			).toBeLessThanOrEqual(metrics.band.right + 1);
			expect(metrics.overflow, `no document overflow at ${width}`).toBeLessThanOrEqual(1);
		}
	}
});

// at phone widths the band's overflow:hidden clipped any value wider than the
// band, and the hero's min-width:max-content pushed its tile past the band first. The
// largest fixture value must sit inside the tile, and a deliberately wide value must stay
// inside the band (growing the tile to the band, or wrapping inside it) without making
// the document scroll.
test("the equity value is contained by its tile at 360 and 390", async ({ page }) => {
	for (const width of [360, 390]) {
		await page.setViewportSize({ width, height: 844 });
		await page.goto("/?state=many");

		const equity = page.locator(".summary .v.xl").first();
		await expect(equity).toHaveText(WIDEST_FIXTURE_EQUITY);

		const metrics = await heroGeometry(equity);
		expect(
			metrics.text.left,
			`the value starts inside its tile at ${width}`,
		).toBeGreaterThanOrEqual(metrics.tile.left - 1);
		expect(
			metrics.text.right,
			`the value ends inside its tile at ${width}`,
		).toBeLessThanOrEqual(metrics.tile.right + 1);
		expect(
			metrics.tile.right,
			`the tile stays inside the band at ${width}`,
		).toBeLessThanOrEqual(metrics.band.right + 1);
		expect(metrics.overflow, `no document overflow at ${width}`).toBeLessThanOrEqual(1);

		const probe = await equity.evaluate((node) => {
			node.textContent = "$12,345,678,901,234.56";
			const range = document.createRange();
			range.selectNodeContents(node);
			const text = range.getBoundingClientRect();
			const tile = (node.parentElement as HTMLElement).getBoundingClientRect();
			const band = (node.closest(".summary") ?? node.parentElement) as HTMLElement;
			const bandRect = band.getBoundingClientRect();
			return {
				text: { left: text.left, right: text.right },
				tile: { left: tile.left, right: tile.right },
				band: { left: bandRect.left, right: bandRect.right },
				overflow:
					document.documentElement.scrollWidth - document.documentElement.clientWidth,
			};
		});

		expect(
			probe.text.right,
			`a wide value is clipped by the band at ${width}`,
		).toBeLessThanOrEqual(probe.band.right + 1);
		expect(
			probe.text.right,
			`a wide value leaves its tile at ${width}`,
		).toBeLessThanOrEqual(probe.tile.right + 1);
		expect(
			probe.text.left,
			`a wide value starts inside the band at ${width}`,
		).toBeGreaterThanOrEqual(probe.band.left - 1);
		expect(probe.overflow, `a wide value scrolls the document at ${width}`).toBeLessThanOrEqual(
			1,
		);
	}
});

// The board's Home ends with Movers · 24h and Watchlist. The older dashboard's market-first
// strip above equity is not on that board, so it must be gone, and the two sections must
// carry the board's rows and columns.
test("the home ends with the board's movers and watchlist sections", async ({ page }) => {
	await page.goto("/");

	await expect(page.getByTestId("market-strip")).toHaveCount(0);

	const moversHeading = page.getByRole("heading", { name: "Movers · 24h", level: 3 });
	const watchHeading = page.getByRole("heading", { name: "Watchlist", level: 3 });
	await expect(moversHeading).toBeVisible();
	await expect(watchHeading).toBeVisible();

	const movers = page.locator(".grid4 .mv");
	await expect(movers).toHaveCount(4);
	// The board's tiles carry a sparkline drawn from the pair's own candles. SCAM is the
	// fixture pair with no pool, so it has no candle history and gets no made-up line.
	// Each tile reads its candles once it is on screen, so bring the row there first.
	await movers.last().scrollIntoViewIfNeeded();
	await expect(movers.locator("svg.spark")).toHaveCount(3);
	await expect(movers.filter({ hasText: "SCAM" }).locator("svg.spark")).toHaveCount(0);
	for (const tile of await movers.all()) {
		await expect(tile.locator(".px")).toHaveText(/\$|—/);
		await expect(tile.locator(".mm .mcell")).toHaveCount(3);
		// The board's compact rule, not a full currency string that overprints the next cell.
		for (const cell of await tile.locator(".mm .mcell b").all()) {
			await expect(cell).toHaveText(/^(\$[\d.]+[KMBT]?|[\d.]+|—)$/);
		}
		// The board's stat grid sizes each cell to its value, so a value never spills into
		// the next cell (the old minmax(0,1fr) squeezed "$188.40M" under the BSR dash).
		for (const cell of await tile.locator(".mm .mcell").all()) {
			const box = await cell.boundingBox();
			const value = await cell.locator("b").first().boundingBox();
			if (box && value) expect(value.width).toBeLessThanOrEqual(box.width + 0.5);
		}
		// The board keeps SYM · [chain mark] Chain on one line under the name.
		const where = tile.locator(".hd .where");
		await expect(where).toHaveCount(1);
		await expect(where.locator(".chain .sq")).toHaveCount(1);
		expect((await where.boundingBox())?.height ?? 0).toBeLessThan(20);
	}

	const watch = page.getByRole("table", { name: "Watchlist" });
	expect(await watch.locator("thead th").allTextContents()).toEqual([
		"Asset",
		"Price",
		"1h",
		"24h",
		"Liquidity",
		"BSR",
	]);
	await expect(watch.locator("tbody tr")).toHaveCount(5);
	// A change cell is coloured when it has a value and an em dash with its reason when not.
	for (const cell of await watch.locator("tbody tr td:nth-child(3), tbody tr td:nth-child(4)").all()) {
		const text = (await cell.textContent())?.trim() ?? "";
		if (text === "—") {
			await expect(cell.locator(".unk")).toHaveCount(1);
		} else {
			await expect(cell.locator(".up, .down")).toHaveCount(1);
		}
	}
	// Liquidity uses the board's compact format too.
	for (const cell of await watch.locator("tbody tr td:nth-child(5)").all()) {
		await expect(cell).toHaveText(/^(\$[\d.]+[KMBT]?|—)$/);
	}

	// Movers precede Watchlist in the document, as on the board.
	const order = await page.evaluate(() => {
		const moversEl = [...document.querySelectorAll("section")].find((section) =>
			section.textContent?.includes("Movers · 24h"),
		);
		const watchEl = [...document.querySelectorAll("section")].find((section) =>
			section.textContent?.includes("Watchlist"),
		);
		if (!moversEl || !watchEl) return -1;
		return moversEl.compareDocumentPosition(watchEl) & Node.DOCUMENT_POSITION_FOLLOWING
			? 1
			: -1;
	});
	expect(order).toBe(1);
});

// Board Home (design/brand/app.html) has no Equity composition panel; Holdings is the
// board's section. The page must not invent a mode badge there or claim PAPER/FIXTURE.
test("the holdings section shows no invented mode badge", async ({ page }) => {
	test.skip(live, fixtureOnly);
	await page.goto("/");

	await expect(page.getByRole("heading", { name: "Holdings", level: 3 })).toBeVisible();
	const holdings = page.locator(".card").filter({ has: page.getByRole("heading", { name: "Holdings", level: 3 }) });
	// Board version: no mode badge is rendered on the Holdings card.
	await expect(holdings.getByText("PAPER", { exact: true })).toHaveCount(0);
	await expect(holdings.getByText("FIXTURE", { exact: true })).toHaveCount(0);
	await expect(holdings.getByText("UNKNOWN", { exact: true })).toHaveCount(0);
});

// the page derived PAPER from the data mode, which is not the execution mode, so
// its badges could contradict the chip. No hardcoded mode display string may remain on
// the page: every mode claim comes from the server read the chip uses.
test("the dashboard asserts no execution mode of its own", async ({ page }) => {
	test.skip(live, fixtureOnly);
	await page.goto("/");

	// The fixture gate never reaches the API, so a mode claim of any kind would be a guess.
	// Scoped to the page: the shell chrome keeps its own labels, which this task did not
	// touch.
	const main = page.locator("main#main");
	await expect(main.getByText("PAPER", { exact: true })).toHaveCount(0);
	await expect(main.getByText(/LIVE PAPER API/i)).toHaveCount(0);
	await expect(main.getByText(/paper mode only/i)).toHaveCount(0);
	await expect(main.getByText(/run in paper/i)).toHaveCount(0);
	await expect(main.getByText(/· paper$/)).toHaveCount(0);

	// The board's summary strip names the account mode once, and it can only come from the
	// API's execution-mode read. Fixture mode never performs that read, so the page must not
	// claim Paper there; it says the mode is unknown. No other surface invents a badge.
	const strip = page.locator(".summary small").first();
	await expect(strip).toContainText(/^Mode unknown · cash/);
	await expect(strip).not.toContainText(/PAPER|FIXTURE|LIVE/);
	const holdings = page
		.locator(".card")
		.filter({ has: page.getByRole("heading", { name: "Holdings", level: 3 }) });
	await expect(holdings.getByText("PAPER", { exact: true })).toHaveCount(0);
	await expect(holdings.getByText("UNKNOWN", { exact: true })).toHaveCount(0);
	await expect(page.getByTestId("market-strip")).toHaveCount(0);
});

// the mode chip was literal text. It must name the mode the API derives, and a
// read that fails must say unknown instead of falling back to a guess. Fixture mode never
// performs the read, so this case only runs where the shell actually calls the API.
test("the topbar mode chip reads the execution mode from the API", { tag: "@live" }, async ({ page }) => {
	test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the shell performs the GET");
	await page.goto("/");
	const chip = page.locator("header.topbar .mode");
	await expect(chip).toHaveCount(1);
	// The suite's stand-in API does not answer /healthz, so the chip must not claim a mode.
	await expect(chip).toHaveText(/UNKNOWN/);
	await expect(chip).not.toHaveText(/PAPER|LIVE/);
	await expect(chip).toHaveAttribute("title", /unavailable/i);
});

// The chip is rendered from a server read, so this case needs the web server itself to
// call an API. It runs under EZCHAIN_WEB_MODE=live like the topbar kill-switch cases.
test.describe("the mode chip under a live server read", () => {
	test.describe.configure({ mode: "serial" });

	let api: Server | null = null;
	let reply: "paper" | "down" = "paper";

	test.beforeAll(async () => {
		if (!live) return;
		api = createServer((request, response) => {
			const url = new URL(request.url ?? "/", "http://127.0.0.1");
			response.setHeader("content-type", "application/json");
			if (url.pathname === "/healthz") {
				if (reply === "down") {
					response.statusCode = 503;
					response.end(
						JSON.stringify({ detail: { code: "DB_DOWN", message: "health is down" } }),
					);
					return;
				}
				response.end(
					JSON.stringify({
						status: "ok",
						mode: {
							execution: "paper",
							live_available: false,
							live_blocked_reason: "EZCHAIN_EXECUTION_MODE is paper",
						},
					}),
				);
				return;
			}
			if (url.pathname === "/api/v1/paper/performance") {
				// The tile must read the 30-day stats, never the all-time top-level rate.
				const window = url.searchParams.get("window");
				response.end(
					JSON.stringify({
						mode: "paper",
						as_of: "2026-12-07T02:35:40+00:00",
						cash_usd: "1000",
						equity_usd: "1000",
						realized_usd: "10",
						unrealized_usd: "0",
						fees_usd: "0",
						trades: 2,
						wins: 1,
						losses: 1,
						win_rate_pct: "50",
						open_positions: 0,
						by_token: [],
						daily_realized: [],
						change_24h_usd: "318.24",
						change_24h_pct: "1.30",
						change_7d_usd: "451.00",
						change_7d_pct: "4.51",
						window: window ?? "all",
						source: "ledger",
						stats: { win_rate_pct: window === "30d" ? "62.5" : null },
					}),
				);
				return;
			}
			if (url.pathname === "/api/v1/paper/orders") {
				response.end(
					JSON.stringify([
						{
							id: "order-1",
							chain: "base",
							token_address: "0x4200000000000000000000000000000000000006",
							side: "buy",
							amount_usd: "400",
							status: "filled",
							reason: null,
							quote_kind: "paper_mark",
							created_at: "2026-12-07T02:35:40+00:00",
							filled_at: "2026-12-07T02:35:41+00:00",
						},
					]),
				);
				return;
			}
			response.statusCode = 404;
			response.end(JSON.stringify({ detail: { code: "NOT_FOUND", message: "no mock route" } }));
		});
		await new Promise<void>((resolve, reject) => {
			api?.once("error", reject);
			api?.listen(apiPort, "127.0.0.1", resolve);
		});
	});

	test.afterAll(async () => {
		if (!api) return;
		await new Promise<void>((resolve) => api?.close(() => resolve()));
	});

	test("the portfolio header dates its numbers and an order names its token", { tag: "@live" }, async ({ page }) => {
		test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the page performs the reads");
		reply = "paper";
		await page.goto("/portfolio?tab=orders");
		const cell = (label: string) =>
			page.getByTestId("valued-cell").filter({ has: page.getByText(label, { exact: true }) });
		for (const label of ["Portfolio value", "Unrealized", "Cash", "Realized", "Win rate"]) {
			await expect(cell(label)).toContainText("PAPER · ledger");
			await expect(cell(label)).not.toContainText("unknown");
		}
		// The rate is the all-time one, so its label promises no window.
		await expect(cell("Win rate").locator(".v")).toHaveText("50%");
		await expect(page.locator("table.table tbody td").first()).toContainText("0x4200…0006");
	});

	test("an unread account is never shown as flat or covered", { tag: "@live" }, async ({ page }) => {
		test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the pages perform the reads");
		// The stand-in API answers 404 for the account, positions and exits.
		reply = "paper";
		await page.goto("/");
		const risk = page.locator(".riskc");
		await expect(risk).toContainText("Stops unknown");
		await expect(risk).toContainText("Largest position: unknown");
		await expect(risk).not.toContainText(/every position|positions have a stop/i);
		await page.goto("/portfolio");
		await expect(page.locator("#main")).toContainText("Your positions could not be read");
		await expect(page.locator("#main")).not.toContainText("No open positions");
	});

	test("the chip names the derived execution mode", { tag: "@live" }, async ({ page }) => {
		test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the shell performs the GET");
		reply = "paper";
		await page.goto("/");
		const chip = page.locator("header.topbar .mode");
		await expect(chip).toHaveText(/PAPER/);
		await expect(chip).toHaveAttribute("title", /derived by the API/i);
	});

	test("a failed read renders unknown, not a guessed mode", { tag: "@live" }, async ({ page }) => {
		test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the shell performs the GET");
		reply = "down";
		await page.goto("/");
		const chip = page.locator("header.topbar .mode");
		await expect(chip).toHaveText(/UNKNOWN/);
		await expect(chip).not.toHaveText(/PAPER|LIVE/);
		await expect(chip).toHaveAttribute("title", /unavailable/i);
	});

	test("the win rate tile shows the 30d server value with its unit", { tag: "@live" }, async ({ page }) => {
		test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the Home page performs the read");
		reply = "paper";
		await page.goto("/");
		const tile = page
			.locator(".summary .label", { hasText: "Win rate · 30d" })
			.locator("..");
		await expect(tile.locator(".v")).toHaveText("62.5%");
		await expect(tile.locator(".v")).not.toHaveText("50%");
	});

	test("the 24h change tile shows the API's figure, not a browser subtraction", { tag: "@live" }, async ({
		page,
	}) => {
		test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the Home page performs the read");
		reply = "paper";
		await page.goto("/");
		const tile = page.locator(".summary .label", { hasText: "24h change" }).locator("..");
		await expect(tile.locator(".v")).toHaveText("+$318.24");
		await expect(tile.locator("small")).toHaveText("+1.30% of the book");
	});

	test("the summary badge shows the API's seven-day percent, not a dollar range delta", { tag: "@live" }, async ({
		page,
	}) => {
		test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the Home page performs the read");
		reply = "paper";
		await page.goto("/");
		await expect(page.locator(".summary .delta.pill")).toHaveText("+4.51% · 7d");
	});
});

test("dashboard screenshot at desktop and mobile widths", async ({ page }) => {
	await page.goto("/");
	await page.screenshot({ path: ".shots/dashboard-1440.png", fullPage: true });

	await page.setViewportSize({ width: 390, height: 844 });
	await page.goto("/");
	await expect(page.getByRole("navigation", { name: "Primary mobile navigation" })).toBeVisible();
	await page.screenshot({ path: ".shots/dashboard-390.png", fullPage: true });
});
