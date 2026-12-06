// SPDX-License-Identifier: AGPL-3.0-or-later
// Safe runtime facts for the system pages.
//
// Never read or print `EZCHAIN_API_TOKEN` here. The only token fact a page may show is
// whether a deployment token is configured, and the token itself stays server-side.

export type WebMode = "fixture" | "live";

export function webMode(): WebMode {
	return process.env.EZCHAIN_WEB_MODE === "fixture" ? "fixture" : "live";
}

/**
 * Reference galleries (`/states`, `/components`, `/mobile`) are design documentation.
 * They follow the one mode switch the app already has: a fixture build is the
 * development surface, live is the production one. Nothing else gates them.
 */
export function referenceSurfacesEnabled(): boolean {
	return webMode() === "fixture";
}

function origin(): URL {
	const raw = (process.env.EZCHAIN_API_URL ?? "http://127.0.0.1:8000").trim();
	try {
		const url = new URL(raw);
		if (url.protocol !== "http:" && url.protocol !== "https:") {
			return new URL("http://127.0.0.1:8000");
		}
		return url;
	} catch {
		return new URL("http://127.0.0.1:8000");
	}
}

/** Host and port only; path, query and credentials are dropped. */
export function apiHostOnly(): string {
	return origin().host;
}

export function apiDocsHref(): string {
	const url = origin();
	return `${url.protocol}//${url.host}/docs`;
}

export function apiTokenConfigured(): boolean {
	return Boolean(process.env.EZCHAIN_API_TOKEN);
}

export function publicUrlConfigured(): boolean {
	return Boolean(process.env.EZCHAIN_PUBLIC_URL);
}
