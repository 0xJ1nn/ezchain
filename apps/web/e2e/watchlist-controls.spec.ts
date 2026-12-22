// SPDX-License-Identifier: AGPL-3.0-or-later
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
	ALERT_COLUMN_KEYS,
	ALERT_FIELD_BY_COLUMN,
	alertColumnForField,
	alertFieldName,
} from "../lib/alert-fields";
import { expect, test } from "./test";

// The Watchlist field controls, sort, filter chips and per-row actions (issues #361 and
// #511). One star entry is seeded in localStorage exactly as a star on a token page
// would leave it; the market row and its metadata come from the fixture boundary.

const BONK = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const WIF = "EKpQGSJtjMFqKZ9KQanSqYXRcF8fBopzLHYxdM65zcjm";

async function seed(page: import("@playwright/test").Page) {
	await page.goto("/markets");
	await page.evaluate(
		([bonk, wif]) =>
			localStorage.setItem(
				"ezchain.watchlist.v1",
				JSON.stringify([
					{
						chain: "solana",
						base_token: bonk,
						symbol: "BONK",
						name: "Bonk",
						added_at: "2026-01-01T00:00:00.000Z",
					},
					{
						chain: "solana",
						base_token: wif,
						symbol: "WIF",
						name: "dogwifhat",
						added_at: "2026-01-01T00:00:00.000Z",
					},
				]),
			),
		[BONK, WIF],
	);
}

test("field choices persist per section and reset from Customize", async ({ page }) => {
	await seed(page);
	await page.goto("/watchlist");
	const table = page.locator("table").first();
	// The board's watchlist table opens with Asset, and has no title bar above it.
	await expect(table.locator("thead th").first()).toHaveText("Asset");
	await expect(page.getByText("Starred markets")).toHaveCount(0);
	await expect(table.locator("thead th", { hasText: "Price" })).toBeVisible();
	await expect(table.locator("thead th", { hasText: "Market cap" })).toHaveCount(0);

	await page.getByRole("button", { name: /Customize/ }).click();
	const marketCap = page.getByRole("checkbox", { name: "Market cap" });
	await marketCap.check();
	await expect(table.locator("thead th", { hasText: "Market cap" })).toBeVisible();

	// Stored under the section's own key, so a reload and the Display pane read it back.
	expect(
		JSON.parse(
			(await page.evaluate(() => localStorage.getItem("ez-fields:watchlist"))) ?? "[]",
		),
	).toContain("mc");
	await page.reload();
	await expect(page.locator("table").first().locator("thead th", { hasText: "Market cap" })).toBeVisible();

	await page.getByRole("button", { name: /Customize/ }).click();
	await page.getByRole("button", { name: "Reset" }).click();
	await expect(page.locator("table").first().locator("thead th", { hasText: "Market cap" })).toHaveCount(0);
});

test("any column sorts, and the sort survives a reload", async ({ page }) => {
	await seed(page);
	await page.goto("/watchlist");
	const table = page.locator("table").first();
	const price = table.getByRole("button", { name: "Sort by Price" });
	await price.click();
	await expect(price).toHaveAttribute("aria-pressed", "true");
	const first = await table.locator("tbody tr").first().innerText();

	await page.reload();
	await expect(page.locator("table").first().getByRole("button", { name: "Sort by Price" })).toHaveAttribute(
		"aria-pressed",
		"true",
	);
	// A second click on the same column flips the direction.
	await page.locator("table").first().getByRole("button", { name: "Sort by Price" }).click();
	await expect(page.locator("table").first().locator("tbody tr").first()).not.toHaveText(first);
});

