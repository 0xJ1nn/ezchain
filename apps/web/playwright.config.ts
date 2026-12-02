import { defineConfig } from "@playwright/test";
import { browserChannel } from "./e2e/browser-channel";
import { PROXY_TEST_API_URL, PROXY_TEST_TOKEN } from "./e2e/proxy-env";

const PORT = process.env.EZCHAIN_PW_PORT ?? "3100";
const BASE_URL = `http://127.0.0.1:${PORT}`;

export default defineConfig({
	testDir: "./e2e",
	testIgnore: "**/live-paper.spec.ts",
	globalSetup: "./e2e/global-setup.ts",
	// `next dev` compiles each route on first hit; the route-hopping sidebar test visits
	// every route in one test, and on a small host (8GB, cold cache) one pass can stretch
	// past two minutes of compile stalls. Workers stay capped to half the cores.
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
		command: `NEXT_TELEMETRY_DISABLED=1 pnpm dev --port ${PORT}`,
		url: BASE_URL,
		reuseExistingServer: false,
		timeout: 120_000,
		env: {
			// The gate runs the fixture mode. A spec that needs the live read model can
			// start the web server against a local API by setting both variables.
			EZCHAIN_WEB_MODE: process.env.EZCHAIN_WEB_MODE ?? "fixture",
			EZCHAIN_API_URL: process.env.EZCHAIN_API_URL ?? PROXY_TEST_API_URL,
			EZCHAIN_API_TOKEN: PROXY_TEST_TOKEN,
		},
	},
});
