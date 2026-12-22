// SPDX-License-Identifier: AGPL-3.0-or-later
import { createServer, type Server } from "node:http";
import { expect, test } from "./test";
import { fixtureAgentApprovals, fixtureAgentState } from "../lib/agent-fixtures";
import { PROXY_TEST_API_URL } from "./proxy-env";

// The chat panel reads the model catalogue and shows a set-up state only when the
// catalogue was read and nothing in it is usable. A key is never collected here:
// the state links to the server-side key setup instructions instead.
//
// The panel is rendered by the server, so the catalogue has to come from the API the
// web server calls. These cases run the fake API on the proxy port under
// EZCHAIN_WEB_MODE=live and are skipped in the fixture build, like the dashboard's
// server-read cases.

const KEY_SETUP_URL =
	"https://github.com/0xJ1nn/ezchain/blob/main/docs/PROVIDER-KEYS.md";

const live = process.env.EZCHAIN_WEB_MODE === "live";
const apiPort = Number(new URL(process.env.EZCHAIN_API_URL ?? PROXY_TEST_API_URL).port || 80);

const model = (overrides: Record<string, unknown>) => ({
	id: "anthropic/claude-sonnet-4-5",
	provider: "anthropic",
	label: "Claude Sonnet 4.5",
	available: true,
	keyless: false,
	has_key: false,
	...overrides,
});

test.describe("the model set-up state under a live server read", () => {
	test.describe.configure({ mode: "serial" });

	let api: Server | null = null;
	let reply: "no-usable" | "usable" | "unread" = "no-usable";

	test.beforeAll(async () => {
		if (!live) return;
		api = createServer((request, response) => {
			const url = new URL(request.url ?? "/", "http://127.0.0.1");
			response.setHeader("content-type", "application/json");
			// The shell reads the agent's state and approvals before the panel can open; an
			// unanswered read shows the panel's offline state instead of the set-up state.
			if (url.pathname === "/api/v1/agent/state") {
				response.end(JSON.stringify(fixtureAgentState()));
				return;
			}
			if (url.pathname === "/api/v1/paper/approvals") {
				response.end(JSON.stringify(fixtureAgentApprovals()));
				return;
			}
			if (url.pathname === "/api/v1/agent/models") {
				if (reply === "unread") {
					response.statusCode = 503;
					response.end(
						JSON.stringify({
							detail: {
								code: "PROVIDER_KEY_ENCRYPTION_UNAVAILABLE",
								message: "no store",
							},
						}),
					);
					return;
				}
				response.end(
					JSON.stringify({
						models: [
							model({}),
							reply === "usable"
								? model({ id: "ollama/llama3.2", provider: "ollama", keyless: true })
								: model({ id: "openai/gpt-4o-mini", provider: "openai" }),
						],
					}),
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

	test("a missing provider key shows the set-up state with a link to key setup", { tag: "@live" }, async ({
		page,
	}) => {
		test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the panel performs the read");
		reply = "no-usable";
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

	test("a usable free model keeps the set-up state away", { tag: "@live" }, async ({ page }) => {
		test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the panel performs the read");
		reply = "usable";
		await page.goto("/");

		await expect(page.getByTestId("agent-model-setup")).toHaveCount(0);
		await expect(page.getByText("Waiting for you · PAPER")).toBeVisible();
	});

	test("an unread catalogue is unknown, not a setup problem", { tag: "@live" }, async ({ page }) => {
		test.skip(!live, "needs EZCHAIN_WEB_MODE=live so the panel performs the read");
		reply = "unread";
		await page.goto("/");

		await expect(page.getByTestId("agent-model-setup")).toHaveCount(0);
	});
});
