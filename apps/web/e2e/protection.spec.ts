// SPDX-License-Identifier: AGPL-3.0-or-later
import { formatPriceSignificant } from "../lib/live-format";
import { expect, test } from "./test";

const BONK_MINT = "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";
const TRADE_URL = `/trade?chain=solana&token=${BONK_MINT}`;
const ARMS_KEY = "ezchain-fixture-protection-arms";

// The board's hold key: it confirms only after the whole hold, never on a tap.
async function hold(page: import("@playwright/test").Page, testId: string) {
	const key = page.getByTestId(testId);
	await key.focus();
	await page.keyboard.down("Enter");
	await page.waitForTimeout(900);
	await page.keyboard.up("Enter");
}

// Position protection: arm a stop from the positions page, edit it, and see
// the armed arm reflected on the strategy surface's automations view. Fixture
// mode only; the fixture never pretends to write to the API.

test("arm a stop-loss from the positions page, edit it, and list it in automations", async ({
	page,
}) => {
	await page.goto("/positions");
	await expect(page.getByRole("heading", { name: "Positions", level: 1 })).toBeVisible();
	await expect(page.locator(".page-actions .badge", { hasText: "FIXTURE" })).toBeVisible();

	const form = page
		.locator("section.panel")
		.filter({ has: page.getByRole("heading", { name: "Position protection" }) });
	await expect(form).toBeVisible();

	await form.getByLabel("Position").selectOption({ index: 0 });
	await form.getByLabel("Kind").selectOption("stop_loss");
	await form.getByLabel("Trigger price (USD)").fill("0.00002");
	await form.getByRole("button", { name: "Arm protection" }).click();

	await expect(form.getByRole("status")).toContainText("Armed stop-loss");
	const armed = form.locator("tbody tr").filter({ hasText: "stop-loss" }).first();
	await expect(armed).toContainText("armed");
	await expect(armed).toContainText("0.00002");

	// Immediate edit: the same row updates without a reload.
	await armed.getByRole("button", { name: "Edit" }).click();
	await armed.getByLabel("Trigger price (USD)").fill("0.000018");
	await armed.getByRole("button", { name: "Save" }).click();
	await expect(armed).toContainText("0.000018");

	await page.goto("/strategies?view=automations");
	await expect(page.getByRole("heading", { name: "Automations", level: 1 })).toBeVisible();
	const arms = page
		.locator("section.panel")
		.filter({ has: page.getByRole("heading", { name: "Armed protection" }) });
	await expect(arms).toContainText("stop-loss");
	await expect(arms).toContainText("armed");
	await expect(arms).toContainText("BONK");
	// Every exit names its account, so a paper stop never reads as a real one.
	await expect(arms.locator("tbody tr").first()).toContainText("PAPER");
});

