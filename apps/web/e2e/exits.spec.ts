// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The Exits screen: the smart mapping and the profile table read the protection
// API, the editor writes behind a held save, and an agent draft is an approval
// card that only a person's decision turns into a profile. Fixture mode only.

const TRADE_URL =
	"/trade?chain=solana&token=DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";

async function hold(
	page: import("@playwright/test").Page,
	testId: string,
	container?: import("@playwright/test").Locator,
) {
	const key = (container ?? page).getByTestId(testId);
	await key.focus();
	await page.keyboard.down("Enter");
	await page.waitForTimeout(900);
	await page.keyboard.up("Enter");
}

test("the Exits screen shows the smart mapping and the profile table", async ({
	page,
}) => {
	await page.goto("/exits");
	await expect(page.getByRole("heading", { name: "Exits", level: 1 })).toBeVisible();

	const tabs = page.getByRole("tablist", { name: "Exits sections" });
	await expect(tabs.getByRole("tab", { name: /Profiles/ })).toHaveAttribute("aria-selected", "true");
	await expect(tabs.getByRole("tab", { name: "New profile" })).toHaveAttribute("aria-selected", "false");
	// The count carries the tab badge style (the board's count span), not plain text.
	await expect(tabs.locator(".count")).toHaveText("6");

	// Smart exits: the board's tag mapping rows only — no "Right now" row.
	const smart = page.getByRole("region", { name: "Smart exits" });
	await expect(smart).toContainText("Coins tagged");
	await expect(smart).toContainText("Fast meme");
	await expect(smart).toContainText("solana");
	await expect(smart).not.toContainText("Right now");

	// The table carries every profile field the issue names.
	const table = page.locator("table").first();
	for (const header of ["Profile", "Stop", "Targets · share sold", "Trailing", "Stop to entry", "Used on"]) {
		await expect(table.locator("thead")).toContainText(header);
	}
	const fast = table.locator("tbody tr").filter({ hasText: "Fast meme" }).first();
	await expect(fast).toContainText("Smart · built in");
	await expect(fast).toContainText("−25%");
	await expect(fast).toContainText("+50%");
	await expect(fast).toContainText("40%");
	await expect(fast).toContainText("15%");

	// The one switch behind Smart exits is a person's setting; the board's card
	// shows the switch alone, with no label beside it.
	const policy = page.getByRole("switch", { name: "Auto-save agent exit-profile drafts" });
	await expect(policy).toHaveAttribute("aria-checked", "false");
	await expect(smart).not.toContainText("Asks before saving");
	await policy.click();
	await expect(policy).toHaveAttribute("aria-checked", "true");
	await expect(smart).not.toContainText("Auto saves agent drafts");
});

test("the New profile tab saves only behind the held key", async ({ page }) => {
	await page.goto("/exits");
	await page.getByRole("tab", { name: "New profile" }).click();
	await expect(page).toHaveURL(/tab=new/);

	const form = page.getByTestId("profile-form");
	await expect(form).toBeVisible();
	const save = page.getByTestId("exits-save");
	await expect(save).toBeDisabled();

	await form.getByLabel("Profile name").fill("Young Solana coins");
	await expect(save).toBeEnabled();

	// A tap is not a save.
	await save.click();
	await expect(form.getByTestId("profile-save-status")).toHaveCount(0);

	await hold(page, "exits-save");
	await expect(form.getByTestId("profile-save-status")).toContainText("Saved Young Solana coins");
	await expect(form.getByTestId("profile-save-status")).toContainText("arms nothing");
});

test("an agent draft is an approval card, never an already saved profile", async ({ page }) => {
	await page.goto("/exits");

	const draft = page.getByTestId("draft-draft-agent-young-solana");
	await expect(draft).toBeVisible();
	await expect(draft).toContainText("Save exit profile: Young Solana coins");
	// Every value is on the card, not just a summary: kind, take profit, and the
	// liquidity/risk match rules included.
	for (const fact of ["Name: Young Solana coins", "Kind: smart", "Matches: solana · meme · young · locked · high", "Stop: 20%", "Take profit: 25%", "+40% sells 50%", "Trailing: 12%", "Move stop to entry: yes"]) {
		await expect(draft).toContainText(fact);
	}
	await expect(draft).toContainText("not saved until you approve it");

	// Main's shared approval card rejects only with a reason (see #508).
	await draft.getByRole("button", { name: "Reject", exact: true }).click();
	await draft.locator("textarea").fill("rejected on the Exits screen");
	await draft.getByRole("button", { name: "Reject order" }).click();
	await expect(page.getByTestId("draft-decision")).toContainText("Draft rejected");
	await expect(page.getByTestId("draft-decision")).toContainText("No profile was saved");
});

