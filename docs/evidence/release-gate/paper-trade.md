# Paper-trade release check (issue #487)

Scope: the real paper-trade browser flow against a disposable PAPER stack - an embedded
SQLite database in a temp directory, the API, and the web app in live mode served from
the production build. No keys, no signing, no live money, no hosted automation.

## Command

```bash
bash tools/paper-trade-check.sh
```

`tools/verify.sh --live` runs it as step 3/4, so a release candidate cannot pass without
it. The script starts the API itself, builds the web app, runs
`apps/web/e2e/live-paper.spec.ts` through `playwright.live.config.ts`, and stops the API
and removes the temp database whatever the spec's exit status. The deployment token is
generated per run and never printed.

## Observed result (2026-12-08, origin/main a9ee113a plus this change)

```
paper-trade-check: starting a disposable PAPER API on 127.0.0.1:49354 (SQLite in ...)
paper-trade-check: building the web app
 ✓ Compiled successfully in 4.9s
 ✓ Generating static pages (15/15)
paper-trade-check: running the live-paper spec (web on 127.0.0.1:49355)
  ✓  1 e2e/live-paper.spec.ts:28:5 › every navigation route is a real surface (6.7s)
  ✓  2 e2e/live-paper.spec.ts:52:5 › live markets and token page render real data (5.9s)
  ✓  3 e2e/live-paper.spec.ts:66:5 › paper buy and sell complete through the UI (2.9s)
  ✓  4 e2e/live-paper.spec.ts:106:5 › live graph catalogue and builder load from the API (310ms)
  4 passed (19.3s)
paper-trade-check: PASS
```

Run through the heavy queue: `ezchain-heavyq run --name "w7 487 paper trade 12" -- bash
tools/paper-trade-check.sh` (41 s wall including the web build).

## What this proves

- Every menu route is a real surface, and the explicit menu list fails when a page is
  removed.
- The Base WETH token page renders from the API in live web mode with no web fixture
  banner, and the paper ticket previews and fills a buy.
- The position is server-derived and appears on Portfolio without the UI recomputing it.
- `/api/v1/paper/reconciliation` reports `ok: true` after the buy.
- A sell of half the position fills through the same ticket, and reconciliation
  reports `ok: true` after the sell as well.

Market reads use the API's fixture source so the check needs no network; the order path
is the real API, ledger and paper venue. The token-page assertion therefore proves the
web renders API data in live web mode with no web fixture banner, not that real-network
market data renders.

## Known gap

None for the sell-side assertion: the order/fill notional mismatch that kept
reconciliation false after a sell was fixed in #860 (a filled order records the
executed notional), and the check asserts reconciliation after the sell again.
