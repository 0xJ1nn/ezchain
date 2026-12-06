// SPDX-License-Identifier: AGPL-3.0-or-later
import { defineConfig } from "@playwright/test";
import { browserChannel } from "../browser-channel";

const PORT = process.env.EZCHAIN_PW_LIVE_PORT ?? "3300";
const BASE_URL = `http://127.0.0.1:${PORT}`;

export default defineConfig({
	testDir: ".",
	testMatch: /.*\.spec\.ts/,
	timeout: 90_000,
	expect: { timeout: 15_000 },
	fullyParallel: false,
	workers: 1,
	reporter: [["list"]],
	use: {
		channel: browserChannel(),
		viewport: { width: 1440, height: 900 },
		trace: "retain-on-failure",
	},
	webServer: process.env.EZCHAIN_TESTBENCH_WEB_URL
		? undefined
		: {
				command: `NEXT_TELEMETRY_DISABLED=1 pnpm dev --port ${PORT}`,
				cwd: process.cwd(),
				url: BASE_URL,
				reuseExistingServer: false,
				timeout: 120_000,
				env: {
					EZCHAIN_WEB_MODE: "live",
					EZCHAIN_API_URL: process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000",
					EZCHAIN_API_TOKEN: process.env.EZCHAIN_API_TOKEN ?? "",
				},
			},
});