test("approving the agent draft in fixture mode adds the profile to the table", async ({
	page,
}) => {
	await page.goto("/exits");
	const draftCard = page.getByTestId("draft-draft-agent-young-solana");
	await expect(draftCard).toBeVisible();
	// The agent panel carries its own approval cards, so hold this draft's own button.
	await hold(page, "approval-confirm", draftCard);
	await expect(page.getByTestId("draft-decision")).toContainText("Saved Young Solana coins");
	const table = page.locator("table").first();
	const saved = table.locator("tbody tr").filter({ hasText: "Young Solana coins" }).first();
	await expect(saved).toContainText("−20%");
});

test("editing a fixture profile saves the shown values, not stale ones", async ({ page }) => {
	await page.goto("/exits");
	const table = page.locator("table").first();
	const guarded = table.locator("tbody tr").filter({ hasText: "Guarded" }).first();
	await guarded.getByRole("link", { name: "Edit" }).click();

	const form = page.getByTestId("profile-form");
	await form.getByLabel("Stop loss percent").fill("6");
	await hold(page, "exits-save");

	const saved = page.locator("table").first().locator("tbody tr").filter({ hasText: "Guarded" }).first();
	await expect(saved).toContainText("−6%");
});

test("duplicating Fast meme keeps its stop, targets and Solana match", async ({ page }) => {
	await page.goto("/exits");
	const table = page.locator("table").first();
	const fast = table.locator("tbody tr").filter({ hasText: "Fast meme" }).first();
	await fast.getByRole("link", { name: "Duplicate" }).click();

	await hold(page, "exits-save");
	const form = page.getByTestId("profile-form");
	await expect(form.getByTestId("profile-save-status")).toContainText("Saved Fast meme copy");

	// A duplicate saves as a create, so it stays on the form (like a fresh
	// save above); the copy is checked in the Profiles table, as in the
	// stop-less test below.
	await page.getByRole("tab", { name: /Profiles/ }).click();
	const copy = page.locator("table").first().locator("tbody tr").filter({ hasText: "Fast meme copy" }).first();
	await expect(copy).toContainText("−25%");
	await expect(copy).toContainText("solana");
});

test("editing a stop-less profile never invents a stop", async ({ page }) => {
	await page.goto("/exits?tab=new");
	const form = page.getByTestId("profile-form");
	await form.getByLabel("Profile name").fill("Trail only");
	await form.getByLabel("Stop loss percent").fill("");
	await form.getByLabel("Trailing percent").fill("5");
	await hold(page, "exits-save");
	await expect(form.getByTestId("profile-save-status")).toContainText("Saved Trail only");

	await page.getByRole("tab", { name: /Profiles/ }).click();
	const table = page.locator("table").first();
	const row = table.locator("tbody tr").filter({ hasText: "Trail only" }).first();
	await expect(row.locator("td").nth(1)).toHaveText("—");
	await row.getByRole("link", { name: "Edit" }).click();
	await hold(page, "exits-save");

	const saved = page.locator("table").first().locator("tbody tr").filter({ hasText: "Trail only" }).first();
	await expect(saved.locator("td").nth(1)).toHaveText("—");
	await expect(saved.locator("td").nth(3)).toContainText("5%");
});

test("the Trade exits save is a held key", async ({ page }) => {
	await page.goto(TRADE_URL);
	const save = page.getByTestId("save-exits");
	await expect(save).toHaveAttribute("aria-keyshortcuts", "Space Enter");

	// A tap does nothing; the hold is what saves.
	await save.click();
	await expect(page.getByTestId("exits-status")).toHaveCount(0);
	await hold(page, "save-exits");
	await expect(page.getByTestId("exits-status")).toBeVisible();
});
