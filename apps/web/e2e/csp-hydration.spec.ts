// SPDX-License-Identifier: AGPL-3.0-or-later
import { expect, test } from "./test";

// Every product page the app serves, with one fixture instance for each dynamic
// segment. Legacy aliases are redirects in production (e2e/redirects.spec.ts).
const ROUTES = [
	"/",
	"/automate",
	"/components",
	"/exits",
	"/gallery",
	"/markets",
	"/onboarding",
	"/portfolio",
	"/positions",
	"/positions/solana/7atgF8KQo4wJrD5ATGX7t1V2zVvykPJbFfNeVf1icFv1",
	"/settings",
	"/settings/general",
	"/settings/risk",
	"/settings/trade-policy",
	"/settings/trading",
	"/sign-in",
	"/states",
	"/strategies",
	"/strategies/str-bonk-graph",
	"/strategies/str-bonk-graph/builder",
	"/strategies/builder",
	"/tokens/solana/DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263",
	"/trade",
	"/wallets",
	"/wallets/wallet_solana",
	"/watchlist",
];

function scriptDirective(csp: string): string {
	return (
		csp
			.split(";")
			.map((part) => part.trim())
			.find((part) => part.startsWith("script-src")) ?? ""
	);
}

test.describe("the nonce content security policy", () => {
	test.beforeEach(async ({ page }) => {
		await page.addInitScript(() => {
			const violations: string[] = [];
			document.addEventListener("securitypolicyviolation", (event) => {
				violations.push(
					`${event.violatedDirective} blocked ${event.blockedURI} at ${event.sourceFile}:${event.lineNumber}`,
				);
			});
			(window as unknown as { __cspViolations: string[] }).__cspViolations = violations;
		});
	});

	for (const route of ROUTES) {
		test(`${route} hydrates under the nonce policy`, async ({ page }) => {
			const response = await page.goto(route);
			expect(response, `${route} response`).not.toBeNull();
			const csp = response?.headers()["content-security-policy"] ?? "";
			expect(csp, `${route} CSP`).toContain("script-src 'self' 'nonce-");
			expect(csp, `${route} CSP`).toContain("'strict-dynamic'");
			expect(scriptDirective(csp), `${route} script-src`).not.toContain("unsafe-inline");
			expect(csp, `${route} CSP`).not.toContain("unsafe-eval");

			// The hydration marker is set by a client effect, so it only appears when
			// the nonced scripts actually ran.
			await expect(page.locator("html"), `${route} hydrated`).toHaveAttribute(
				"data-hydrated",
				"true",
			);

			const violations = await page.evaluate(
				() => (window as unknown as { __cspViolations: string[] }).__cspViolations,
			);
			expect(violations, `${route} CSP violations`).toEqual([]);

			// Next stamps the per-response nonce on every script it emits. A script
			// carrying a different nonce (or none) would be blocked once it loads.
			const headerNonce = csp.match(/'nonce-([^']+)'/)?.[1];
			expect(headerNonce, `${route} header nonce`).toBeTruthy();
			const scriptNonces = await page.evaluate(() =>
				Array.from(document.querySelectorAll("script"))
					.map((script) => script.nonce)
					.filter(Boolean),
			);
			expect(scriptNonces.length, `${route} nonced scripts`).toBeGreaterThan(0);
			for (const nonce of scriptNonces) expect(nonce, `${route} script nonce`).toBe(headerNonce);
		});
	}
});
