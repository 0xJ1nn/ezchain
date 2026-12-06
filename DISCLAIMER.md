# Disclaimer

ezCHAIN is open-source trading software. It is provided as is, without any warranty,
and you are responsible for how you run it and for every decision you make with it.

## Status and modes

Live is a first-class mode, off by default, and enabled only by a signed gate record for
this build. The live executor is shipped inert in this release
(`LIVE_EXECUTOR_SHIPPED = False`), so live trading is not enabled. Paper fills are
simulated from live market data; they are not executed trades and they do not predict real
results.

## No advice

Nothing in ezCHAIN, its documentation, its agent output, or any strategy or plugin is
financial, investment, legal, or tax advice. Market data, signals, scores, and risk
warnings are informational and may be wrong, stale, or incomplete.

## Risk

Trading digital assets can result in partial or total loss. You are responsible for your
keys, wallets, exchange accounts, configuration, limits, and compliance with the laws that
apply to you. The project does not hold, control, or recover your keys or funds.

## Safety controls

Integrity checks (unknown or stale data, missing quotes, bad signatures, kill switch, and
similar failures) refuse an action. Choice checks (size, concentration, slippage, fee,
risk tags, missing stop, and loss limits) warn you at the point of action; you may proceed
past a warning with the normal 650 ms hold. Limits you set as hard stay hard, and an agent
or plugin is never allowed past a limit.


## Canonical app notice text

The app reads these strings from `apps/web/lib/disclaimer.ts`. Keep this document and that file aligned.

**Summary.** Live is a first-class mode, off by default, and enabled only by a signed gate record for this build. The live executor is shipped inert in this release, so live trading is not enabled. ezCHAIN is not financial advice, and trading digital assets can result in loss.

**Risk notice.** Integrity checks refuse unsafe actions. Choice checks warn you at the point of action; you may proceed past a warning with the normal 650 ms hold. Limits you set as hard stay hard, and an agent or plugin is never allowed past a limit.

**Strategy consent.** I understand this strategy can place orders within my limits. Choice warnings require a 650 ms hold, not a block. An agent or plugin is never allowed past a limit.

**Bypass consent.** I understand Bypass mode can place orders without asking me first. Integrity checks still refuse unsafe actions, and agent or plugin limits still apply.
