// SPDX-License-Identifier: AGPL-3.0-or-later
import { defineConfig } from "@playwright/test";
import { browserChannel } from "./e2e/browser-channel";

const API_URL = process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000";
const PORT = process.env.EZCHAIN_PW_LIVE_PORT ?? "3200";
const BASE_URL = `http://127.0.0.1:${PORT}`;

export default defineConfig({
	testDir: "./e2e",
	testMatch: /live-paper\.spec\.ts/,
	// A loaded 8 GB host can spend most of a minute on one server render, and the
	// route sweep visits every menu entry against real data.
	timeout: 600_000,
	expect: { timeout: 20_000 },
	fullyParallel: false,
	workers: 1,
	reporter: [["list"]],
	use: {
		baseURL: BASE_URL,
		channel: browserChannel(),
		viewport: { width: 1440, height: 900 },
		trace: "retain-on-failure",
	},
	webServer: {
		// The production build, like the default gate (#679): on a small host a dev
		// server compiles each visited route on demand and the paper flow times out.
		// Run `pnpm --filter @ezchain/web build` first.
		command: `NEXT_TELEMETRY_DISABLED=1 pnpm exec next start --hostname 127.0.0.1 --port ${PORT}`,
		url: BASE_URL,
		reuseExistingServer: false,
		timeout: 120_000,
		env: {
			EZCHAIN_WEB_MODE: "live",
			EZCHAIN_API_URL: API_URL,
			EZCHAIN_API_TOKEN: process.env.EZCHAIN_API_TOKEN ?? "",
			EZCHAIN_PUBLIC_URL: BASE_URL,
		},
	},
});
