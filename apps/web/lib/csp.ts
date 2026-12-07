// SPDX-License-Identifier: AGPL-3.0-or-later

// The Content Security Policy the web server sends and the desktop shell enforces.
// apps/desktop/csp.cjs carries the same template and tests/test_csp_policy.py pins the
// two copies byte-identical, so a change here without the mirror fails the gate.
//
// Scripts get a per-response nonce and strict-dynamic: Next.js stamps the nonce on its
// own bootstrap and bundle tags, and strict-dynamic lets those trusted scripts load
// their chunks without allowlisting every origin. There is no inline-script allowance
// and no eval in the production policy. style-src keeps unsafe-inline because React
// and Next.js emit style attributes, which CSP nonces do not cover.
export const CSP_POLICY_TEMPLATE = [
	"default-src 'self'",
	"base-uri 'self'",
	"object-src 'none'",
	"frame-ancestors 'none'",
	"form-action 'self'",
	"img-src 'self' data: blob: https:",
	"font-src 'self' data:",
	"style-src 'self' 'unsafe-inline'",
	"script-src 'self' 'nonce-__NONCE__' 'strict-dynamic'",
	"connect-src 'self' https: ws: wss:",
].join("; ");

export function cspHeader(nonce: string): string {
	return CSP_POLICY_TEMPLATE.replaceAll("__NONCE__", nonce);
}
