// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// An irreversible approval must be reachable without a pointer. The hold is a
// deliberate 650 ms commitment: a tap or a short key press confirms nothing.
// Every state is the server's text; the agent's words keep their own box.

test("the approval card confirms on a held key and ignores a short press", async ({ page }) => {
	await page.goto("/components");

	const card = page.getByTestId("approval-card");
	await expect(card).toBeVisible();
	const approve = card.getByTestId("approval-confirm");
	await expect(approve).toHaveAttribute("aria-keyshortcuts", "Space Enter");

	// Hold timing runs on the page clock, not wall-clock waits, so a busy
	// runner cannot stretch a 180 ms press past the 650 ms hold. Under
	// page.clock an event's timeStamp is the fake performance.now() when
	// its handler reads it, so advancing the clock between down and up is
	// the press's real held duration.
	await approve.focus();
	await page.clock.install({ time: new Date("2026-01-01T00:00:00Z") });
	await page.clock.pauseAt(new Date("2026-01-01T00:01:00Z"));

	await page.keyboard.down("Space");
	await page.clock.runFor(180);
	await page.keyboard.up("Space");
	await page.clock.runFor(500);
	await page.clock.resume();
	await expect(card).not.toContainText("Executing");

	await approve.focus();
	await page.clock.pauseAt(new Date("2026-01-01T00:02:00Z"));
	await page.keyboard.down("Enter");
	await page.clock.runFor(800);
	await page.clock.resume();
	await expect(card).toContainText("Executing the stored order", { timeout: 3000 });
	await page.keyboard.up("Enter");
	await expect(card.getByTestId("approval-announcement")).toContainText("Approved.");
});

for (const { by, confirms } of [
	{ by: "key", confirms: true },
	{ by: "mouse", confirms: false },
]) {
	test(`a pointer that leaves the button ${confirms ? "keeps" : "cancels"} a ${by} hold`, async ({ page }) => {
		await page.goto("/components");
		const card = page.getByTestId("approval-card");
		const approve = card.getByTestId("approval-confirm");
		await approve.scrollIntoViewIfNeeded();
		await approve.hover();
		await page.clock.install({ time: new Date("2026-01-01T00:00:00Z") });
		await page.clock.pauseAt(new Date("2026-01-01T00:01:00Z"));

		if (by === "key") {
			await approve.focus();
			await page.keyboard.down("Space");
		} else {
			await page.mouse.down();
		}
		await page.clock.runFor(200);
		await page.mouse.move(0, 0);
		// Not yet: leaving never confirms early either.
		await expect(card).not.toContainText("Executing");
		await page.clock.runFor(600);
		await page.clock.resume();
		if (confirms) await expect(card).toContainText("Executing the stored order", { timeout: 3000 });
		else await expect(card).toHaveAttribute("data-state", "pending");
		if (by === "key") await page.keyboard.up("Space");
		else await page.mouse.up();
	});
}

test("a key released early confirms nothing after the pointer has left", async ({ page }) => {
	await page.goto("/components");
	const card = page.getByTestId("approval-card");
	const approve = card.getByTestId("approval-confirm");
	await approve.scrollIntoViewIfNeeded();
	await approve.hover();
	await approve.focus();
	await page.clock.install({ time: new Date("2026-01-01T00:00:00Z") });
	await page.clock.pauseAt(new Date("2026-01-01T00:01:00Z"));
	await page.keyboard.down("Space");
	await page.clock.runFor(200);
	await page.mouse.move(0, 0);
	await page.keyboard.up("Space");
	await page.clock.runFor(1000);
	await page.clock.resume();
	await expect(card).toHaveAttribute("data-state", "pending");
});

test("server facts, reason codes and expiry are separate from the agent's words", async ({
	page,
}) => {
	await page.goto("/components");
	const card = page.getByTestId("approval-card");

	await expect(card.getByTestId("approval-facts")).toContainText("Worst case");
	await expect(card.getByTestId("approval-headline")).toContainText("Buy");
	await expect(card.getByTestId("approval-headline")).toContainText("$500.00");
	await expect(card.getByTestId("approval-headline")).toContainText("≈ 0.1424 ETH at $3,512.18");
	await expect(card.getByTestId("approval-headline")).toContainText("PAPER");
	await expect(card.getByTestId("approval-reasons")).toContainText("SIZE_OK");
	await expect(card.getByTestId("approval-reasons")).toContainText("NEEDS_APPROVAL");
	await expect(card.getByTestId("approval-reasons")).toContainText(
		"Under the 5% single-asset limit.",
	);
	// A choice warning is demonstrated on a decided card; the pending board card
	// carries only its reason rows.
	await expect(
		page.getByTestId("approval-card-executing").getByTestId("approval-warnings"),
	).toContainText("POSITION_LIMIT");
	await expect(card.getByTestId("approval-expiry")).toBeVisible();

	const words = card.getByTestId("approval-agent-words");
	await expect(words).toContainText("The agent's words");
	await expect(words).toContainText("Cleanest trend");
	// No server code, no countdown, no fact row lives in the agent's box.
	await expect(words.locator("code")).toHaveCount(0);
	await expect(words.locator("dl")).toHaveCount(0);
});