test("filter chips are enforced and removable", async ({ page }) => {
	await seed(page);
	await page.goto("/watchlist");
	const table = page.locator("table").first();
	await expect(table.locator("tbody tr")).toHaveCount(2);
	// The Liquidity cell carries its change with the arrow ("▲ 4.2%"), from
	// market.liquidity_change_pct, not an arrow alone.
	await expect(
		table
			.locator("tbody tr")
			.filter({ hasText: "BONK" })
			.getByText(/[▲▼] \d+\.\d%/),
	).toBeVisible();

	await page.getByRole("button", { name: /Add filter/ }).click();
	await page.getByLabel("Filter field").selectOption("liq");
	await page.getByLabel("Filter value").fill("999999999");
	await page.getByRole("button", { name: "Add", exact: true }).click();

	await expect(page.getByText(/Every starred row is hidden by the filters/)).toBeVisible();
	// The chip prints the bound the way the Liquidity column does: compact dollars.
	await expect(page.getByText("Liquidity ≥ $1000.00M")).toBeVisible();

	await page.getByRole("button", { name: "Remove Liquidity filter" }).click();
	await expect(table.locator("tbody tr")).toHaveCount(2);

	// Checks prints as the board writes it: the bound of seven, in bold.
	await page.getByRole("button", { name: /Add filter/ }).click();
	await page.getByLabel("Filter field").selectOption("checks");
	await page.getByLabel("Filter value").fill("5");
	await page.getByRole("button", { name: "Add", exact: true }).click();
	await expect(page.getByText("Checks ≥ 5 of 7")).toBeVisible();
	await page.getByRole("button", { name: "Remove Checks filter" }).click();
	await expect(table.locator("tbody tr")).toHaveCount(2);

	// The board's Liquidity chip drops the trailing ".0" the column keeps ("$25K").
	await page.getByRole("button", { name: /Add filter/ }).click();
	await page.getByLabel("Filter field").selectOption("liq");
	await page.getByLabel("Filter value").fill("25000");
	await page.getByRole("button", { name: "Add", exact: true }).click();
	await expect(page.getByText("Liquidity ≥ $25K")).toBeVisible();
	await page.getByRole("button", { name: "Remove Liquidity filter" }).click();
	await expect(table.locator("tbody tr")).toHaveCount(2);
});

test("a row opens Trade and creates an alert through the API", async ({ page }) => {
	const posted: unknown[] = [];
	await page.route("**/tokens/**/alerts", async (route) => {
		if (route.request().method() === "POST") {
			const body = route.request().postDataJSON() as {
				field: string;
				direction: string;
				threshold_pct: string;
				window: string;
				action: string;
			};
			posted.push(body);
			await route.fulfill({
				status: 200,
				contentType: "application/json",
				body: JSON.stringify({
					id: "rule-1",
					chain: "solana",
					token_address: BONK,
					field: body.field,
					direction: body.direction,
					threshold_pct: body.threshold_pct,
					window: body.window,
					action: body.action,
					created_at: null,
					last_triggered_at: null,
				}),
			});
			return;
		}
		await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
	});

	await seed(page);
	await page.goto("/watchlist");
	const row = page.locator("table").first().locator("tbody tr").filter({ hasText: "BONK" });
	const trade = row.getByRole("link", { name: "Trade" });
	await expect(trade).toHaveAttribute("href", /\/trade\?chain=solana&token=/);

	await row.getByRole("button", { name: "Alert on BONK" }).click();
	const dialog = page.getByRole("dialog", { name: "Alerts for BONK" });
	await expect(dialog).toBeVisible();
	// A column always means one field: "5m" posts windows.5m.price_change_pct and
	// the rule's 24h window travels beside it, never inside the field name.
	await dialog.getByLabel("Alert field").selectOption("c5");
	await dialog.getByLabel("Alert window").selectOption("24h");
	await dialog.getByRole("button", { name: "Create alert" }).click();
	// The saved line names the column, not the served field name the API stored.
	await expect(dialog.getByText(/Alert saved: 5m down 20% over 24h/)).toBeVisible();
	expect(posted).toEqual([
		{
			field: "windows.5m.price_change_pct",
			direction: "down",
			threshold_pct: "20",
			window: "24h",
			action: "notify",
		},
	]);
	await dialog.getByRole("button", { name: "Close" }).click();
	await expect(dialog).toHaveCount(0);
});

test("an alert the API refuses shows its reason code", async ({ page }) => {
	await page.route("**/tokens/**/alerts", async (route) => {
		if (route.request().method() === "POST") {
			await route.fulfill({
				status: 422,
				contentType: "application/json",
				body: JSON.stringify({
					detail: {
						code: "METADATA_ALERT_INVALID_RULE",
						message: "no such field",
						retryable: false,
					},
				}),
			});
			return;
		}
		await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
	});
	await seed(page);
	await page.goto("/watchlist");
	const row = page.locator("table").first().locator("tbody tr").filter({ hasText: "BONK" });
	await row.getByRole("button", { name: "Alert on BONK" }).click();
	const dialog = page.getByRole("dialog", { name: "Alerts for BONK" });
	await dialog.getByRole("button", { name: "Create alert" }).click();
	await expect(dialog.getByText(/METADATA_ALERT_INVALID_RULE/)).toBeVisible();
});

