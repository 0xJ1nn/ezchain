import { createServer } from "node:net";
import { defineConfig } from "@playwright/test";
import { browserChannel } from "./e2e/browser-channel";
import { PROXY_TEST_API_URL, PROXY_TEST_TOKEN } from "./e2e/proxy-env";

function freePort(): number {
	const server = createServer();
	server.listen(0, "127.0.0.1");
	const address = server.address();
	server.close();
	if (address && typeof address === "object") return address.port;
	throw new Error("could not pick a free port for the Playwright web server");
}

const PORT = process.env.EZCHAIN_PW_PORT ?? String(freePort());
const BASE_URL = `http://127.0.0.1:${PORT}`;

export default defineConfig({
	testDir: "./e2e",
	testIgnore: "**/live-paper.spec.ts",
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
		// Installed Chrome when present, bundled Chromium otherwise. EZCHAIN_PW_CHANNEL
		// overrides the detection.
		channel: browserChannel(),
		viewport: { width: 1440, height: 900 },
		trace: "retain-on-failure",
	},
	webServer: {
		command: `NEXT_TELEMETRY_DISABLED=1 pnpm exec next start --hostname 127.0.0.1 --port ${PORT}`,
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
