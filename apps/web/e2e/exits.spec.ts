// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The Exits screen: the smart mapping and the profile table read the protection
// API, the editor writes behind a held save, and an agent draft is an approval
// card that only a person's decision turns into a profile. Fixture mode only.

const TRADE_URL =
	"/trade?chain=solana&token=DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263";

async function hold(page: import("@playwright/test").Page, testId: string) {
	const key = page.getByTestId(testId);
	await key.focus();
	await page.keyboard.down("Enter");
	await page.waitForTimeout(900);
	await page.keyboard.up("Enter");
}

test("the Exits screen shows the smart mapping, the profile table and the effective profile", async ({
	page,
}) => {
	await page.goto("/exits");
	await expect(page.getByRole("heading", { name: "Exits", level: 1 })).toBeVisible();

	const tabs = page.getByRole("tablist", { name: "Exits sections" });
	await expect(tabs.getByRole("tab", { name: /Profiles/ })).toHaveAttribute("aria-selected", "true");
	await expect(tabs.getByRole("tab", { name: "New profile" })).toHaveAttribute("aria-selected", "false");

	// Smart exits: the tag mapping and what applies right now, from the API.
	const smart = page.getByRole("region", { name: "Smart exits" });
	await expect(smart).toContainText("Fast meme");
	await expect(smart).toContainText("Right now");
	await expect(smart).toContainText("solana");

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

	// The one switch behind Smart exits is a person's setting.
	const policy = page.getByRole("switch", { name: "Auto-save agent exit-profile drafts" });
	await expect(policy).toHaveAttribute("aria-checked", "false");
	await expect(smart).toContainText("Asks before saving");
	await policy.click();
	await expect(policy).toHaveAttribute("aria-checked", "true");
	await expect(smart).toContainText("Auto saves agent drafts");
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
	// Every value is on the card, not just a summary.
	for (const fact of ["Name: Young Solana coins", "Matches: solana · meme · young", "Stop: 20%", "+40% sells 50%", "Trailing: 12%", "Move stop to entry: yes"]) {
		await expect(draft).toContainText(fact);
	}
	await expect(draft).toContainText("not saved until you approve it");

	await draft.getByRole("button", { name: "Cancel" }).click();
	await expect(page.getByTestId("draft-decision")).toContainText("Draft rejected");
	await expect(page.getByTestId("draft-decision")).toContainText("No profile was saved");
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