test("the alert dialog traps Tab, closes on Escape and returns focus to the bell", async ({
	page,
}) => {
	await page.route("**/tokens/**/alerts", async (route) => {
		await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
	});
	await seed(page);
	await page.goto("/watchlist");
	const bell = page
		.locator("table")
		.first()
		.locator("tbody tr")
		.filter({ hasText: "BONK" })
		.getByRole("button", { name: "Alert on BONK" });
	await bell.click();
	const dialog = page.getByRole("dialog", { name: "Alerts for BONK" });
	await expect(dialog).toBeVisible();
	// Tab cycles inside the dialog instead of leaving it.
	for (let i = 0; i < 8; i += 1) await page.keyboard.press("Tab");
	const stayedInside = await page.evaluate(() =>
		document.querySelector('[role="dialog"]')?.contains(document.activeElement),
	);
	expect(stayedInside).toBe(true);
	await page.keyboard.press("Escape");
	await expect(dialog).toHaveCount(0);
	await expect(bell).toBeFocused();
});

// The dialog's column-to-field table must never offer a name the server refuses:
// every name it can produce has to be in the Python FIELDS set read from the two
// files that define it, and the map is one to one in both directions.
test("every alert field the dialog can send is a name the server serves", async () => {
	const root = join(__dirname, "..", "..", "..");
	const evaluate = readFileSync(
		join(root, "apps/api/src/ezchain_api/services/alerts/evaluate.py"),
		"utf8",
	);
	const fieldsBlock = evaluate.slice(
		evaluate.indexOf("FIELDS"),
		evaluate.indexOf("def valid_field"),
	);
	const served = new Set(
		[...fieldsBlock.matchAll(/"([a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+|pair_age_seconds)"/g)].map(
			(m) => m[1]!,
		),
	);
	const suffixBlock = /for name in \(([\s\S]*?)\)/.exec(fieldsBlock)?.[1] ?? "";
	const suffixes = [...suffixBlock.matchAll(/"([a-z_]+)"/g)].map((m) => m[1]!);
	const adapters = readFileSync(
		join(root, "packages/adapters/src/ezchain_adapters/metadata.py"),
		"utf8",
	);
	const windowsBlock = /WINDOWS: tuple\[str, \.\.\.\] = \(([^)]*)\)/.exec(adapters)?.[1] ?? "";
	const servedWindows = [...windowsBlock.matchAll(/"([^"]+)"/g)].map((m) => m[1]!);
	expect(suffixes.length).toBeGreaterThan(0);
	expect(servedWindows.length).toBeGreaterThan(0);
	for (const window of servedWindows) {
		for (const suffix of suffixes) served.add(`windows.${window}.${suffix}`);
	}

	// Each pair in both directions, pinned to the exact served name: a swapped
	// window (c5 -> windows.24h.*) is itself served, so membership alone cannot
	// catch it.
	const expected: Readonly<Record<string, string>> = {
		price: "market.price_usd",
		c5: "windows.5m.price_change_pct",
		c1: "windows.1h.price_change_pct",
		c24: "windows.24h.price_change_pct",
		liq: "market.liquidity_usd",
		mc: "market.market_cap_usd",
		fdv: "market.fdv_usd",
		hold: "holders.count",
		top10: "holders.top_10_pct",
		dev: "holders.dev_holdings_pct",
		bsr: "windows.24h.bsr",
		age: "pair_age_seconds",
	};
	expect({ ...ALERT_FIELD_BY_COLUMN }).toEqual({ ...expected });
	for (const [column, field] of Object.entries(expected)) {
		expect(alertFieldName(column), `${column} -> ${field}`).toBe(field);
		expect(alertColumnForField(field), `${field} -> ${column}`).toBe(column);
		expect(served.has(field), `${column} -> ${field}`).toBe(true);
	}
	expect(ALERT_COLUMN_KEYS).toEqual(Object.keys(expected));
	// Columns with no served name are not offered: checks counts passed checks, and
	// vol, txns and makers show buys and sells together, served only as halves.
	for (const column of ["checks", "vol", "txns", "makers"]) {
		expect(ALERT_COLUMN_KEYS, column).not.toContain(column);
		expect(alertFieldName(column), column).toBeUndefined();
	}
	expect(alertColumnForField("windows.24h.buys")).toBeNull();
	expect(alertColumnForField("windows.24h.buying_makers")).toBeNull();
});

test("the header search opens the Markets results for its text", async ({ page }) => {
	await seed(page);
	await page.goto("/watchlist");
	const header = page.locator(".ph .ctl");
	await expect(header.getByPlaceholder("Add any asset or address")).toBeVisible();
	await expect(header.getByRole("button", { name: /Customize/ })).toBeVisible();
	await header.getByPlaceholder("Add any asset or address").fill("BONK");
	await header.getByPlaceholder("Add any asset or address").press("Enter");
	await expect(page).toHaveURL(/\/markets\?q=BONK/);
	await expect(
		page.locator("table").first().locator("tbody tr").filter({ hasText: "BONK" }),
	).toBeVisible();
});