test("the card renders all eight states from the server's state", async ({ page }) => {
	await page.goto("/components");
	const gallery = page.getByTestId("approval-gallery");

	for (const state of [
		"pending",
		"executing",
		"executed",
		"rejected",
		"expired",
		"superseded",
		"failed",
		"risk-blocked",
	]) {
		await expect(gallery.locator(`[data-state="${state}"]`)).toHaveCount(1);
	}

	await expect(page.getByTestId("approval-card-executed")).toContainText("Executed by the server.");
	await expect(page.getByTestId("approval-card-expired")).toContainText("Expired before a decision.");
	await expect(page.getByTestId("approval-card-superseded")).toContainText("Superseded");
	await expect(page.getByTestId("approval-card-failed")).toContainText("Execution failed.");
	await expect(page.getByTestId("approval-card-risk-blocked")).toContainText("SAFETY_UNVERIFIED");

	// Only a pending approval offers a hold; a decided one and a server refusal do not.
	await expect(gallery.getByTestId("approval-confirm")).toHaveCount(1);
	await expect(
		page.getByTestId("approval-card-risk-blocked").getByTestId("approval-confirm"),
	).toHaveCount(0);
});

test("reject is completed with the keyboard and carries the person's reason", async ({ page }) => {
	await page.goto("/components");
	const card = page.getByTestId("approval-card");

	await card.getByRole("button", { name: "Reject", exact: true }).focus();
	await page.keyboard.press("Enter");

	const note = card.getByLabel("Why reject this order?");
	await expect(note).toBeFocused();
	const submit = card.getByRole("button", { name: "Reject order" });
	await expect(submit).toBeDisabled();

	await page.keyboard.type("The stop is wrong for this size.");
	await expect(submit).toBeEnabled();
	await submit.focus();
	await page.keyboard.press("Enter");

	await expect(card).toHaveAttribute("data-state", "rejected");
	await expect(card.getByTestId("approval-status")).toContainText("Rejected.");
	await expect(card.getByTestId("approval-announcement")).toContainText(
		"Rejected with your reason.",
	);
});

test("cancel is keyboard reachable, announced and decides nothing", async ({ page }) => {
	await page.goto("/components");
	const card = page.getByTestId("approval-card");

	// The board footer has no Cancel; cancelling happens inside the reject flow.
	await expect(card.getByRole("button", { name: "Cancel" })).toHaveCount(0);
	await card.getByRole("button", { name: "Reject", exact: true }).focus();
	await page.keyboard.press("Enter");
	await card.getByRole("button", { name: "Cancel" }).focus();
	await page.keyboard.press("Enter");

	await expect(card.getByTestId("approval-announcement")).toContainText(
		"Cancelled. Nothing was decided.",
	);
	await expect(card).toHaveAttribute("data-state", "pending");
	await expect(card.locator("textarea")).toHaveCount(0);
});

test("the card offers no field that could widen the stored order", async ({ page }) => {
	await page.goto("/components");
	const card = page.getByTestId("approval-card");

	// The facts are text; the only controls are the decision keys, and the one text
	// field (a rejection reason) appears only after Reject and is never an order.
	await expect(card.locator("input, select, textarea")).toHaveCount(0);
	await expect(card.getByRole("button", { name: "Approve buy" })).toHaveCount(1);
	await expect(card.getByRole("button", { name: "Reject", exact: true })).toHaveCount(1);
	await expect(card.getByRole("button", { name: "Cancel" })).toHaveCount(0);
});

test("the card fits its column at 1440 and 390 without clipping a value", async ({ page }) => {
	for (const width of [1440, 390]) {
		await page.setViewportSize({ width, height: 900 });
		await page.goto("/components");
		const card = page.getByTestId("approval-card");
		await expect(card).toBeVisible();

		// The card clips at its border box (overflow: hidden), so anything that
		// crosses the edge is silently cut: the PAPER pill, a value, a button.
		const outside = await card.evaluate((el) => {
			const box = el.getBoundingClientRect();
			const bad: string[] = [];
			for (const node of el.querySelectorAll("*")) {
				const rect = node.getBoundingClientRect();
				if (rect.width <= 1) continue; // the 1 px live region is clipped on purpose
				if (rect.right > box.right + 0.5 || rect.left < box.left - 0.5) {
					bad.push(
						`${node.tagName.toLowerCase()} ${rect.left.toFixed(0)}..${rect.right.toFixed(0)}`,
					);
				}
			}
			return bad;
		});
		expect(outside, `clipped at ${width}px`).toEqual([]);

		// A server value stays on one line; a wrapped value is a layout failure.
		const wrapped = await card.locator("dd").evaluateAll((values) =>
			values
				.filter((value) => value.getBoundingClientRect().height > 20)
				.map((value) => value.textContent),
		);
		expect(wrapped, `wrapped at ${width}px`).toEqual([]);
	}
});

test("the approval key follows the Confirm with setting", async ({ page }) => {
	await page.goto("/components");
	await page.evaluate(() => localStorage.setItem("ez-confirm", "double"));
	await page.reload();
	const card = page.getByTestId("approval-card");
	const approve = card.getByTestId("approval-confirm");
	// The board's key keeps its "Approve buy" label until armed; the gesture changes.
	await expect(approve).toHaveAttribute("aria-label", "Approve buy");
	// Two quick taps approve in double mode; in hold mode neither tap is a hold. The
	// gesture's 2 s arm window runs on the page clock, so machine load cannot let it
	// lapse between the two clicks and the armed label is deterministic to assert.
	await page.clock.install({ time: new Date("2026-01-01T00:00:00Z") });
	await page.clock.pauseAt(new Date("2026-01-01T00:03:00Z"));
	await approve.click();
	await expect(approve).toHaveAttribute("aria-label", "Tap again to approve buy");
	await approve.click();
	await page.clock.resume();
	await expect(card).toContainText("Executing the stored order");
});
