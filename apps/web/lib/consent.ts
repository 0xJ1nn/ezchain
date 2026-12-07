// SPDX-License-Identifier: AGPL-3.0-or-later
// Consent records kept in this browser. A record names the notice version that was
// accepted and when; a new version asks again. This is a browser record, not a
// server-side approval, and a blocked storage API never counts as an acceptance.

export interface ConsentRecord {
	version: string;
	acceptedAt: string;
}

export const CONSENT_KEYS = {
	firstRun: "ezchain.consent.first-run.v1",
	strategy: "ezchain.consent.strategy.v1",
} as const;

export function readConsent(key: string): ConsentRecord | null {
	try {
		const raw = window.localStorage.getItem(key);
		if (!raw) return null;
		const parsed = JSON.parse(raw) as Partial<ConsentRecord>;
		if (typeof parsed.version !== "string" || typeof parsed.acceptedAt !== "string") {
			return null;
		}
		return { version: parsed.version, acceptedAt: parsed.acceptedAt };
	} catch {
		return null;
	}
}

export function hasCurrentConsent(key: string, version: string): boolean {
	return readConsent(key)?.version === version;
}

/** Record an acceptance. Returns null when storage refused it, so no caller reports success. */
export function recordConsent(key: string, version: string): ConsentRecord | null {
	const record: ConsentRecord = { version, acceptedAt: new Date().toISOString() };
	try {
		window.localStorage.setItem(key, JSON.stringify(record));
	} catch {
		return null;
	}
	return record;
}

export function stamp(record: ConsentRecord): string {
	return `${record.acceptedAt.slice(0, 16).replace("T", " ")} UTC · v${record.version}`;
}
