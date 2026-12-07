// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The chat panel reads the model catalogue and shows a set-up state only when the
// catalogue was read and nothing in it is usable. A key is never collected here:
// the state links to the server-side key setup instructions instead.

const KEY_SETUP_URL =
	"https://github.com/0xJ1nn/ezchain/blob/main/docs/PROVIDER-KEYS.md";

const model = (overrides: Record<string, unknown>) => ({
	id: "anthropic/claude-sonnet-4-5",
	provider: "anthropic",
	label: "Claude Sonnet 4.5",
	tier: "your_key",
	available: true,
	keyless: false,
	has_key: false,
	...overrides,
});

test("a missing provider key shows the set-up state with a link to key setup", async ({
	page,
}) => {
	await page.route("**/api/v1/agent/models", async (route) => {
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				models: [
					model({ id: "anthropic/claude-sonnet-4-5", provider: "anthropic" }),
					model({ id: "openai/gpt-4o-mini", provider: "openai" }),
				],
			}),
		});
	});
	await page.goto("/");

	const setup = page.getByTestId("agent-model-setup");
	await expect(setup).toBeVisible();
	await expect(setup).toContainText("Set up your model.");
	await expect(setup).toContainText("never enters this app");
	const link = setup.getByRole("link", { name: "Key setup" });
	await expect(link).toHaveAttribute("href", KEY_SETUP_URL);
	// Nothing in the state accepts a key.
	await expect(setup.locator("input")).toHaveCount(0);
	await expect(page.getByText("Set up your model · PAPER")).toBeVisible();
});

test("a usable free model keeps the set-up state away", async ({ page }) => {
	await page.route("**/api/v1/agent/models", async (route) => {
		await route.fulfill({
			status: 200,
			contentType: "application/json",
			body: JSON.stringify({
				models: [
					model({ id: "anthropic/claude-sonnet-4-5", provider: "anthropic" }),
					model({
						id: "ollama/llama3.2",
						provider: "ollama",
						label: "Llama 3.2",
						tier: "free",
						keyless: true,
					}),
				],
			}),
		});
	});
	await page.goto("/");

	await expect(page.getByTestId("agent-model-setup")).toHaveCount(0);
	await expect(page.getByText("Waiting for you · PAPER")).toBeVisible();
});

test("an unread catalogue is unknown, not a setup problem", async ({ page }) => {
	await page.route("**/api/v1/agent/models", async (route) => {
		await route.fulfill({
			status: 503,
			contentType: "application/json",
			body: JSON.stringify({
				detail: { code: "PROVIDER_KEY_ENCRYPTION_UNAVAILABLE", message: "no store" },
			}),
		});
	});
	await page.goto("/");

	await expect(page.getByTestId("agent-model-setup")).toHaveCount(0);
});
