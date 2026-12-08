// SPDX-License-Identifier: AGPL-3.0-or-later
import { execSync } from "node:child_process";
import { existsSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { defineConfig } from "@playwright/test";
import { browserChannel } from "./e2e/browser-channel";
import { PROXY_TEST_API_URL, PROXY_TEST_TOKEN } from "./e2e/proxy-env";

// The board-vs-build parity gate. It needs the private brand boards, so it is a
// deliberate check, never part of the default gate:
//
//   EZCHAIN_BOARD_DIR=~/Projects/ezchain-workspace/design/brand \
//   EZCHAIN_PARITY_OUT=~/Projects/ezchain-workspace/labs/company/runs/wave7/sbs-520 \
//   pnpm exec playwright test --config playwright.parity.config.ts
//
// Run `pnpm build` first: the app server serves the production build.

function freePort(): number {
	const out = execSync(
		'node -e "const s=require(\'net\').createServer();s.listen(0,\'127.0.0.1\',()=>{process.stdout.write(String(s.address().port));s.close();});"',
		{ encoding: "utf8" },
	);
	const port = Number(out.trim());
	if (Number.isInteger(port) && port > 0) return port;
	throw new Error("could not pick a free port for the parity web server");
}

process.env.EZCHAIN_PW_PORT ??= String(freePort());
process.env.EZCHAIN_BOARD_PORT ??= String(freePort());
const PORT = process.env.EZCHAIN_PW_PORT;
const BOARD_PORT = process.env.EZCHAIN_BOARD_PORT;
const BASE_URL = `http://127.0.0.1:${PORT}`;
const BOARD_URL = `http://127.0.0.1:${BOARD_PORT}`;
process.env.EZCHAIN_BOARD_URL = BOARD_URL;

const BOARD_DIR =
	process.env.EZCHAIN_BOARD_DIR ??
	path.join(os.homedir(), "Projects", "ezchain-workspace", "design", "brand");
if (!existsSync(path.join(BOARD_DIR, "app.html"))) {
	throw new Error(
		`the brand boards are not at ${BOARD_DIR}; set EZCHAIN_BOARD_DIR to the design/brand folder`,
	);
}

export default defineConfig({
	testDir: "./e2e/parity",
	// One lane at a time: the host is small and the captures are the evidence.
	fullyParallel: false,
	workers: 1,
	timeout: 300_000,
	expect: { timeout: 20_000 },
	reporter: [["list"]],
	use: {
		baseURL: BASE_URL,
		channel: browserChannel(),
		viewport: { width: 1440, height: 900 },
		// The side-by-side evidence is captured at 2× for the lead's review.
		deviceScaleFactor: 2,
		trace: "retain-on-failure",
	},
	webServer: [
		{
			command: `NEXT_TELEMETRY_DISABLED=1 pnpm exec next start --hostname 127.0.0.1 --port ${PORT}`,
			url: BASE_URL,
			reuseExistingServer: false,
			timeout: 120_000,
			env: {
				EZCHAIN_WEB_MODE: process.env.EZCHAIN_WEB_MODE ?? "fixture",
				EZCHAIN_API_URL: process.env.EZCHAIN_API_URL ?? PROXY_TEST_API_URL,
				EZCHAIN_API_TOKEN: PROXY_TEST_TOKEN,
			},
		},
		{
			command: `python3 -m http.server ${BOARD_PORT} --bind 127.0.0.1 --directory "${BOARD_DIR}"`,
			url: BOARD_URL,
			reuseExistingServer: false,
			timeout: 30_000,
		},
	],
});