test("trade exits panel is linked both ways to the chart and saves through the protection client", async ({
	page,
}) => {
	await page.goto(TRADE_URL);

	const panel = page.getByTestId("exits-panel");
	await expect(panel).toBeVisible();

	// Three targets, each with its own partial size, and a live reward-to-risk.
	for (const index of [0, 1, 2]) {
		await expect(page.getByTestId(`exit-target-row-${index}`)).toBeVisible();
		await expect(page.getByTestId(`exit-tp-${index}-size`)).toHaveValue(
			["40", "35", "25"][index]!,
		);
	}
	await expect(page.getByTestId("reward-risk")).toContainText("1 :");

	// The Exits header carries the board's position line: mono, muted and
	// pushed to the right edge, with a compact size and a price that has no
	// currency sign. The raw decimal lives in data-value.
	const posLine = page.locator(".exits-panel .panel-head .sub");
	await expect(posLine).toContainText("Long");
	await expect(posLine).toContainText(/\d+(\.\d)?[KMBT] BONK @ /);
	await expect(posLine).toHaveCSS("font-family", /mono/i);
	const headBox = (await page.locator(".exits-panel .panel-head").boundingBox())!;
	const lineBox = (await posLine.boundingBox())!;
	expect(Math.round(lineBox.x + lineBox.width)).toBe(
		Math.round(headBox.x + headBox.width - 16),
	);
	const lineColor = await posLine.evaluate((el) => getComputedStyle(el).color);
	const footColor = await page
		.locator(".exits-panel .panel-foot")
		.evaluate((el) => getComputedStyle(el).color);
	expect(lineColor).toBe(footColor);

	// Move to breakeven writes the entry into the stop field.
	const entryValue = page.getByTestId("trade-entry");
	const rawEntry = await entryValue.getAttribute("data-value");
	await expect(entryValue).toHaveText(formatPriceSignificant(rawEntry));
	await page.getByTestId("exit-breakeven").click();
	await expect(page.getByTestId("exit-stop-input")).toHaveValue(rawEntry?.trim() ?? "");

	// Panel -> chart: typing a target price moves its line.
	await page.getByTestId("exit-tp-0-input").fill("0.00004200");
	const line = page.getByTestId("exit-line-tp-0");
	await expect.poll(async () => Number(await line.getAttribute("aria-valuenow"))).toBeCloseTo(
		0.000042,
		10,
	);

	await hold(page, "save-exits");
	await expect(page.getByTestId("exits-status")).toContainText("Exits armed");

	const readArms = async () =>
		JSON.parse(
			(await page.evaluate((key) => sessionStorage.getItem(key), ARMS_KEY)) ?? "[]",
		) as {
			kind: string;
			status: string;
			origin?: string | null;
			params: Record<string, unknown>;
		}[];
	const stored = await readArms();
	const kinds = stored.map((arm) => arm.kind);
	expect(kinds).toEqual(expect.arrayContaining(["stop_loss", "take_profit", "trailing_stop"]));

	// The page sends one laddered take-profit with exact fractions and a
	// trailing stop the server accepts — never the old size_pct/distance_pct.
	const takeProfit = stored.find((arm) => arm.kind === "take_profit");
	expect(takeProfit?.params).toEqual({
		levels: [
			{ price_usd: expect.any(String), fraction: "0.4" },
			{ price_usd: expect.any(String), fraction: "0.35" },
			{ price_usd: expect.any(String), fraction: "0.25" },
		],
	});
	const trailing = stored.find((arm) => arm.kind === "trailing_stop");
	expect(trailing?.params).toMatchObject({
		trailing_pct: expect.any(String),
		activation_price_usd: expect.any(String),
	});
	expect(trailing?.params).not.toHaveProperty("distance_pct");

	// Saving again replaces this screen's set instead of doubling it.
	// The save is a hold, like the first one: a click does not confirm it.
	await hold(page, "save-exits");
	await expect.poll(async () => (await readArms()).filter((arm) => arm.origin === "trade_screen").length).toBe(6);
	const second = await readArms();
	expect(second.filter((arm) => arm.status === "armed")).toHaveLength(3);
	expect(second.filter((arm) => arm.status === "cancelled")).toHaveLength(3);
});

test("trade exits fail closed on an invalid stop without storing an arm", async ({ page }) => {
	await page.goto(TRADE_URL);

	await page.getByTestId("exit-stop-input").fill("0");
	await hold(page, "save-exits");

	await expect(page.getByTestId("exits-status")).toContainText("positive stop price");
	const stored = await page.evaluate((key) => sessionStorage.getItem(key), ARMS_KEY);
	expect(stored).toBeNull();
});

test("the exits panel starts with the profile picker and a picked profile fills the ladder", async ({
	page,
}) => {
	await page.goto(TRADE_URL);

	const picker = page.getByTestId("exit-profile-picker");
	await expect(picker).toBeVisible();
	// The Solana chain profile is the person's saved choice, so it is what applies;
	// the built-in fallback is still the pick the Smart badge marks.
	await expect(page.getByTestId("exit-profile-builtin-standard")).toContainText("Smart");
	await expect(page.getByTestId("exit-profile-summary")).toContainText("Tight");

	await page.getByTestId("exit-profile-builtin-fast-meme").click();
	await expect(page.getByTestId("exit-profile-summary")).toContainText("Fast meme");
	// The picker fills the whole panel from the profile, not just its name.
	await expect(page.getByTestId("exit-trail-distance")).toHaveValue("15");

	// A hand edit is a custom profile, not the picked one wearing its name.
	await page.getByTestId("exit-tp-0-size").fill("50");
	await expect(page.getByTestId("exit-profile-summary")).toContainText("Custom values");
	await expect(page.getByTestId("exit-profile-custom")).toHaveAttribute("aria-pressed", "true");
});
