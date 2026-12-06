# Live paper trade gate evidence — 2026-12-06

Measured on commit `562cc8d284ab06a24ff13629106c44f87511aac7`.

## Existing wiring (verified by reading)

- `apps/web/e2e/live-paper.spec.ts` exists and exercises: navigation routes, live markets/token render (no fixture markers), and a paper buy + sell through the UI with position/reconciliation checks.
- `apps/web/playwright.live.config.ts` runs that spec against `EZCHAIN_WEB_MODE=live` with a real `EZCHAIN_API_URL`.
- `apps/web/package.json` exposes `test:live` = `playwright test --config playwright.live.config.ts`.
- `tools/verify.sh --live` runs the stress harness against a running PAPER API and then runs `pnpm --filter @ezchain/web test:live`. It refuses to claim a live pass if the spec/config/script are missing.

## Required local check (command)

```bash
# Start a disposable PAPER stack (API + DB), then:
bash tools/verify.sh --live
# or directly:
EZCHAIN_API_URL=http://127.0.0.1:8000 EZCHAIN_WEB_MODE=live pnpm --filter @ezchain/web test:live
```

## Not verified

The live-paper spec was **not run** in this session. No disposable PAPER stack was started on this host (no Docker daemon; no local API+DB stack prepared). The acceptance criterion "the gate fails when a paper order cannot preview, fill, appear in positions or reconcile" is supported by the spec's assertions but has **not been demonstrated by a passing run at this commit**.

## Honest outcome

#487 is **not closed by this record**. The wiring exists; the required run against a disposable paper stack remains unverified.

