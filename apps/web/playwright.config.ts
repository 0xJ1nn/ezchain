// SPDX-License-Identifier: AGPL-3.0-or-later
import { execSync } from "node:child_process";
import { defineConfig } from "@playwright/test";
import { browserChannel } from "./e2e/browser-channel";
import { PROXY_TEST_API_URL, PROXY_TEST_TOKEN } from "./e2e/proxy-env";

function freePort(): number {
	const out = execSync(
		'node -e "const s=require(\'net\').createServer();s.listen(0,\'127.0.0.1\',()=>{process.stdout.write(String(s.address().port));s.close();});"',
		{ encoding: "utf8" },
	);
	const port = Number(out.trim());
	if (Number.isInteger(port) && port > 0) return port;
	throw new Error("could not pick a free port for the Playwright web server");
}

// Playwright evaluates this file in the runner and again in every worker process. The port is picked once in the
// runner and kept in the environment, which the workers inherit, so every worker talks to the one web server.
process.env.EZCHAIN_PW_PORT ??= String(freePort());
// The runner is not the built bundle: specs that exercise fixture mode in-process need the
// same compiled boundary the web build has. The shipped bundle still gets its value
// inlined by next.config, so this changes nothing about what a deployment can select.
process.env.EZCHAIN_FIXTURES_COMPILED ??= "1";
const PORT = process.env.EZCHAIN_PW_PORT;
const BASE_URL = `http://127.0.0.1:${PORT}`;
const DEV_SERVER = process.env.EZCHAIN_PW_DEV === "1";

export default defineConfig({
	testDir: "./e2e",
	testIgnore: ["**/live-paper.spec.ts", "**/parity/**"],
	globalSetup: "./e2e/global-setup.ts",
	// The production server serves the prebuilt app; the old `next dev` compile-stall
	// budget is no longer needed, but a route-hopping test can still be slow on an 8 GB
	// host. Workers stay capped to a quarter of the cores.
	timeout: 240_000,
	expect: { timeout: 15_000 },
	fullyParallel: true,
	workers: "25%",
	reporter: [["list"]],
	use: {
		baseURL: BASE_URL,
		// Legacy surface specs still pin the old addresses. The redirects spec opens
		// a context without this header to assert the real app-map redirects.
		extraHTTPHeaders: { "x-ezchain-legacy-route": "1" },
		// Installed Chrome when present, bundled Chromium otherwise. EZCHAIN_PW_CHANNEL
		// overrides the detection.
		channel: browserChannel(),
		viewport: { width: 1440, height: 900 },
		trace: "retain-on-failure",
	},
	webServer: {
		command: DEV_SERVER
			? `NEXT_TELEMETRY_DISABLED=1 pnpm exec next dev --hostname 127.0.0.1 --port ${PORT}`
			: `NEXT_TELEMETRY_DISABLED=1 pnpm exec next start --hostname 127.0.0.1 --port ${PORT}`,
		url: BASE_URL,
		reuseExistingServer: false,
		timeout: 120_000,
		env: {
			// The gate runs the fixture mode. A spec that needs the live read model can
			// start the web server against a local API by setting both variables.
			EZCHAIN_WEB_MODE: process.env.EZCHAIN_WEB_MODE ?? "fixture",
			// Fixture mode is only selectable in a build compiled with the boundary; the
			// gate's build sets this too, and `next dev` reads it when next.config loads.
			EZCHAIN_WEB_FIXTURES: "1",
			EZCHAIN_API_URL: process.env.EZCHAIN_API_URL ?? PROXY_TEST_API_URL,
			EZCHAIN_API_TOKEN: PROXY_TEST_TOKEN,
			// Test-only: lets the legacy surface specs keep pinning their old
			// addresses through a request header. Unset in production.
			EZCHAIN_E2E_LEGACY_ROUTES: "1",
		},
	},
});
