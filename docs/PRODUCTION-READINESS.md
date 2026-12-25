# PRODUCTION READINESS

Status: **alpha; the paper stack is usable and live execution is not enabled.** This is the
real-mode readiness rollup and the record of what was measured, not a forecast. The
Python rows were last measured on 2026-12-15 at `origin/main` `579f902f`; every cited
Python test file was re-run once in a single pytest call at that commit (575 passed,
2 skipped). The browser row (D4) was re-measured on 2026-12-16 at `d79102c2`, the
merge-train head, in fixture mode. A row whose cited test does not exist or fails is not
recorded as proven.

An item is **proven** only when a committed artifact (a test, or a document under
`docs/evidence/`) demonstrates it. Anything else is **owned** by an open task. A merged
task does not close an item by itself: this document records the artifact, not the board.
When a row is wrong, fix the row and the artifact together.
Raw commands and observed results: [docs/evidence/p0-production](evidence/p0-production/README.md).
Scope: paper and live modes. The code has a local signer process and one live venue (Solana
through Jupiter), and this release ships with live execution off, so neither is constructed.
There is no fiat rail or copy-trading in this release. Live stays off until the owner signs the gate record and enables it.

## 1. Real-mode rollup

The checklist is the A–H ladder the release is gated on. `owned` names the open GitHub
issue that produces the missing artifact; it is not a promise that the issue is scheduled.

