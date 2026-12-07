// SPDX-License-Identifier: AGPL-3.0-or-later
// The strategy first-use consent kept in this browser. A record names the wording
// version that was accepted and when; a new version asks again. This is a browser
// record, not a server-side approval, and a blocked storage API never counts as an
// acceptance.

import { STRATEGY_CONSENT_VERSION } from "./disclaimer";

export const STRATEGY_CONSENT_KEY = "ezchain.consent.strategy.v1";

export interface StrategyConsentRecord {
	version: string;
	acceptedAt: string;
}

export function readStrategyConsent(): StrategyConsentRecord | null {
	try {
		const raw = window.localStorage.getItem(STRATEGY_CONSENT_KEY);
		if (!raw) return null;
		const parsed = JSON.parse(raw) as Partial<StrategyConsentRecord>;
		if (typeof parsed.version !== "string" || typeof parsed.acceptedAt !== "string") {
			return null;
		}
		return { version: parsed.version, acceptedAt: parsed.acceptedAt };
	} catch {
		return null;
	}
}

/** Record the acceptance. Returns null when storage refused it, so no caller reports success. */
export function recordStrategyConsent(): StrategyConsentRecord | null {
	const record: StrategyConsentRecord = {
		version: STRATEGY_CONSENT_VERSION,
		acceptedAt: new Date().toISOString(),
	};
	try {
		window.localStorage.setItem(STRATEGY_CONSENT_KEY, JSON.stringify(record));
	} catch {
		return null;
	}
	return record;
}

export function consentStamp(record: StrategyConsentRecord): string {
	return `${record.acceptedAt.slice(0, 16).replace("T", " ")} UTC · v${record.version}`;
}
