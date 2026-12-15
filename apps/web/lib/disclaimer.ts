// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Canonical disclaimer and consent text.
 *
 * Keep this file as the single source for in-app risk notices and consent copy.
 * docs/DISCLAIMER.md and the README disclaimer section must stay aligned with it.
 */

export const DISCLAIMER_SUMMARY =
  "Live is a first-class mode, off by default, and enabled only by a signed gate record for this build. The live executor is shipped inert in this release, so live trading is not enabled. ezCHAIN is not financial advice, and trading digital assets can result in loss.";

export const RISK_NOTICE =
  "Integrity checks refuse unsafe actions. Choice checks warn you at the point of action; you may proceed past a warning with the normal 650 ms hold. Limits you set as hard stay hard, and an agent or plugin is never allowed past a limit.";

export const STRATEGY_CONSENT =
  "I understand this strategy can place orders within my limits. Choice warnings require a 650 ms hold, not a block. An agent or plugin is never allowed past a limit.";

export const BYPASS_CONSENT =
  "I understand Bypass mode can place orders without asking me first. Integrity checks still refuse unsafe actions, and agent or plugin limits still apply.";

// Bump when the strategy first-use wording changes: a stored consent names the version
// it accepted, and an older version asks again.
export const STRATEGY_CONSENT_VERSION = "2026-12-07";

export const STRATEGY_FIRST_USE_CONSENT =
  "You run this at your own risk. Test on paper first. ezCHAIN puts no limit on what a strategy may try; your risk limits still apply.";
