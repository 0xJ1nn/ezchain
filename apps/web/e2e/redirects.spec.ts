// SPDX-License-Identifier: AGPL-3.0-or-later
import { NextRequest } from "next/server";
import { middleware } from "../middleware";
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
		const landed = await page.goto(from, { waitUntil: "domcontentloaded" });
		// An address that answers with the not-found page is a dead link, not a redirect.
		expect(landed?.status(), `${from} lands on a page`).toBe(200);
		expect(new URL(page.url()).pathname + new URL(page.url()).search, from).toBe(to);
	}
	await context.close();
});

// The legacy-route header is a test-only bypass for the older surface specs. It is
// honoured only when the e2e server sets EZCHAIN_E2E_LEGACY_ROUTES, so a production
// caller cannot skip the app map by sending the header itself.
test("the legacy-route header bypasses the app map only under the e2e flag", () => {
	const request = () =>
		new NextRequest(new URL("/risk", "http://127.0.0.1"), {
			headers: { "x-ezchain-legacy-route": "1" },
		});

	const previous = process.env.EZCHAIN_E2E_LEGACY_ROUTES;
	delete process.env.EZCHAIN_E2E_LEGACY_ROUTES;
	try {
		const redirected = middleware(request());
		expect(redirected.status).toBe(308);
		expect(new URL(redirected.headers.get("location") ?? "").pathname).toBe("/settings/risk");

		process.env.EZCHAIN_E2E_LEGACY_ROUTES = "1";
		const passed = middleware(request());
		expect(passed.status).toBe(200);
		expect(passed.headers.get("location")).toBeNull();
	} finally {
		if (previous === undefined) delete process.env.EZCHAIN_E2E_LEGACY_ROUTES;
		else process.env.EZCHAIN_E2E_LEGACY_ROUTES = previous;
	}
});
