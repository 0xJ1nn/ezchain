// SPDX-License-Identifier: AGPL-3.0-or-later
import { NextResponse, type NextRequest } from "next/server";
import { cspHeader } from "./lib/csp";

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
	if (!(legacyRoutes() && request.headers.get("x-ezchain-legacy-route") === "1")) {
		const target = redirects[request.nextUrl.pathname];
		if (target) return NextResponse.redirect(new URL(target, request.url), 308);
	}

	// next dev compiles with eval-based source maps, so the production policy only
	// applies to a production server. The Playwright gate runs `next start`.
	if (process.env.NODE_ENV !== "production") return NextResponse.next();

	// Next.js reads the nonce from the request's CSP header and stamps it on the
	// framework and page scripts it emits; the response header is what the browser
	// enforces. A fresh nonce per response means a cached page can never replay one.
	const nonce = btoa(crypto.randomUUID());
	const policy = cspHeader(nonce);
	const requestHeaders = new Headers(request.headers);
	requestHeaders.set("x-nonce", nonce);
	requestHeaders.set("Content-Security-Policy", policy);

	const response = NextResponse.next({ request: { headers: requestHeaders } });
	response.headers.set("Content-Security-Policy", policy);
	return response;
}

export const config = {
	// Every page response, but not the static assets Next serves from _next/static.
	matcher: [
		{
			source:
				"/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)",
			missing: [
				{ type: "header", key: "next-router-prefetch" },
				{ type: "header", key: "purpose", value: "prefetch" },
			],
		},
	],
};
