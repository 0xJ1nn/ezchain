// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test, type Page } from "./test";

// Every route the sidebar and the mobile "More" page link to. The list is explicit so a
// removed page fails here even if the sidebar is changed at the same time.
const ROUTES = [
	"/",
	"/positions",
	"/launches",
	"/markets",
	"/watchlist",
	"/performance",
	"/wallets",
	"/ledger",
	"/reports",
	"/automations",
	"/strategies",
	"/signals",
	"/backtests",
	"/risk",
	"/alerts",
	"/chains",
	"/integrations",
	"/settings",
	"/security",
	"/developer",
	"/operations",
	"/workspace",
	"/states",
	"/mobile",
	"/m",
	"/components",
	"/more",
];

const badge = '[data-testid="value-provenance"]';

async function assertWellFormed(page: Page, route: string) {
	const pageMode = await page.locator("html").getAttribute("data-mode");
	const badges = page.locator(badge);
	const count = await badges.count();
	for (let index = 0; index < count; index++) {
		const node = badges.nth(index);
		await expect(node, `${route} provenance ${index} has no mode`).toHaveAttribute(
			"data-mode",
			/^(paper|live|fixture)$/,
		);
		await expect(node, `${route} provenance ${index} has no status`).toHaveAttribute(
			"data-status",
			/^(fresh|stale|unknown|future)$/,
		);
		// The page declares the mode it serves. A fixture page may not call its numbers
		// live, and a badge may not disagree with the page it is printed on.
		if (pageMode === "fixture") {
			await expect(node, `${route} provenance ${index} claims live on a fixture page`).not.toHaveAttribute(
				"data-mode",
				"live",
			);
		}
		const age = await node.getAttribute("data-age");
		expect(age, `${route} provenance ${index} has no age`).toBeTruthy();
		const source = await node.getAttribute("data-source");
		// An unknown age is allowed only when nothing was observed: a known source may
		// never print a value without its observation age.
		if (age === "unknown") {
			expect(source, `${route} names a source but no age`).toBe("unknown");
		}
	}
}

test("every route keeps mode and observation age on its provenance labels", async ({ page }) => {
	// One sweep over every route the menus link to (27 here): alone it takes 9 s, beside
	// the gate's other worker it took 4.7 min, because each navigation waits for
	// hydration and all of them share one server. The checks below are unchanged; the
	// budget is the one thing that did not fit the queue.
	test.slow();
	for (const route of ROUTES) {
		await page.goto(route);
		await assertWellFormed(page, route);
	}
});

for (const [route, selector] of [
	["/positions", "table[data-view='list'] tbody tr"],
	["/markets", "table tbody tr"],
	["/signals", "table tbody tr"],
] as const) {
	test(`${route} puts the one shared label on every server row`, async ({ page }) => {
		await page.goto(route);
		const rows = page.locator(selector);
		const count = await rows.count();
		expect(count, `${route} rendered no rows to check`).toBeGreaterThan(0);
		for (let index = 0; index < count; index++) {
			const node = rows.nth(index).locator(badge);
			await expect(node, `${route} row ${index} has no shared provenance label`).toHaveCount(1);
			// The board separates the unit from the number: "DexScreener · 4 s ago". A pair
			// age is the unspaced listing age and never appears in this label; a position
			// row with no mark has no age at all, so markets rows carry the check.
			if (route !== "/markets") continue;
			await expect(
				node,
				`${route} row ${index} does not print the board's spaced observation age`,
			).toContainText(/· \d+ [smhdy] ago/);
		}
	});
}

// The board's launches table has no source column, and every row comes from one list
// read, so the list carries the one label in its header line instead of each row.
test("/launches labels its list read with the one shared label", async ({ page }) => {
	await page.goto("/launches");
	await expect(page.locator("table tbody tr").first()).toBeVisible();
	expect(await page.locator(`main ${badge}`).count()).toBeGreaterThan(0);
	await expect(page.locator(`table tbody ${badge}`)).toHaveCount(0);
});

test("an unknown mark renders as unknown, never as zero", async ({ page }) => {
	await page.goto("/positions");
	const row = page.locator("tr[data-position]").filter({ hasText: "unknown" }).first();
	await expect(row).toBeVisible();
	await expect(row).toContainText("unknown");
	await expect(row).toContainText("POSITION_MARK_UNKNOWN");
	// The mark cell is an em dash; a withheld mark must never be formatted as $0.00.
	const mark = row.locator("td").nth(4);
	await expect(mark).toContainText("—");
	await expect(mark).not.toContainText("$0.00");
});
