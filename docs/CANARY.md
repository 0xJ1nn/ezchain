# CANARY — the capped live pilot

Status: **not active.** Nothing in this release enables it. `LIVE_EXECUTOR_SHIPPED` is
`False`, no live gate record is signed, and the live budget defaults to zero caps and no
enabled chain. This document defines the pilot; it runs nothing.

A canary is the **last step of readiness, not a milestone on a calendar**. It starts only
after every item in [PRODUCTION-READINESS.md](PRODUCTION-READINESS.md) is proven on one
commit, and only on the owner's explicit decision. It is a pilot of a self-hosted build
with the owner's own funds; it is never other people's money.

## 1. Preconditions (all required, on one commit)

1. **The rollup is complete.** Every A–H item in
   [PRODUCTION-READINESS.md](PRODUCTION-READINESS.md) is `proven` at one commit, recorded
   in this canary record with its short SHA.
2. **Two independent approvals.** The money-path change that prepares the canary has two
   distinct approvers, as `tools/check_reviews.py` requires. One login is one approver;
   the author is not a reviewer.
3. **A signed gate record.** The owner signs a schema-2 record with
   `build_hash` = the exact build, `build_fingerprint` = the digest
   `mode.py` computes, `checklist_version` = the canary record's version (for example
   `canary-<short sha>`), `approver` = the owner, `approved_at`, and the HMAC-SHA-256
   `signature` over those fields. `verify_live_gate` checks it against
   `EZCHAIN_LIVE_GATE_RECORD` and `EZCHAIN_LIVE_GATE_KEY`. No agent creates, signs or
   stores this record.
4. **The budget is set deliberately.** `live_max_order_minor`,
   `live_max_daily_notional_minor`, `live_max_daily_loss_minor` and
   `live_enabled_chains` are set for the stage and recorded below. Their default of zero
   refuses every live order.
5. **The controls are live.** Kill switch reachable and tested, `/metrics` scraped,
   alerts delivered, the outbox reconciler running with its durable log, and a backup at
   the canary commit.
6. **Reconciliation is green before the first order**, and the canary book is the live
   book, never mixed with paper (`book` on the ledger, per #461).

The owner is the only one who can do 2–4, and an agent never does. Flipping
`LIVE_EXECUTOR_SHIPPED` in `apps/api/src/ezchain_api/mode.py` is itself a money-path change
and waits for the owner.

## 2. Hard caps

The canary record states the value of each setting; the code refuses anything above it.
The caps are the operator's numbers, so a canary with no recorded number does not start.

| Cap | Setting | Canary rule |
|---|---|---|
| Per order | `live_max_order_minor` | Non-zero, and the smallest size that still exercises build, simulate, sign, submit, confirm, fill and journal. Never more than 1% of the canary wallet's funded balance. |
| Daily notional | `live_max_daily_notional_minor` | Non-zero and at most four times the per-order cap. Reaching it stops new risk for the day. |
| Daily loss | `live_max_daily_loss_minor` | Non-zero and at most the per-order cap, so one full loss ends the day. |
| Enabled chains | `live_enabled_chains` | Exactly one chain in stage 0. A second chain only after a clean stage on the first. |
| Strategy gates | `live_strategy_gate_versions` | Empty in stage 0. A strategy later, one exact version per id. |
| Wallet | deployment choice | One wallet per stage, the owner's own, imported by its owner. No third-party funds. |
| Open risk | trade policy | One open position per token; no automation without a session-key scope. |

A reduce-only exit is never blocked by the spend caps: the daily budgets gate new risk
only. A cap is never raised during a trading day; a change is a new owner decision recorded
in this canary record.

## 3. Scope, in stages

Each stage is promoted only on the owner's review of the previous one's record. A stage
that aborts is not skipped.

- **Stage 0 — manual, one chain.** The owner places buys and full exits through the
  user-signed flow on one chain, with one wallet and no strategy.
- **Stage 1 — every enabled chain, one at a time.** Each chain gets its own clean stage;
  a chain with no clean record keeps live disabled (`LIVE_CHAIN_NOT_ENABLED`).
- **Stage 2 — one strategy.** One strategy with a passing paper-gate record, admitted by
  its exact version in `live_strategy_gate_versions`, within the same caps.
- **Stage 3 — unattended orders.** A session key with its chain, token allow-list,
  per-trade and per-day caps and expiry; only within that scope.

Never in the canary: third-party or hosted funds, multiple users, withdrawals, unlimited
approvals, or a live number without its mode.

## 4. Abort conditions

Any one of these aborts the canary. There is no threshold to debate and no second opinion
needed:

1. Reconciliation is not `ok`, or a balance drifts from the ledger.
2. An order is stuck: `TIMEOUT`, an open outbox claim past the submit timeout, or an
   unconfirmed transaction.
3. A receipt does not echo the signed payload's digest (`TRANSACTION_DIGEST_MISMATCH`), or
   a fill cannot be booked.
4. The kill switch is armed unexpectedly or cannot be read.
5. A live-spend refusal that is not a cap working as designed: `LIVE_SPEND_UNKNOWN`, or
   `LIVE_SPEND_NOT_CONFIGURED` after the budget was recorded.
6. The vault refuses (`VAULT_*`), the signer's fingerprint is not the handle's, or the
   keychain is unavailable.
7. A number appears without its mode, or a paper number is mixed with a live one.
8. The API, web or executor restarts with an open order.
9. Any secret appears in a log, a response or a file.

**Abort action:** arm the global kill switch, set the mode back to `paper` and restart,
reconcile, keep the logs and the outbox, write the abort record (time, reason code, order
ids, balances, reconciliation report) and tell the owner. Never resend an aborted order
blindly; a retry is a new intent.

## 5. Required evidence

Before the first order: the completed rollup at its commit, the signed gate record's
fingerprint, the caps and enabled chains, the kill-switch test, the backup, and a green
reconciliation.

For every order: intent id, order id, approval digest, signed payload digest, venue
receipt, fill, journal group and the reconciliation after it. For every stage: the list of
orders, any abort, the caps in force, and the owner's promote/stop decision.

The canary record is a committed document under `docs/evidence/` with the commands and
their output, like every other readiness artifact. A canary that is not recorded did not
happen.

## 6. Exit

- **Pass:** every order reconciled, no abort, no cap breached, and the owner records the
  pass. Live then stays on only if the owner chooses; it is never left on by default.
- **Fail:** any abort. The build returns to paper, the cause is fixed with a test, and the
  next canary is a new record with a new gate record.
- **Expansion:** a wider cap, another chain or a strategy is a new stage, never an
  informal edit, and each needs the owner's recorded decision.

## 7. What this document does not do

It adds no code, setting, schedule or default. The caps stay zero, the gate stays required,
`LIVE_EXECUTOR_SHIPPED` stays `False`, and no date is promised. It is the written gate that
a later owner decision activates, not an activation.