| ID | Item | State | Evidence or owner |
|---|---|---|---|
| A1 | Fill, order and ledger group written in one transaction | proven | `tests/paper/test_transaction_boundary.py::test_a_failure_after_the_fill_write_commits_nothing` |
| A2 | Monotonic sequence makes replay deterministic | proven | `tests/paper/test_replay.py::test_replay_after_restart_preserves_balances_and_positions` |
| A3 | One PnL projector for account and strategy | proven | `tests/api/test_strategy_performance.py::test_account_and_strategy_agree_across_a_seeded_random_walk` |
| A4 | Reconciliation identity runs in CI | proven | `tests/paper/test_reconciliation.py` (corruption matrix), `tests/paper/test_property.py` (seeded walks) |
| A5 | Equity fails closed on an unknown or stale mark | proven | `tests/api/test_account_read.py::test_stale_mark_never_prices_any_read_surface`; `pnl.mark_index` takes the account read's freshness policy, and the performance surface passes it |
| A6 | Idempotency keys bound to the order payload | proven | `tests/paper/test_orders.py::test_idempotency_conflicts_on_payload_mismatch` |
| B1 | One pipeline from intent to journal against a fake venue | proven | `tests/executor/test_pipeline.py::test_a_fill_walks_every_stage_and_journals_the_receipt` |
| B2 | Venue contract suite with a full-size sell quote and simulation | owned | #602 — the recorded full-size sell contracts exist (`tests/adapters/test_kyberswap_contract.py::test_full_size_sell_contract`) and a simulation stage exists in the reference pipeline, built in #459 (closed), but no live transaction has run it end to end |
| B3 | Signed transaction bound to the approved intent | proven | `tests/executor/test_transaction_binding.py::test_a_changed_field_refuses_before_signing`, `::test_a_signer_that_skips_verification_cannot_disarm_the_binding` |
| B4 | Reduce-only exits cannot be blocked or capped | proven | `tests/paper/test_reduce_only.py::test_entry_gate_does_not_block_a_reduce_only_exit` |
| B5 | Duplicate intents produce one order and one fill | proven | `tests/paper/test_orders.py::test_idempotent_retry_returns_the_original_order`, `tests/paper/test_concurrency.py::test_concurrent_identical_replays_create_one_order_and_one_fill` |
| B6 | Fills booked from the venue receipt | owned | #602 — paper and live book through one pipeline from the venue's receipt (a paper receipt is its quote); no live receipt has been booked with real funds |
| C1 | No key material in the API, the web app or an agent | owned | #527 — the vault daemon owns signing and the API holds no key field, but the shipped custody flow is not complete |
| C2 | Signing known-answer test and cluster guard | proven | `tests/executor/test_vault_local.py::test_the_ed25519_primitive_matches_the_published_rfc8032_vector`, `::test_a_fixed_transaction_has_a_byte_exact_signature`, `::test_a_foreign_program_id_is_refused_before_the_signer_runs`; cluster mismatch refuses in `tests/executor/test_transaction_binding.py`, and a paper process refuses a mainnet endpoint |
| C3 | Key rotation and revocation without downtime | owned | #527 — rotation, revocation and an open-position rotation are implemented and tested in the executor (`tests/executor/test_rotation.py`), and authenticated API rotation routes with an audit history exist (`apps/api/src/ezchain_api/routers/vault.py`); #224, which built them, is closed; the whole custody flow is not recorded as proven here |
| C4 | Compromised-key runbook, rehearsed | proven | `docs/evidence/compromised-key-drill-2026-12-02.md` (drill from `tools/ops/compromised_key_drill.py`, measured time-to-kill under 60 s) |
| D1 | Execution mode derived on the server | proven | `tests/api/test_execution_mode.py`; `config.py` owns the mode and no order input schema accepts a mode field |
| D2 | A live intent without a paper-gate record is denied | owned | #32 — the paper gate is computed on read and no live intent is denied by it yet |
| D3 | Kill switch honoured by the executor | proven | `tests/paper/test_kill_switch.py::test_armed_switch_refuses_a_manual_buy_before_any_quote`, `::test_armed_switch_still_allows_a_reduce_only_exit`, `tests/executor/test_pipeline.py::test_the_kill_switch_is_read_on_every_intent` |
| D4 | No number rendered without mode and source age | proven | `apps/web/e2e/provenance.spec.ts` (all 27 menu routes, every provenance label, and the one shared label on each markets, positions and signals row); beside it, supporting evidence for mode and origin only, `apps/web/e2e/fixture-origin.spec.ts` (every numeric display on Home carries fixture mode and its fixture origin) |
| D5 | Live start refused without a gate record for this build | proven | `tests/api/test_execution_mode.py::test_boot_refuses_live_and_names_the_gate_record`, `::test_a_signed_gate_record_for_this_build_verifies`, `::test_a_gate_record_for_another_build_is_refused` |
| E1 | One MarketEvent contract with source, age and replay | proven | `tests/market/test_market_event.py`, `tests/ingest/test_replay.py`, `tests/api/test_market_read_provenance.py` |
| E2 | A stale source fails closed and alerts | proven | `tests/api/test_account_read.py::test_stale_mark_never_prices_any_read_surface`, `::test_provider_stale_transitions_reach_the_operator_feed`; `tests/paper/test_orders.py::test_a_stale_mark_refuses_to_price_a_buy_before_a_fill` |
| E3 | Fan-out bounded by a deadline and a circuit breaker | proven | `tests/api/test_market_monitor.py::test_all_chain_timeout_is_not_a_successful_empty_scan`, `::test_cancelled_scan_releases_the_half_open_permit`; `tests/adapters/test_quote_router.py`, `tests/adapters/test_circuit_breaker.py` |
| E4 | pump.fun firehose as a first-class read-only source | proven | `tests/ingest/test_firehose_optional_package.py`; the firehose contract and staleness gate |
| E5 | No future-dated observation can freeze a mark | proven | `tests/paper/test_market_snapshots.py::test_future_dated_first_observation_is_rejected_and_the_next_correct_one_wins` |
| F1 | Docker stack re-drilled at the current migration head | owned | #231 — the last full container drill is at `0003_paper_fill_order` (2026-10-22, `docs/evidence/p0-production/docker-up.md`); the daemon-free static phase was last re-run at `0041_alert_rules` (`docs/evidence/compose-drill/README.md`); the current head is `0051_live_order_id_length` |
| F2 | Backup and restore rehearsed, recovery measured | proven | `docs/evidence/release-gate/backup-restore-rehearsal.md` (Postgres 16, measured recovery, row-for-row ledger reproduction) |
| F3 | Logs carry request, intent, order, strategy and mode | proven | `tests/api/test_access_log_context.py` |
| F4 | Metrics cover orders, fills, rejects, latency and staleness | proven | `tests/api/test_observability.py`; `ezchain_http_request_duration_ms`, order/fill counters and `ezchain_source_freshness_seconds` with its budget |
| F5 | Per-user isolation decided and implemented | owned | #234 — ADR-0029 decides scoped keys and one workspace per user; no workspace or partition key is implemented |
| G1 | Operational endpoints authenticated or off the internet | proven | `tests/api/test_auth.py` |
| G2 | Unauthenticated reads rate-limited, quotes capped | proven | `tests/api/test_read_limits.py` |
| G3 | Every public claim reproducible or removed | owned | #471 — the audit must reach zero blocking findings at the release commit |
| G4 | Security policy with a contact and a window | proven | `SECURITY.md` |
| G5 | Dependencies pinned, audited and reproducible | proven | `docs/evidence/dependencies/pins.md` (the locks are pinned and hashed and the audit was run) and `docs/evidence/release-gate/reproducible-build.md` (two clean CLI builds are byte-identical) — proven for pins, the audit and the reproducible CLI build only; container and web reproducibility were not verified (§2, owned by #471) |
| H1 | Green on a clean clone | owned | #471 |
| H2 | Stress harness passes at the release commit | owned | #471 |
| H3 | Publication audit at zero on the release commit | owned | #471 |
| H4 | Two independent reviewers on every money-path PR | proven | `tools/check_reviews.py` refuses a money-path diff without one human approver plus a second human or one declared independent machine review on the exact head commit (ADR-0061; `tests/ops/test_reviews.py`); the second review is machine (ADR-0061), not a second human |

Measured result: **29 proven, 11 owned, 0 unowned.**

## 2. What is not verified, and who owns it

These are the gaps behind the rollup, plus the deployment limits that are not a checklist
item. Each is either owned by an open task or accepted with its evidence.

| Gap | State |
|---|---|
| Docker stack at the current migration head | owned by #231: the last full container drill is at `0003_paper_fill_order` (2026-10-22, `docs/evidence/p0-production/docker-up.md`); the daemon-free static phase was last re-run at `0041_alert_rules` (2026-12-07 addendum in `docs/evidence/compose-drill/README.md`) and starts no container; the current head is `0051_live_order_id_length`, so the container criteria (services healthy, paper buy through the edge, reconciliation, restart, backup) remain unexercised at this head |
| Per-user ledger isolation | owned by #234: scoped keys are shipped, but one instance is one paper workspace and there is no multi-tenant ledger partitioning; the deployment admin token remains a shared operator secret and must not be handed to agents |
| `/metrics` scrape behind the Docker edge | owned by #500: a loopback scrape answers without a credential and every other client requires `EZCHAIN_API_TOKEN` (`apps/api/src/ezchain_api/routers/system.py`); the Docker edge has not been re-drilled with a remote scrape |
| Live order path end to end (venue transaction, simulation stage, on-chain reconciliation) | owned by #473 and #898: the Solana path is built and switched off (`LIVE_EXECUTOR_SHIPPED` is `False` and the live caps default to zero, §3). It is tested against a scripted chain and was rehearsed on a local mainnet fork (`docs/evidence/live-rehearsal/fork-2026-12-23.md`); it has not run on a test network or on mainnet |
| EVM executable routes | owned by #602: #58 is closed because the EVM quote adapters exist; executing on EVM is not built — non-Solana paper fills are `paper_mark`, not executable venue routes |
| Container and web reproducibility | owned by #471: not verified — `docs/evidence/release-gate/reproducible-build.md` proves the CLI build only; no container image was built and compared, and the web bundle was not built twice and compared |
| macOS and Windows desktop builds | owned by #485, #438 and #628: the Linux AppImage is built and launched and the `.deb` is built but was not installed on the recording host; unsigned macOS arm64 packages were built on 2026-12-07 but their connection screen was never reached, because macOS shows a launch dialog first ([record](evidence/desktop/macos-gateway-client.md)); macOS x64 and Windows are not built; packaged builds use embedded SQLite, not Postgres |
| A full Playwright trade flow against a live API | the disposable PAPER-stack flow is proven and gated (#487, closed: `docs/evidence/release-gate/paper-trade.md`, `tools/paper-trade-check.sh` run by `tools/verify.sh --live`); running the default gate's Playwright suite against the production build (not `next dev`) was tracked in #679, now closed |
| A second human reviewing account for money-path PRs | owner decision: the gate accepts one declared machine review instead (ADR-0061); a second human account is still the withdrawal trigger when it exists |
| Market coverage: 22 of 25 chains returned pairs on 2026-10-22 | accepted limitation: the rest are `no_data`, never zero |
| Equity curve and wallet backend | accepted limitation: the API stores no equity snapshots. Home and Performance draw a series computed from the ledger, with every past point valued at current prices, so it is not a record of what the account was worth then; the wallet and security sections have no backend model in this branch and the pages say so |
| Timescale retention, market-event ingest and the replay harness | accepted limitation: planned for a later stage, not part of this stack; snapshot storage is current-state `market_snapshots`, not a tick history |
| Position-level attribution | accepted limitation: `/paper/attribution` is per token and strategy performance is per strategy; there is no position-level attribution when a paper position is shared by multiple strategies, and a selection that cannot be replayed as its own inventory reports `complete: false` rather than an invented position |

## 3. Keeping live mode off

Three independent facts keep real money off in this build, and all three must change
before an order can be live:

1. **The mode gate.** `apps/api/src/ezchain_api/mode.py` derives the mode on the server.
   `LIVE_EXECUTOR_SHIPPED` is `False`, so even `EZCHAIN_EXECUTION_MODE=live` is refused
   after the signed gate record verifies. The record is HMAC-SHA-256 over
   `schema_version`, `build_hash`, `build_fingerprint`, `checklist_version`, `approver`
   and `approved_at`, and is verified against `EZCHAIN_LIVE_GATE_RECORD` and
   `EZCHAIN_LIVE_GATE_KEY`. Only the owner signs it.
2. **The live budget.** `LiveSpendLimits` defaults to zero caps and no enabled chain, so a
   live intent is refused (`LIVE_CHAIN_NOT_ENABLED`, `LIVE_SPEND_NOT_CONFIGURED`) until
   an operator sets `live_max_order_minor`, `live_max_daily_notional_minor`,
   `live_max_daily_loss_minor` and `live_enabled_chains`. Shipping the feature enables
   nothing.
3. **The review gate.** `tools/check_reviews.py` classifies a diff by the paths it
   touches (`packages/core-py/`, `apps/api/alembic/`, `services/engine/`,
   `services/executor/`, `packages/adapters/`) and refuses it without two distinct
   approvers. One login is one approver, a bot is none, and an unreadable thread is a
   refusal. This is the two-reviewer rule for money-path changes, and it is enforced, not
   advisory.

The capped canary that would be the last step is defined in [CANARY.md](CANARY.md). It is
not active, and nothing in this release enables it. No live-mode enablement is proposed
before this rollup is complete on one commit.

## 4. Operator checklist

```bash
# 1. clean checkout and gate
bash tools/ci.sh

# 2. fresh-DB migration gate (disposable database)
createdb ezchain_test
EZCHAIN_TEST_DATABASE_URL=postgresql+psycopg://$USER@localhost:5432/ezchain_test \
  bash tools/check-migrations.sh

# 3. production-like API
cp .env.example .env
# set EZCHAIN_API_TOKEN (>=32 chars) and a non-default EZCHAIN_DATABASE_URL
EZCHAIN_AUTO_CREATE_SCHEMA=false .venv/bin/alembic -c apps/api/alembic.ini upgrade head
.venv/bin/uvicorn ezchain_api.main:app --host 127.0.0.1 --port 8000

# 4. web with server-side token
EZCHAIN_WEB_MODE=live EZCHAIN_API_URL=http://127.0.0.1:8000 \
EZCHAIN_API_TOKEN=<same token> EZCHAIN_PUBLIC_URL=http://localhost:3000 \
  pnpm --filter @ezchain/web dev

# 5. stress (auth enabled)
EZCHAIN_STRESS_API_TOKEN=<same token> \
  tools/stress/run.sh --mode smoke --duration 30 --chain base \
  --token 0x4200000000000000000000000000000000000006 --token-symbol WETH
```

Stop the `next dev` server before running `pnpm --filter @ezchain/web test`; the gate
refuses to share `apps/web/.next` with it.

The paper-stack record behind this checklist (2026-10-23: packaging, market eyes,
paper buy/sell, reconciliation, kill switch, auth, stress, observability, the native
desktop app) is in [docs/evidence/p0-production](evidence/p0-production/README.md). Its
counts and migration head have moved; the current gate is what #471 proves.

## 5. Release rule

Paper results are labelled `PAPER`. Do not promote this stack to live money until:

- every row in §1 is `proven` on one commit, and the rollup is recorded in the signed
  gate record's `checklist_version`;
- a venue adapter with a full-size sell quote and simulation passes its contract suite;
- the executor/vault boundary and a capped live pilot are implemented (ADR-0009/0011),
  with the canary in [CANARY.md](CANARY.md) activated only by the owner's explicit
  decision;
- per-user auth, audit identity and the live paper gate are enforced;
- a supervised Docker deploy, backup/restore drill and 24h soak have passed;
- the docs and `docs/CONTRACT.md` claims have been re-reviewed.

Until then, production readiness means **safe to run as a self-hosted paper
workstation**, not "safe to trade real funds".
