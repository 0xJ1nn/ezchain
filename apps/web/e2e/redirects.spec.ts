// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// The map from the brand app. Every old address must answer with a permanent
// redirect to the surface that owns the read model. This spec opens a context
// without the legacy-route header the older surface specs use.
const map: Record<string, string> = {
	"/home": "/",
	"/m": "/",
	"/mobile": "/",
	"/more": "/",
	"/launches": "/markets?tab=launches",
	"/signals": "/markets?tab=signals",
	"/positions": "/portfolio",
	"/ledger": "/portfolio?tab=orders",
	"/performance": "/portfolio?tab=performance",
	"/reports": "/portfolio?tab=reports",
	"/strategies": "/automate",
	"/automations": "/automate",
	"/backtests": "/automate?tab=backtests",
	"/alerts": "/automate?tab=alerts",
	"/risk": "/settings/risk",
	"/chains": "/settings/chains",
	"/integrations": "/settings/integrations",
	"/security": "/settings/security",
	"/developer": "/settings/developer",
	"/operations": "/settings/operations",
	"/workspace": "/settings/workspace",
};

test("old addresses redirect to the app-map surfaces", async ({ browser, baseURL }) => {
	const context = await browser.newContext({
		baseURL,
		viewport: { width: 1440, height: 900 },
		// Default context options carry the legacy bypass header; clear it here.
		extraHTTPHeaders: {},
	});
	const page = await context.newPage();
	for (const [from, to] of Object.entries(map)) {
		// Assert the HTTP redirect itself, then that the browser lands on the target.
		// A raw fetch has no test header, so it exercises the real redirect.
		const response = await fetch(new URL(from, baseURL), { redirect: "manual" });
		expect(response.status, `${from} redirect status`).toBe(308);
		const location = new URL(response.headers.get("location") ?? "", baseURL);
		expect(location.pathname + location.search, from).toBe(to);
		await page.goto(from, { waitUntil: "domcontentloaded" });
		expect(new URL(page.url()).pathname + new URL(page.url()).search, from).toBe(to);
	}
	await context.close();
});
