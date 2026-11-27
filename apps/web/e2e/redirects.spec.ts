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
	});
	const page = await context.newPage();
	for (const [from, to] of Object.entries(map)) {
		// Assert the HTTP redirect itself, then that the browser lands on the target.
		const response = await page.request.get(from, { maxRedirects: 0 });
		expect(response.status(), `${from} redirect status`).toBe(308);
		expect((() => { const u = new URL(response.headers().location, baseURL); return u.pathname + u.search; })(), from).toBe(to);
		await page.goto(from, { waitUntil: "domcontentloaded" });
		expect(new URL(page.url()).pathname + new URL(page.url()).search, from).toBe(to);
	}
	await context.close();
});
