# CONTRACT — ezCHAIN invariants

Normative. A change that violates one of these is rejected regardless of how good it looks.
Each invariant names its enforcement point and the incident/learning behind it.

---

## I1 — The ledger is the only accountant

Cash, position size, realized PnL and fees exist **only** as append-only
`ledger_entries` (signed decimal USD values, per account). Balances are `SUM(amount)` inside a
transaction. No cached scalar is authoritative. Position state and its ledger journal
commit atomically.

*Enforced by:* `packages/core-py/ledger` + property test `ledger_invariants`
(balance = sum, no negative unapproved accounts, every fill balances), repository layer
forbids direct balance updates. Money is written in integer minor units at 1e-8 USD with
no float and no balancing tolerance; the half-even boundary policy and its proofs live in
[`LEDGER.md`](LEDGER.md) and `tests/paper/test_ledger_hardening.py`.

*Why:* a balance kept as a scalar beside the rows drifts the moment a write is lost or
runs out of order, and a cached figure then disagrees with the ledger it is supposed to
summarise. Deriving every balance from the append-only rows leaves one number, with one
derivation, that cannot disagree with itself. Reconciling a position whose journal is
missing as if it were normal hides the drift instead of removing it; a mismatch must block
new intents and be written down as an explicit adjustment.

## I2 — Paper, testnet and live are one pipeline

An order is always `Intent → RiskDecision → Quote → Order → Fill → Journal`. The only
difference between modes is the `VenueAdapter` and the key custodian. Paper fills use the
same route and price envelope as live; no local constant-product fallback unless the
adapter explicitly reports `simulated_model` and the UI shows it.

*Enforced by:* execution contract tests that run every venue adapter twice (paper/live)
and assert identical intent/decision objects.

*Why:* two formulas for the same result, one for paper and one for real, are two things to
keep correct, and they drift: fees get counted twice or PnL is computed two ways. When paper
fills run through the same route, price envelope and accounting as live, a paper result is
evidence about the code path that will handle real money, not about a parallel model.

## I3 — Fail closed on money

No new risk when any required input is unknown: token safety, liquidity, quote freshness,
oracle age, route identity, risk-service health. "Unknown" is a distinct state from zero.
Every decision records the exact failing dimension.

*Enforced by:* `RiskDecision.reasons[]` is mandatory on reject; adapter contract requires
explicit `unknown` for missing data; tests assert no order on timeout/exception.

*Why:* a missing value turned into zero (`mcap_usd = 0`) is manufactured data: a token with
no liquidity reading looks illiquid instead of unmeasured, and a risk check scores fiction.
A gate and the scorer it guards must also read the same inputs, or a cold start deadlocks
on a check that can never pass. Refusing, and naming the exact failing dimension, keeps the
decision reconstructable.

## I4 — Keys live in one place

Only `services/executor` can decrypt key material. Keys never appear in the web bundle,
API responses, logs, traces, strategy plugins, fixtures or container env after boot. The
vault is envelope-encrypted; the master key comes from env/file/KMS and is never logged.
Every signature is audited (who, what, intent id, timestamp).

*Enforced by:* import-linter boundary (`executor` is the only vault consumer), secret scan
in CI, API schema has no key fields, executor redacts error payloads.

*Why:* a key that reaches a router, a checked-in JSON file, a `.env` or a repository blob is
already leaked: it lives in history, in backups and on every machine that cloned. One
consumer, an encrypted vault and an audit row per signature keep the material in one place
that can be locked, rotated and revoked.

## I5 — No strategy code in this repository

The platform ships zero strategies. A strategy is a versioned plugin package implementing
the SDK manifest and intent interface. Platform code never imports a hardcoded strategy;
the supervised worker imports only the entrypoint named by an installed manifest, and no
strategy module ships in this repository. Examples live in `ezchain-strategies` (separate
repo).

*Enforced by:* CI greps `services/`/`apps/` for the strategies directory and a dependency
rule; the SDK conformance suite loads a fixture plugin from outside the tree.

## I6 — Chains are capabilities, not branches

Core code branches on capability flags (`can_swap`, `has_mempool`, `finality_depth`,
`supports_gasless`, …), never on `chain_id`/name. A new chain is a new adapter package
plus a registry manifest, no core edit.

