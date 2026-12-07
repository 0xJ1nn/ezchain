// SPDX-License-Identifier: AGPL-3.0-or-later
// Evidence capture only: board (left) against the built panel (right), one
// composed image per theme at deviceScaleFactor 2. Not committed.
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "./test";

const BOARD = "/Users/0xj1n/Projects/ezchain-workspace/design/brand/agent.html";
const OUT = "/Users/0xj1n/Projects/ezchain-workspace/labs/company/runs/wave7/sbs-252";

test.use({ deviceScaleFactor: 2 });

function dataUrl(buffer: Buffer): string {
	return `data:image/png;base64,${buffer.toString("base64")}`;
}

for (const theme of ["dark", "light"] as const) {
	test(`board vs build, ${theme}`, async ({ page }) => {
		mkdirSync(OUT, { recursive: true });
		await page.setViewportSize({ width: 1440, height: 900 });
		await page.goto(`file://${BOARD}?theme=${theme}`);
		const boardParts = [
			await page.locator(".convo").screenshot(),
			await page.locator(".think-row").screenshot(),
			await page.locator(".harness").screenshot(),
			await page.locator(".phones").screenshot(),
		];

		await page.addInitScript((value) => {
			window.localStorage.setItem("ezchain.theme", value);
		}, theme);
		await page.goto("/");
		await page.waitForFunction(() => document.documentElement.dataset.hydrated === "true");
		await expect(page.locator("html")).toHaveAttribute("data-theme", theme);
		const panel = await page.locator("[data-testid='agent-panel']").screenshot();

		const boardColumn = boardParts
			.map((part) => `<img src="${dataUrl(part)}" style="width:1440px;display:block"/>`)
			.join("");
		await page.setContent(
			`<body style="margin:0;background:#101014;font-family:sans-serif">
				<div style="display:flex;gap:16px;align-items:flex-start;padding:16px">
					<div style="display:grid;gap:16px;width:1440px">${boardColumn}</div>
					<div style="display:grid;gap:8px;width:400px">
						<div style="color:#aaa;font:12px monospace">built · ${theme}</div>
						<img src="${dataUrl(panel)}" style="width:400px;display:block"/>
					</div>
				</div>
			</body>`,
		);
		const shot = await page.screenshot({ fullPage: true });
		writeFileSync(join(OUT, `agent-panel-${theme}.png`), shot);
	});
}
