// SPDX-License-Identifier: AGPL-3.0-or-later
import { NextResponse, type NextRequest } from "next/server";

// The brand app map keeps every old address working as a real HTTP redirect.
// The e2e server sets EZCHAIN_E2E_LEGACY_ROUTES so the existing legacy route
// specs can exercise the pages they still pin through a request header. The
// bypass is honoured only under that test-only flag, so a production request can
// never skip the map with a header; the redirect spec asserts the same addresses
// without it.
const legacyRoutes = () => process.env.EZCHAIN_E2E_LEGACY_ROUTES === "1";
const redirects: Record<string, string> = {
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

export function middleware(request: NextRequest) {
	if (legacyRoutes() && request.headers.get("x-ezchain-legacy-route") === "1") {
		return NextResponse.next();
	}
	const target = redirects[request.nextUrl.pathname];
	if (!target) return NextResponse.next();
	return NextResponse.redirect(new URL(target, request.url), 308);
}

export const config = {
	matcher: [
		"/home", "/m", "/mobile", "/more", "/launches", "/signals", "/positions",
		"/ledger", "/performance", "/reports", "/strategies", "/automations",
		"/backtests", "/alerts", "/risk", "/chains", "/integrations", "/security",
		"/developer", "/operations", "/workspace",
	],
};
