# Disclaimer

ezCHAIN is open-source trading software. It is provided as is, without any warranty,
and you are responsible for how you run it and for every decision you make with it.

**Read this before you rely on it.**

- Use it at your own risk.
- It comes with no warranty: see sections 15 and 16 of the [AGPL](LICENSE).
- The software can have bugs.
- Your decisions and your losses are your own.
- Nothing here is financial advice.
- Test on paper first.

> **Review status.** This wording awaits the maintainer's reading and a lawyer's check
> before real-money mode. The marker is kept with the canonical text below; it is not
> removed while live trading can still be switched on.

## Status and modes

Paper and live are two first-class modes of one pipeline. Live is off by default, and
switching it on is the owner's gate: a signed gate record for this build, then an
explicit enable. The live executor is shipped inert in this release
(`LIVE_EXECUTOR_SHIPPED = False`), so no live order is executed. Paper fills are
simulated from live market data; they are not executed trades and they do not predict
real results.

## No advice

Nothing in ezCHAIN, its documentation, its agent output, or any strategy or plugin is
financial, investment, legal, or tax advice. Market data, signals, scores, and risk
warnings are informational and may be wrong, stale, or incomplete.

## Risk

Trading digital assets can result in partial or total loss. You are responsible for your
keys, wallets, exchange accounts, configuration, limits, and compliance with the laws
that apply to you. The project does not hold, control, or recover your keys or funds.

## Safety controls

Integrity checks (unknown or stale data, missing quotes, bad signatures, kill switch,
and similar failures) refuse an action. Choice checks (size, concentration, slippage,
fee, risk tags, missing stop, and loss limits) warn you at the point of action; you may
proceed past a warning with the normal 650 ms hold. Limits you set as hard stay hard,
and an agent or plugin is never allowed past a limit.

## Canonical app notices

The app renders the notices below from this document. `tools/build-disclaimer.mjs`
turns the block into `apps/web/lib/disclaimer.ts`; edit the document, run the
generator, and let `tools/check-docs.py` fail if the two drift.

<!-- canonical-notices:start -->
Each `###` heading names one export. Lines starting with `-` are a list; every other
heading is one string, with wrapped lines joined by a space.

### DISCLAIMER_VERSION
2026-12-15

### DISCLAIMER_SUMMARY
Live is a first-class mode, off by default, and enabled only by a signed gate record
for this build. The live executor is shipped inert in this release, so live trading is
not enabled. ezCHAIN is not financial advice, and trading digital assets can result in
loss.

### RISK_INTRO
ezCHAIN is free software for paper and, later, real trading. Read this before you
rely on it.

### RISK_NOTICE_POINTS
- Use it at your own risk.
- It comes with no warranty (AGPL-3.0, sections 15 and 16).
- The software can have bugs.
- Your decisions and your losses are your own.
- Nothing here is financial advice.
- Test on paper first.

### FIRST_RUN_INTRO
ezCHAIN starts in PAPER. Nothing is sent to a venue and no keys exist.

### FIRST_RUN_POINTS
- Use it at your own risk; it comes with no warranty.
- The software can have bugs.
- Your decisions and losses are your own. Not financial advice.
- Test on paper first.

### STRATEGY_CONSENT
You run this at your own risk. Test on paper first. A strategy can place orders within
your limits; choice warnings need the normal 650 ms hold, and an agent or plugin is
never allowed past a limit.

### BYPASS_CONSENT
I understand Bypass mode can place orders without asking me first. Integrity checks
still refuse unsafe actions, and agent or plugin limits still apply.

### REVIEW_MARKER
This wording awaits the maintainer's reading and a lawyer's check before real-money mode.

### STRATEGY_CONSENT_VERSION
2026-12-07

### STRATEGY_FIRST_USE_CONSENT
You run this at your own risk. Test on paper first. ezCHAIN puts no limit on what a
strategy may try; your risk limits still apply.
<!-- canonical-notices:end -->