*Enforced by:* adapter contract suite + a lint rule that bans chain-name literals outside
`packages/adapters/`.

## I7 — Every number has one home

Every parameter (risk, fees, timeouts, thresholds, slippage caps) is a schema field with
one default, one owner and one docs entry. The UI reads from the API; adapters and
strategies receive values, never their own copies. Changing a default is a reviewed PR
with a changelog line.

*Enforced by:* config schema validation at boot; a test asserting no duplicate constant
names across modules; ADR for any default that can move money.

*Why:* a constant declared in several places is a default with several values, and the one
that wins is whichever module loads last. One schema field, one owner and one docs entry
make a changed default a reviewable diff instead of a search.

## I8 — Migrations are forward-only, never destructive

Schema changes are additive or explicitly migrating. No `wipe`, `clean_slate`,
`full_reset`, or `try: ALTER TABLE except: pass`. A fresh database must be creatable from
`main` in CI.

*Enforced by:* `tools/check-migrations.sh` upgrades a disposable Postgres database from
scratch and runs `alembic check`; `tools/ci.sh` calls it when
`EZCHAIN_TEST_DATABASE_URL` is set. A lint rejects destructive `upgrade()` bodies. The
baseline is `apps/api/alembic/versions/0001_baseline.py` and `0002_genesis_index.py` is
forward-only; `tests/api/test_migrations.py` scans every `upgrade()` body, and `/readyz`
returns 503 unless `alembic_version` equals the script head.

*Why:* a destructive migration is unrecoverable data loss on a live database, and a
`try: ALTER TABLE except: pass` turns a failed schema change into a silently half-applied
one. Replaying an additive history from scratch also proves that `main` can still create a
fresh database, which is the only way to know the history is complete.

## I9 — Replay or it didn't happen

Every rule that gates money must be computable from persisted inputs. Observations are
recorded before decisions; counterfactual outcomes are recorded for rejected candidates.
Market data has declared units and freshness; mixed-unit values are rejected, not coerced.

*Enforced by:* event schemas require `observed_at`, `source`, `units`; replay harness
reconstructs each decision from the event log and must match the recorded decision.

*Why:* a rule that cannot be replayed cannot be audited: a brake whose inputs were never
recorded is unmeasurable, and a missed rejection leaves no counterfactual to review. Mixing
units (lamports against token units) multiplies a number by 1000 and produces a plausible,
wrong price; declared units make that a refused value instead of a silent one.

## I10 — One position model, one tile

The API exposes a single `PositionView` (docs/WIREFRAME.md). PnL, equity, ladder and
freshness are computed once, server-side; clients format only. No page may recompute PnL.

*Enforced by:* OpenAPI schema is the only tile source; UI has no PnL arithmetic; a
contract test asserts all screens render from the same fixture.

*Why:* three implementations of the same tile drift in field names, rounding and
freshness, and a client that recomputes PnL disagrees with the server that books it. One
server-computed view means every screen shows the same number, and a display bug cannot
change what was recorded.

## I11 — Boring process, hard limits

One core deployable by default; services split only when a measured need exists (CPU,
failure domain, security boundary). Every process has a memory/CPU budget, a health
endpoint and a restart policy. Background loops have jitter, backoff and a kill switch.
No unbounded queues, no in-memory-only money state.

*Enforced by:* compose resource limits, load/soak tests in CI-nightly, a queue-depth
alert.

*Why:* a service split before a measured need multiplies the failure domains it was meant
to isolate, and a "microservice" that ships in one process is a boundary that exists only
in the diagram. One deployable with real import boundaries, plus resource budgets, health
endpoints and a kill switch on every loop, is what keeps an unbounded queue or in-memory
money state from becoming an outage.

## I12 — Claim only what was measured

Every performance claim in docs, PRs or UI names its harness, data population and time
window. Paper results are labelled PAPER. Backtests are labelled with fees, slippage and
fill model. No synthetic "demo" numbers in production surfaces.

*Enforced by:* PR template checkbox; docs lint for unlabelled returns; UI badge on every
metric card (`LIVE | PAPER | BACKTEST`).

*Why:* a number without its harness, population and window cannot be checked, and a demo
figure in a production surface reads as a real result. A fabricated return in a doc is the
same failure one step earlier.
