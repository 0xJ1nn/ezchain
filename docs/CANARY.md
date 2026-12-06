# Canary — capped pilot definition (not enabled)

Status: **document only. This release plan enables nothing.** A canary may be activated only by an explicit owner decision after every readiness item is measured on one commit and the readiness rollup shows no unowned gap.

Depends on: #472 (measured readiness rollup), #473 (owner gate). This document does not satisfy those dependencies.

## Hard caps (must hold for the entire pilot)

- Mode: live, single owner/operator only. No third-party funds, no copy-trading, no fiat rail.
- Capital cap: owner-set maximum notional (USD) committed before start; recorded in the activation record. Default proposal: no more than the owner can lose entirely without affecting operations.
- Chain scope: only chains with a verified live gate record for this build and a passing venue contract suite at the activation commit.
- Order caps: per-order max notional, per-day max notional, max open orders, max slippage (bps) — all set in config and enforced by risk before submission. No market order without an explicit size cap.
- Loss cap: daily realized-loss limit triggers kill switch (operator action halts new orders; reduce-only exits remain possible per the safety contract).
- Time cap: fixed pilot window (calendar dates) decided by the owner; automatic end at window close unless the owner extends with a new measured record.

## Scope

- In scope: paper-parity live order path for the named chain(s), signed gate record, operator present, local/self-hosted deployment only.
- Out of scope: hosted multi-tenant, unattended operation, new chains/venues not in the gate record, strategy changes during the window, key custody changes, fiat, leverage/derivatives beyond what the gate measured.

## Required evidence before activation (all at one commit)

- #471 release gate green on a clean clone (suite, stress, publication audit) with committed output.
- #472 readiness rollup complete: every row is a committed artifact or an explicitly waived-by-owner item (no silent waivers).
- #500 topology exit criteria recorded for the chosen topology, with no unproven blocking criterion.
- #487 real paper trade gate passed against a disposable paper stack.
- Backup/restore rehearsal at current migration head with measured recovery time (#232 evidence current).
- Signed gate record for the build (`LIVE_EXECUTOR_SHIPPED` remains false until the owner flips it by the documented process; this doc does not flip it).
- On-chain reconciliation drill passing for the chosen chain/venue.

## Abort conditions (any one triggers immediate stop)

- Any reconciliation drift, unknown balance, or missing fill confirmation (fail closed).
- Kill switch armed (manual or automatic loss cap).
- Any order rejected for an unknown reason code or any unclassified executor error.
- Key compromise suspicion, device loss, or signing anomaly.
- Venue/API outage causing unknown order state that cannot be reconciled within the operator's window.
- Any measured invariant from the readiness rollup failing on the release candidate.
- Owner decision to stop (no reason required).

## Abort procedure

1. Arm kill switch (blocks new orders; exits remain possible per contract).
2. Cancel open orders where venue supports it; record outcome.
3. Reconcile positions and ledger against venue/on-chain state.
4. Capture evidence bundle (logs, reconciliation report, ledger digest, order/fill ids).
5. Record abort reason and timestamp in the evidence directory.
6. Do not resume without a new measured gate record.

## What this document does not do

- It does not enable live trading.
- It does not set config values.
- It does not schedule a pilot.
- It does not waive any unverified criterion.
