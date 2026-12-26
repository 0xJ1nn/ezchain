# DECISIONS — ADR log

Format: context → options → decision → consequences. Superseded ADRs keep their entry and
gain a `Superseded by` line.

---

## ADR-0001 — Modular monolith plus an isolated executor

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** a service boundary drawn on a diagram but not in the process is fiction: it
isolates nothing while costing the deploy complexity of the split. A monolith iterates
fast but, without enforced module boundaries, couples everything and is unsafe under
concurrency. ezCHAIN needs both iteration speed and a real security boundary.

**Options:** (a) microservices per domain, (b) one monolith, (c) modular monolith with
separately deployed executor and ingest.

**Decision:** (c). One `core` deployable contains api + engine with enforced package
boundaries; `executor` (keys) and `ingest` (I/O) are separate processes. Splitting further
requires a measured need and an ADR.

**Consequences:** simpler deploys, one DB, real key isolation. Domain boundaries must be
enforced by import-linter, not convention. Scaling is coarse until a split is justified.

---

## ADR-0002 — Postgres source of truth, transactional outbox, NATS

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** a datastore listed in the stack but used by no code is decoration that still
has to be run, backed up and secured. Using the primary database as an event bus couples
consumers to its tables, while an embedded SQLite file under write contention returns
"database is locked" and can grow a multi-GB WAL.

**Options:** (a) Postgres-only with polling, (b) Kafka, (c) NATS JetStream + outbox,
(d) Redis Streams.

**Decision:** Postgres for state, an outbox table written in the same transaction, a relay
to NATS JetStream for fan-out, Redis only for cache/rate limits.

**Consequences:** no lost events, replayable consumers, one durable store. Operationally
one more service; NATS is not a system of record.

---

## ADR-0003 — Append-only ledger, derived balances

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** a balance cached beside the ledger drifts as soon as one write is lost or runs
out of order, and accepting a mismatched position as normal removes the only signal that it
drifted. When several screens compute PnL their own way, they disagree about the same
money.

**Decision:** append-only double-entry `ledger_entries`; balances and position sizes are
projections; fills and journal commit atomically; chain reconciliation writes an explicit
adjustment entry and blocks new intents.

**Consequences:** auditability and one PnL formula. Slightly more write amplification and
a projector to maintain; property tests are mandatory.

---

## ADR-0004 — Intent-based SDK, no strategies in-tree

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** when strategies compile into the engine, research code and runtime code share
one process, every lane is a path through the platform's own code, and strategies become
the source of most change and most risk.

**Decision:** strategies are external plugins returning intents; the platform owns risk,
sizing, quoting and execution. No strategy code in the repo. Mandatory paper gate before
live.

**Consequences:** the platform can be stable while strategies iterate. The SDK becomes a
public compatibility surface; sandboxing is required.

---

## ADR-0005 — Capability-based chain adapters

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** all four bots were Solana-only with chain logic spread across the engine.
"All chains" cannot mean a chain-name switch.

**Decision:** `ChainAdapter` + `Capabilities`; core branches only on capabilities; a chain
is a package plus a registry row; a shared contract suite gates every adapter.

**Consequences:** slow first adapter, cheap subsequent ones. Some chains need capability
extensions (rent, object model) — those change the interface by ADR, not by conditionals.

---

## ADR-0006 — One execution pipeline including paper

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** two formulas for the same result, one for paper and one for real, drift: fees
are counted twice or PnL is computed two ways. A paper mirror that runs the same route and
accounting as live is what makes its measurements credible.

**Decision:** `Intent → RiskDecision → Quote → Order → Fill → Journal` for every mode;
only the venue adapter and custodian differ. Paper rejects when a live quote would reject.

**Consequences:** honest paper results, one test surface. Paper throughput is limited by
real quote latency; that is intentional.

---

## ADR-0007 — Forward-only, non-destructive migrations

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** a destructive "clean_slate" migration is unrecoverable data loss, a silent
`ALTER TABLE` in `try/except` leaves a half-applied schema, and a history that needs an
out-of-repo shim to build a fresh database is not reproducible.

**Decision:** Alembic, forward-only, CI creates a DB from scratch on every PR. Data resets
are operator actions, audited. Wipe patterns fail the migration lint.

**Consequences:** schema history is reproducible and safe. Test data cleanup must use
scoped fixtures, not truncation of production tables.

---

## ADR-0008 — Wireframe first, tokens downstream

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** 22 visual mockups that ship one screen document no decisions; a wireframe
that is only a skin proves nothing. Structure, not visual style, determines whether a
screen is usable.

**Decision:** the grayscale wireframe is the structural source of truth; visual design is
a downstream pass driven by `design/BRIEF.md`; deviations are recorded.

**Consequences:** design can start before implementation and without re-litigating layout.
Two artifacts to keep in sync; the manifest + link checker enforce it.

---

## ADR-0009 — Paper gate before live

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** strategies traded without validation publish negative-EV results only after
weeks of live-like paper, when the evidence already existed. No platform enforced a gate.

**Decision:** ≥14 days, ≥100 intents, ≥20 fills, no invariant breach, same-window backtest
with declared costs, owner approval. Gate result is stored per strategy version and shown.

**Consequences:** slower promotion, far fewer incidents. A profitability promise is still
not made; the gate is about process and safety.

---

## ADR-0010 — License split: AGPL app, Apache SDK

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** ezcore is GPL-3.0; klikey has no license. A hosted trading app should keep
improvements open, while strategy authors need a permissive SDK.

**Decision:** app and adapters AGPL-3.0-or-later; `packages/sdk-py` and docs Apache-2.0;
trademarks separate (`TRADEMARKS.md`).

**Consequences:** network-use copyleft for the platform; strategies can be proprietary.
Contributors grant inbound=outbound + relicensing in CONTRIBUTING.

---

## ADR-0011 — Money as integers, decimals at the boundary

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** mixed units produce phantom prices (a lamport value read as a token amount is
1000× off), and a float used for money loses exactness at the first addition.

**Decision:** `Money` = integer minor units; `TokenAmount` = raw integer + decimals;
`Price` = Decimal with declared quote; events declare units; adapters quantize with a
recorded reason.

**Consequences:** exact accounting. More type ceremony; serialization must keep raw
strings, not JSON numbers.

---

## ADR-0012 — One view model for positions

**Date:** 2026-10-20 · **Status:** Accepted

**Context:** three tile implementations with different math; economic vs cash return
confusion; per-page recomputation.

**Decision:** server exposes `PositionView`; clients format only; tile spec in
`docs/WIREFRAME.md` is normative; no PnL arithmetic in the UI.

**Consequences:** consistency and testability. Any new field requires an API + tile +
docs change in one PR.

---

## ADR-0013 — M1 web UI uses CSS custom properties, not Tailwind

**Date:** 2026-10-22 · **Status:** Accepted

**Context:** `docs/ARCHITECTURE.md` named Tailwind and TanStack Query for `apps/web`.
The M1 scaffold has no API to query, and the wireframe already ships a complete CSS
vocabulary. Adding Tailwind now would create two styling systems and a second set of
defaults before the visual pass.

**Decision:** `apps/web` uses Next.js 15 App Router, TypeScript, CSS custom properties
generated from `design/tokens.json`, and plain global CSS derived from the wireframe.
TanStack Query is deferred until `apps/api` exists. Tailwind may be adopted by a later
ADR if the visual pass needs it; it is not a dependency today.

**Consequences:** one styling source of truth, a small dependency surface, and a
build that works offline. Revisit when the API and data-fetching layer land; do not add
a second styling system silently.

---

## ADR-0014 — "Verified" means an adapter contract suite passed, not a plan

**Date:** 2026-10-22 · **Status:** Proposed (pending maintainer review, #39)

**Context:** `docs/CHAINS.md` listed six chains as T1 (live-mainnet verified) and fourteen
more as T2/T3 while no adapter package, ingest service or executor existed. The M1 audit
found zero implemented chains and zero network calls in the web app. The matrix was a
target written as a status.

**Options:** (a) keep the matrix as a target and trust readers to know it, (b) delete the
matrix until adapters exist, (c) keep it but add an explicit verified-today state.

**Decision:** (c). `docs/CHAINS.md` is a **target** support matrix with a
`Verified today` column; every row starts at `—`. A tier may only be promoted when the
adapter's contract suite passes against live mainnet and recorded fixtures (§5).
`docs/PRODUCT.md` labels its scope table as a target, not shipped.

**Consequences:** the docs no longer claim capabilities the code lacks. Adapter PRs must
carry the contract-suite evidence that changes the matrix; a docs-only promotion is
rejected.

---

## ADR-0015 — Jupiter first, paper-first, one execution path

**Date:** 2026-10-22 · **Status:** Proposed (pending maintainer review, #39)

**Context:** Solana is the declared first-class chain and Jupiter routes across Raydium
and PumpSwap. Building three AMM integrations before the pipeline exists would multiply
surface area before the first order is proven.

**Options:** (a) direct Raydium/PumpSwap pool adapters first, (b) Jupiter aggregator
first, (c) all venues in parallel.

**Decision:** (b). `venue_jupiter` implements `quote`, `build_swap`, `simulate`, `submit`
and `status`. A buy quote is rejected unless a full-size sell quote exists. Paper mode
uses the same adapter with a simulated broadcaster. Live trading follows a capped pilot
after the paper gate. Direct AMM adapters are later work.

**Consequences:** one adapter exercises the venue contract and the `NO_SELL_ROUTE` path.
Aggregator availability, rate limits, route manipulation and quote staleness become
money-path risks and must fail closed. No third-party execution API sits in the money
path.

---

## ADR-0016 — No browser key entry; watch-only by default

**Date:** 2026-10-22 · **Status:** Proposed (pending maintainer review, #39)

**Context:** the onboarding and wallet wireframes disagreed: one refused seed phrases and
private keys, the other allowed importing an existing key from Security → Vault. No key
handling exists yet, so the contradiction can be fixed before code.

**Options:** (a) browser key entry with client-side encryption, (b) executor-local
creation/import only, (c) watch-only only, no hot wallet.

**Decision:** (b). The web UI accepts public addresses and xpubs for watch-only wallets.
Hot-wallet creation/import happens through an executor-local CLI or OS-keystore-backed
flow; key material never enters the browser, API responses, fixtures, logs or traces.
The executor is the only key holder (CONTRACT I4). Compose must not pass the vault key to
`web`, `ingest` or `engine`.

**Consequences:** safer custody and a smaller web attack surface. Onboarding needs a
local step; hosted/remote setups need a documented operator flow. Hardware wallets remain
the preferred live signer.

---

## ADR-0017 — pump.fun data comes from the chain, not a frontend API

**Date:** 2026-10-22 · **Status:** Proposed (pending spike #35)

**Context:** near-native pump.fun trading needs sub-second launch, trade and graduation
events. Options include Yellowstone/Geyser gRPC, PumpPortal WebSocket, pump.fun frontend
APIs, raw shreds and Jito ShredStream. The product is explicitly "not a high-frequency
colo stack" (`docs/PRODUCT.md`).

**Options:** (a) Geyser gRPC decoding the pump.fun and PumpSwap programs, (b) PumpPortal
WebSocket, (c) pump.fun frontend API scraping, (d) raw shreds.

**Decision:** (a) is the primary candidate: replayable, ToS-clean, and compatible with
the existing Helius/Triton posture. (b) is a fallback for `subscribeNewToken` and
`subscribeMigration` as **discovery hints only**, cross-checked against gRPC; never for
marks, fills or execution. (c) is rejected on ToS grounds. (d) is rejected as
inconsistent with the stated product positioning and cost. Jito ShredStream is treated
as discontinued per vendor documentation (2026-09-05). Live pump.fun trading is a later
milestone gated on a venue adapter, positive safety evidence and ADR-0009.

**Consequences:** ingest cost and decoding work land in M2; execution stays on the
`VenueAdapter` path. The spike in #35 must return measured numbers before this ADR moves
to Accepted.

---

## ADR-0018 — Watchlists are first-class, not copy-trading

**Date:** 2026-10-22 · **Status:** Proposed (pending maintainer review, #39)

**Context:** the wireframe shows watchlist toggles and counts, but there is no domain
entity or API. "Watch to buy" was requested as a product behaviour. Copy-trading is
explicitly out of v1 scope.

**Decision:** add `Watchlist` / `WatchlistItem` as owned entities with persistence and an
API. Alerts may scope to a watchlist item, and automations gain an optional `watchlist`
scope. Adding a token to a watchlist never places an order; it only enables observation
and user-configured alerts/automations. Wallet tracking remains a data source, not a
copy-trade product.

**Consequences:** markets and token pages need real read models; the M1 "not wired"
preview is removed in M5. No social/copy-trade surface is implied.

---

## ADR-0019 — Stable reason codes and fail-closed UI states

**Date:** 2026-10-22 · **Status:** Proposed (pending maintainer review, #39)

**Context:** the wireframe names `MARK_STALE`, `NO_SELL_ROUTE`, `EXECUTOR_DOWN`,
`RISK_DENIED`, `QUOTE_EXPIRED` and others, but there is no schema, constant set or UI
mapping. The web app has no `error.tsx`, and the catch-all returns 200 for arbitrary
nested paths.

**Decision:** every failure that can block or move money has one stable reason code with
an HTTP/WS mapping, a retryable flag, a severity, a user message and operator detail.
Codes live in one contract package; API, executor and UI import the same source. Unknown
failures render as `UNKNOWN` and fail closed. Unimplemented nested routes return 404, not
a 200 placeholder.

**Consequences:** one vocabulary across services and screens; contract tests assert every
code renders. New failure modes require a code, not an ad-hoc string.

---

## ADR-0020 — Non-Solana paper fills use a capped DexScreener mark

**Date:** 2026-10-22 · **Status:** Accepted for P0

**Context:** live browsing covers every DexScreener chain, but only Solana has a
keyless executable quote adapter in P0 (Jupiter). Building EVM aggregator adapters for
the first slice would delay the paper loop and add API-key dependencies. A paper fill
still needs a real observed price, not a synthetic one.

**Decision:** Solana paper orders use Jupiter quotes. Other chains use the best DexScreener
pair price as a `paper_mark`: it carries source, `observed_at` and age; new risk is capped
at $250 per **buy**; it is labelled `PAPER · MARK` in the UI; and `live_execute` is
`false`. A `paper_mark` sell is reduce-only and may exceed the entry cap so a position can
always be closed. A `paper_mark` is not an executable route and cannot unlock live mode.

**Consequences:** the paper loop works across every browsable chain on day one without
pretending the fill is executable. The entry cap sizes new risk but never traps an exit.
EVM execution needs a real venue adapter and an ADR before it can move from `paper_mark`
to a quote. Slippage/impact on `paper_mark` fills is unknown and must be shown as unknown,
never zero.

---

## ADR-0021 — P0 runs the strategy scheduler inline in the API

**Date:** 2026-10-22 · **Status:** Accepted for P0

**Context:** the architecture separates `services/engine` from `apps/api`. For the first
working paper slice, a separate deployable, queue and worker lifecycle would add failure
modes before a single strategy has run. The engine logic is pure and already isolated in
`ezchain_core`/`ezchain_engine`.

**Decision:** when `EZCHAIN_ENGINE_INLINE=true`, the API runs a bounded asyncio task every
`EZCHAIN_ENGINE_INTERVAL_SECONDS`; it evaluates active strategies and calls the same
`PaperService` used by the HTTP route. The task is disabled in tests and can be replaced
by a separate `services/engine` process without changing the evaluator or the order
service.

**Consequences:** one process to run locally. The API must keep the task bounded and
observable; if p95 latency regresses, split the worker. The inline path is not a second
execution pipeline — it uses the same service and ledger.

---

## ADR-0022 — Deleting a strategy also deletes its decision log

**Date:** 2026-10-22 · **Status:** Accepted for P0

**Context:** a strategy owns an append-only `strategy_runs` log: inputs, decision, reason
and the resulting order id. The first delete implementation removed the strategy row but
left its runs, which fails on the `strategy_runs.strategy_id → strategies.id` foreign key
in Postgres. Keeping the runs would require nullable attribution or an archival store; P0
has neither. CONTRACT I9 says any rule that gates money must be replayable from persisted
inputs, so removing a decision log is a real loss, not a cosmetic delete.

**Decision:** `DELETE /strategies/{id}` removes the strategy and all of its
`strategy_runs` rows in one transaction. `paper_orders.strategy_id` is not a foreign key:
it stays behind as an opaque historical string, so the execution trail (order, fill,
ledger) survives. Deletion intentionally removes the decision/reasoning log. Pause is the
retention path. The scheduler and manual run tolerate a strategy disappearing mid-run: the
run insert is dropped with a warning rather than failing the pass.

**Consequences:** the order and ledger audit trail remains complete, and a deleted id
cannot be confused with a live strategy. The deleted strategy's decisions **cannot be
replayed or audited** after deletion — the inputs and reason codes are gone. Anyone who
needs to investigate a strategy's behaviour must pause it instead of deleting it. A future
archive-before-delete feature needs its own ADR and storage decision.


---

## ADR-0023 — Visual graph strategies are declarative typed documents

**Date:** 2026-10-22 · **Status:** Accepted (maintainer instruction: "Unreal Engine
Blueprint-level strategy builder", 2026-10-22)

**Context:** P0 ships four fixed rule kinds (momentum, dip, DCA, threshold). Traders need
to compose their own logic — indicators, crosses, exits, cooldowns — without writing code
and without the platform shipping alpha. A node editor is the established way to do this
(Unreal Blueprints, Kryll, Composer), but a graph must not become a back door for code
execution, look-ahead bias or a second execution path.

**Decision:** add strategy kind `graph`. A graph is a typed JSON document
(`ezchain.graph/1`, [STRATEGY-GRAPH.md](STRATEGY-GRAPH.md)) validated against one node
catalogue in `ezchain_core.graph` and evaluated by one pure, deterministic evaluator that
the paper engine and the backtester share. Data is three-valued (unknown is never zero;
an unknown branch condition does nothing). Candles reach the graph only after they close.
Orders produced by a graph are intents that still pass risk → quote → order → fill →
journal. The UI renders the palette from the catalogue the API serves; it never redefines
node semantics.

**Consequences:** traders build and backtest their own strategies; the repository still
contains no strategy. Every graph run persists its trace so wires can show the real last
values and runs can be replayed. Adding a node type is a core change with tests, not a UI
change. Arbitrary code strategies stay in the plugin SDK, isolated per
[STRATEGY-SDK.md](STRATEGY-SDK.md).

---

## ADR-0024 — OHLCV history comes from GeckoTerminal, stored as closed bars

**Date:** 2026-10-22 · **Status:** Accepted

**Context:** indicators and backtests need bar history; the stack stores only the current
DexScreener snapshot per token. Recording our own ticks would take days before a
strategy could warm up and would have gaps whenever the API is down.

**Decision:** fetch per-pool OHLCV from the keyless GeckoTerminal public API (the most
liquid DexScreener pair, priced for our token), rate-limited and cached in a
`market_candles` table keyed by chain, token, timeframe and open time. Only closed bars are
served. Bars carry their source and fetch time; a stale or missing series is unknown and
fails closed. Chains GeckoTerminal does not index report `CANDLES_UNSUPPORTED_CHAIN`.

**Consequences:** strategies warm up immediately and backtests have months of history.
The candle source is a third-party index, not the chain; backtests name it in their
result. A future `services/ingest` (M2) can replace or cross-check the source behind the
same table.

---

## ADR-0025 — Every chain with a keyless quote source fills at a real executable quote

**Date:** 2026-10-22 · **Status:** Accepted (supersedes the blanket `paper_mark` of ADR-0020;
the fee split and the recorded contract fixtures are refined by ADR-0056)

**Context:** ADR-0020 gave Solana a real Jupiter quote and every other chain a DexScreener
mark. A mark fill has no price impact, no route and no gas, so a paper PnL on Base or
Arbitrum was optimistic in a way no live order could reproduce. The 2026-10-22 probe found
keyless, keyless-forever quote APIs for 19 of the 25 registered chains; the remaining six
have no free quote source at all.

**Options:** (a) keep the mark everywhere except Solana, (b) implement an on-chain
`Quoter.quoteExactInputSingle` eth_call for the long tail, (c) route each chain to the best
keyless HTTP quote source and keep the mark only where none exists.

**Decision:** (c). The quote ladder lives on `ChainMeta.quote_providers` in
`packages/adapters` — `kyberswap → velora → lifi` on the EVM majors, `lifi` alone on
Mantle/Scroll/zkSync/Cronos/Celo/Metis, `cetus` on Sui, `stonfi` on TON, `osmosis_sqs` on
Osmosis, `jupiter` on Solana. Chains with no source (Blast, Fantom, Moonbeam, Aptos, Tron,
NEAR, Cosmos Hub) keep the capped `paper_mark` exactly as ADR-0020 defined it. The API asks
a `QuoteRouter`; no chain-name literal exists outside `packages/adapters`.

Rules that ride with it:

- A sell is quoted in the sell direction (`token → stable`, sized by quantity); a buy quote
  is never inverted.
- A buy is only valid when the received size also has a full-size sell quote from the same
  venue — an entry with no executable exit is not an entry (ADR-0015, Proposed).
- Provider fees and gas are declared in `Quote.fee_usd`. The fill pays
  `max(paper_fee_bps, fee_usd)`, never their sum.
- A buy with a quoted impact above `EZCHAIN_MAX_PRICE_IMPACT_PCT` (default 5%) is rejected
  with `PRICE_IMPACT_TOO_HIGH`. A sell is never blocked by impact.
- When every rung fails, the order fails closed with `NO_ROUTE`. A chain with an executable
  ladder never silently degrades to a mark.
- `live_execute` stays `false` on every chain: these are quotes, not a signing path.

**Consequences:** paper fills now carry direction-specific size, impact, route and cost on
19 chains. The platform inherits five third-party availability surfaces; each provider has
its own token bucket, 10 s response cache and 60 s circuit breaker, and the ladder absorbs a
dead rung. LI.FI's free tier (75 requests / 2 h) cannot serve a hot loop, so it is only a
primary on the six chains with no alternative. Osmosis decimals come from a table because
GeckoTerminal does not index the network; an unlisted denom fails closed. Chains without a
free source stay marked, and the UI badge reads `paper_mark` for them — truthful, not
hopeful.

---

## ADR-0026 — Live execution through a separate executor with a local vault

**Date:** 2026-10-22 · **Status:** Accepted (maintainer instruction: "makes paper and real
trades flawlessly", 2026-10-22)

**Context:** the paper stack runs the full paper pipeline end to end; traders need the
same pipeline to move real funds. Keys are the highest-value asset (SECURITY.md §1) and
four previous bots lost trust by mixing keys, strategy code and accounting in one process.

**Decision:** implement [LIVE-EXECUTION.md](LIVE-EXECUTION.md): a separate
`services/executor` process is the only key holder (Argon2id + AES-256-GCM vault, keys
generated or CLI-imported, never exported, never typed into the browser); the API sends it
HMAC-authenticated intents; venue adapters build transactions (Jupiter on Solana,
KyberSwap on major EVM chains), every transaction is simulated before signing, fills come
from receipts and post to a separate live ledger. LIVE is armed by the owner with an L4
gesture and TOTP, expires, and is capped by conservative live limits; strategies need a
passed paper gate and an explicit promotion.

**Consequences:** new runtime dependencies with binary components (`solders`,
`eth-account`, `cryptography`, `argon2-cffi`, `pyotp`) are confined to the executor image
(and `pyotp`/`argon2-cffi` to the API for auth). Live chains are a capability subset; the
rest stay paper-only and say so. Real-fund testing beyond simulation and forked chains is
an owner action with a small funded wallet; automated tests never move real funds.

---

## ADR-0027 — Paper fills serialize per account; stale sell sizes are rejected

**Date:** 2026-10-23 · **Status:** Accepted (concurrency hardening; no invariant change)

**Context:** the paper order service replayed the ledger, sized a sell and committed the
fill without a cross-request lock. Four concurrent full-size sells could each see the same
held quantity and fill it; two buys on different tokens could each pass the same cash check.
The stress harness reproduced both (`race.no_oversell`, negative cash), and a negative
position also made later reads fail. The quote itself is network I/O and must not hold a
database transaction open.

**Decision:** the quote happens outside a transaction. The replay, order claim, risk check,
fill and journal then run inside one **account-scoped** critical section: an in-process
lock plus, on PostgreSQL, a transaction-scoped `pg_advisory_xact_lock` on `paper:account`.
This is deliberately coarser than a per-token lock because cash, the open-position count and
daily realized PnL belong to the account, not the token. A sell whose quoted quantity is
larger than the quantity still held is rejected `POSITION_CHANGED`; it is never resized
against a stale quote. The rejected order persists the quote (`quote_kind`, `quote_json`) so
the refusal is replayable. The database must run at READ COMMITTED (the default): after the
advisory lock is granted, each statement sees the previous winner's committed rows.

The quote ladder also gets a total deadline of 8 s and a 5 s per-provider/exit attempt.
Exhausting the budget fails closed with `NO_ROUTE`/`TIMEOUT`; it never degrades to a mark or
returns an open connection. The paper-mark path is inside the same budget.

**Consequences:** paper orders are serialized across the whole account, so throughput is
bounded but every fill is consistent. A trader who races a changing position gets an
explicit `POSITION_CHANGED` and retries with a fresh quote. The in-process lock covers the
single-worker API and SQLite tests; the advisory lock covers multiple API processes. A
future per-account sharding scheme needs its own ADR and must keep cash and open positions
in the same serialization domain.

---

## ADR-0028 — Strategy plugins run in a supervised worker; agents use MCP

**Date:** 2026-10-23 · **Status:** Accepted (maintainer instruction: "strategies state of
the art, plug and play, Hermes/OpenClaw, ML packages", 2026-10-23)

**Context:** ADR-0004 and `docs/STRATEGY-SDK.md` promised external intent-only strategies,
but the code shipped only five declarative kinds. The platform already had the hard
parts — append-only ledger, one paper execution path, risk policy, reconciliation, paper
gate — and lacked the extension and delegation surface. Competitors now expose Python
strategy packages with ML dependencies (Freqtrade FreqAI, Jesse), and agent harnesses
(Hermes, OpenClaw) converge on MCP. Running arbitrary strategy code in the API process
would put keys, the ledger and every tenant in the same failure domain; not running it at
all would leave the SDK a document.

**Options:** (a) import plugins in-process; (b) run each plugin strategy in a supervised
subprocess; (c) a separate plugin service/container; (d) no code plugins, declarative
only.

**Decision:** (b), with a stable standalone SDK and an MCP edge.

- `packages/sdk-py` is Apache-2.0, imports no platform code, and defines the manifest,
  JSON-Schema subset, context, intent and lifecycle. A plugin declares
  `ezchain.plugin.json`, pins `ezchain-sdk>=1,<2`, and is discovered through the
  `ezchain.strategies` entry point or `EZCHAIN_PLUGIN_PATHS`.
- The engine runs one worker process per plugin strategy. The worker gets a scrubbed
  environment, memory/CPU rlimits, a per-callback wall timeout, stdout redirected away
  from the protocol, and crash quarantine (3 failures in 10 minutes). This is
  containment, not a sandbox; installs are trusted operator actions.
- A plugin returns at most one intent per tick. `ctx.state` is JSON, persisted with the
  run and replayed on the next tick. Reserved execution fields are refused, not ignored.
- The API exposes the catalogue, validation and plugin-strategy CRUD. `plugin_version` is
  pinned from the installed manifest at creation; a manifest upgrade that invalidates a
  persisted config fails closed.
- `apps/mcp` implements MCP 2025-11-25 over stdio. Reads are always available; mutation
  tools are absent unless `EZCHAIN_MCP_ALLOW_WRITES=1`, and every mutation still requires
  the API bearer token. There is no mode argument and no live order tool.
- Execution mode is server-derived. `EZCHAIN_EXECUTION_MODE=live` is refused at boot
  until the executor ships. Paper-to-live readiness is a computed, read-only report.

**Consequences:** plugins can use any package in their own environment (numpy,
scikit-learn, torch), while the host owns risk and accounting. Spawning a worker is
estimated to cost tens of milliseconds per strategy start — an unrecorded figure, not a
committed measurement — and the worker is restarted on a config change; that is acceptable
for minute-scale strategies and deliberately not a high-frequency path. In-memory plugin
state is not durable by design — only `ctx.state` is. Plugin backtesting, signed packages,
a bwrap/seccomp profile and per-user scoped tokens remain
open and are not claimed by this ADR. A future real sandbox or a separate plugin service
would need its own ADR and must keep the intent-only contract.

---

## ADR-0029 — Scoped agent keys; one deployment is one paper workspace

**Date:** 2026-10-23 · **Status:** Accepted (first-class Hermes/OpenClaw integration)

**Context:** The first MCP surface used the single deployment bearer token for every
agent. Hermes and OpenClaw can connect many skills/sessions to one server, and a hosted
operator may run an agent on behalf of several users. Handing every agent the admin token
violates least privilege; adding multi-tenant ledger partitioning at the same time would
rewrite the accounting model and delay a production integration.

**Options:** (a) keep one token; (b) scoped keys inside one workspace plus one workspace
per user for hosted multi-user; (c) full multi-tenant rows in every ledger/order table.

**Decision:** (b). `api_keys` stores a peppered SHA-256 token hash, a subject, scopes
(`read`, `trade`, `admin`), optional label/expiry, last-used and revocation timestamps.
The deployment token remains the admin/bootstrap credential. Middleware resolves a
bearer token to a principal and enforces the least scope per route; `read` covers reads
and dry-run/validate, `trade` covers paper orders/strategies/backtests, `admin` covers
key management, plugin reload and the kill switch. `EZCHAIN_REQUIRE_AUTH_FOR_READS=true`
closes the read surface for hosted deployments. A key names the actor inside one paper
workspace; it does not partition the ledger. Hosted multi-user means one workspace (or
one reverse-proxied route) per user, with one key per agent.

**Consequences:** agents can be provisioned and revoked without rotating the deployment
token, and a trade key cannot administer the platform. The admin token remains a shared
secret for the operator; production must keep it out of agent configs. Multi-tenant
isolation, per-key rate limits, IP allowlists and key rotation remain follow-ups. Any
change to ledger partitioning needs its own ADR and migration; this ADR deliberately
does not claim it.

---

## ADR-0030 — Position protection arms share the single paper execution path

**Date:** 2026-11-07 · **Status:** Accepted

**Context:** users want to protect an open position without writing a strategy:
stop-loss, trailing stop (price or percent) and take-profit (single or laddered),
plus reusable manual/smart profiles. The strategy surface already proves the shape —
declarative config, engine evaluation, one order path — but couples exits to strategy
kinds and offers no standalone arms, no trailing fairness and no per-chain presets.

**Options:** (a) new execution pipeline and dual ledger math for arm exits; (b) encode
protection as strategies; (c) small vertical slice — pure core evaluation plus an
engine runner that evaluates armed rows on scheduler ticks and fires the same
`OrderExecutor.place_order` a manual sell uses.

**Decision:** (c).

- `ezchain_core.protection` is pure: `validate_arm`, `evaluate_arm`,
  `resolve_profile`. Trailing peaks track only above-water prices, so a trailing stop
  that never went above water never triggers, however far the price then falls.
  Unknown or stale marks never trigger; expiry, cancel and missing positions are
  explicit holds, never zero.
- `services/engine/protection.py` owns the side effects: one market read and one
  ledger replay per arm per tick, then one sell intent with a stable idempotency key
  (`protection:<arm>:single|level-N`). A strategy close wins the position race first;
  an arm then sees `NO_POSITION`. Ladder levels stay armed until their last level
  fires. The scheduler runs the pass after strategies on the same tick; an armed
  kill switch skips strategy evaluation — and with it new risk — but the protection
  pass still evaluates arms, whose bounded reduce-only exits settle through the one
  `Intent → RiskDecision → Quote → Order → Fill → Journal` order path. The switch's
  entry-only rule is ADR-0034; this ADR adds no second kill-switch rule.
- `protection_arms` / `protection_profiles` hold only arm state (params, peak, ladder
  progress, expiry, ordering). Money still journals only through
  `paper.place_order` groups; profiles carry defaults (one home each in core) and,
  for smart profiles, the verbatim rule list. A per-chain profile overrides the global
  one by whole-profile selection (newest wins within a scope).
- Every transition appends to `protection_events` in the same transaction as the
  state change it describes: the rule snapshot, mark, `observed_at`, action and
  resulting order id. The trail is append-only at the ORM seam and has no HTTP
  mutation route; `seq` is monotonic within an arm, so newest-first reads do not
  depend on clock resolution. A hold that stays on the same reason is one row, not
  one per tick. Arms carry a `version`; an update or cancel that supplies an
  expected version is a conditional update and returns `409 PROTECTION_CONFLICT`
  when another writer won the race.

**Consequences:** arm closes reconcile with manual fills and the existing
reconciliation checks; no second bus, no dual math, no strategy code in-tree, and no
live-anything surface. Follow-ups: partial-ladder fraction caps assume the position
does not change size between levels (a resize updates the remaining value at the next
tick); expiry is checked at evaluation time, not by a sweep loop; replay reads the arm
row plus the append-only event trail, not an unbounded per-tick log.

---

## ADR-0031 — Reduce-only exits bypass entry-only risk gates

**Date:** 2026-11-10 · **Status:** Accepted

**Context:** the risk policy grew one gate at a time. Size, position, open-position,
daily-loss and price-impact limits were already sell-exempt, but quote staleness,
unknown price, unknown or thin liquidity and a missing pair still denied every sell.
A protection arm therefore inherited gates whose purpose is to size new risk: a token
DexScreener could not mark could not be exited through a venue that could sell it, so
the position was trapped by the very checks meant to protect it.

**Options:** (a) keep one policy and let every sell skip every data gate; (b) treat a
sell as an exit only when it is explicitly flagged or sized to the whole position, and
keep ordinary partial sells under the entry gates; (c) add a second execution path for
protection exits.

**Decision:** (b), inside the one `Intent → RiskDecision → Quote → Order → Fill →
Journal` path.

- `OrderRequest` carries `reduce_only` and an optional exact `quantity`. A reduce-only
  sell skips the entry gates: unknown or stale mark, unknown or thin liquidity, absent
  pair, order/position/open-position/daily-loss limits and price impact. A sell whose
  requested size clamps to the whole position is an exit by construction and gets the
  same treatment. An ordinary partial sell keeps the entry gates.
- The exit still fails closed on its own integrity: an open position, a quote whose
  source is fresh, a positive executable price with a positive amount, a route that
  returns a quantity, and a filled quantity no larger than the position. A stale quote
  is never waived.
- Sell sizing is quantity first. A caller that knows the position sends `quantity`; when
  it does not, a reduce-only sell with no usable mark asks the router for the whole
  held quantity instead of dividing by an absent price. A normal sell without a mark
  still fails closed with `PRICE_UNKNOWN`.
- The intent record on the order row carries `reduce_only`, and a sell with no route is
  persisted as `EXIT_NO_ROUTE` with the router's error code, message and detail. No
  fill happens without a route.

**Consequences:** a protection exit and a manual full close can always reach a venue
that can price them, and their refusals are replayable from the order row. Partial
ladder exits are exact because the arm passes the token quantity it already holds.
`reduce_only` on a buy is rejected at the API edge and ignored by the service, which
treats every buy as new risk. The policy still cannot verify the position bound itself;
that remains the order service's job, as it was before this decision.

---

## ADR-0032 — Paper wallet attribution lives on the ledger entry

**Date:** 2026-11-11 · **Status:** Accepted

**Context:** paper trading reported one cash figure for every chain, so a trader could not
see where settlement happened and no order was attributable to a chain's wallet. A wallet
that stored its own balance would become a second accountant next to the journal and
could drift from it. The first cut also read wallet cash with a SQL aggregate over the
cash account; SQLite stores money as TEXT, so `SUM()` coerced every row to REAL and the
wallet figures stopped adding up to the account cash around the 13th decimal place.

**Options:** (a) a `balance` column per wallet, updated on every fill; (b) a separate
wallet-cash projection table rebuilt by a background job; (c) attribute each cash ledger
entry to a wallet and derive every balance in the same Decimal replay that computes the
cash account, refusing an order whose chain cannot be attributed; (d) infer the wallet
from the order or the position instead of storing attribution on the journal.

**Decision:** (c), inside the existing ledger model.

- `ledger_entries.wallet_id` is nullable attribution on the cash leg only, added by
  migration `0015_paper_wallets` without rewriting existing rows. `NULL` means the row
  predates wallets or belongs to the genesis journal, and it settles in the genesis
  wallet (`paper-wallet:settlement`). The ledger account is still `cash:USD`; nothing
  about double entry changes.
- `paper_wallets` declares chain, settlement asset and label, unique per
  `(chain, asset)`. It stores identity, never money. Wallets are seeded at boot and on
  order placement; `GET /paper/wallets` only reads, so a GET cannot write.
- Settlement routing is an entry gate. A buy on a chain with no declared wallet is
  refused `WALLET_UNKNOWN` before any quote, market read, fill or journal row; a wallet
  that does not settle in the ledger asset is refused `SETTLEMENT_ASSET_UNKNOWN`. Both
  are structured risk reasons with the chain (and asset) in the detail, so the refusal
  is replayable from the order row. A sell is never refused for either reason: an exit
  is bounded by the held quantity, so its proceeds settle to the chain wallet when that
  wallet is valid and to the settlement wallet otherwise. Cash attributed to a wallet
  row that no longer exists is reported in a labelled `unallocated` read-model row with
  a null id, so the wallet list stays a complete partition of the cash account.
- Cash per wallet is `Replay.wallet_cash`, accumulated in the same single pass over the
  same loaded rows as `Replay.cash`, at an exact decimal precision. No SQL aggregate
  computes money read models. The buckets are therefore an exact partition of the cash
  account: `sum(wallet.balance_usd) == replay.cash`, and a property test asserts that
  after every step of a seeded random walk.
- `by_wallet` decomposes equity into each wallet's settled cash plus its chain's marked
  positions. A chain with positions but no wallet row, and cash attributed to a wallet id
  with no row, appear in an explicit `unallocated` row instead of vanishing from the
  total; an unpriced chain withholds `positions_usd` and `market_value_usd` rather than
  valuing them at zero.

**Consequences:** the wallets always reconcile with the journal, and deleting a wallet
row cannot orphan money — attribution lives on the append-only entry. Adding a paper
chain needs no migration, only its registry capability flag; the wallet appears on the
next boot or order. Per-wallet cash is attribution, not a spendable limit: risk still
checks the single paper cash account, so a negative chain wallet (fees and notional
settled before proceeds) is expected. Coverage of attribution is checked at read time by
the `unallocated` row rather than assumed. `WALLET_UNKNOWN` is a new rejection code
clients may observe on `POST /paper/orders`, alongside `SETTLEMENT_ASSET_UNKNOWN`.

## ADR-0033 — Provider credentials are operator-supplied and encrypted outside the ledger

**Status:** accepted 2026-11-10.

**Context:** the adapters are paced by a shared provider budget with no operator control, and a
deployment cannot carry its own provider credentials. An operator with a paid provider key has no
way to give it to the deployment except through configuration, which means a restart and a secret
in an environment file. The alternative — the platform shipping its own keys — puts the platform
between the operator's money and the venue, and makes one leaked key every deployment's problem.

**Decision:** credentials belong to the operator and the platform stores them encrypted.

- `POST /api/v1/provider-keys` accepts a key, stores it through the configured secret store (an
  `age` recipient or the OS keyring; there is no plaintext fallback), and returns only a
  fingerprint. No route returns the stored key, and no log line or error body carries it. If the
  store is unavailable, creation is refused rather than degraded to plaintext.
- Rows are workspace-scoped: every key carries the deployment's workspace id, so a database shared
  between two workspaces cannot mix their credentials.
- One active key per workspace and provider, enforced by a partial unique index on the active
  rows. Creating a second key requires revoking the first, so a revoked key can never silently
  become the active one again.
- Revocation is reference-preserving. A failed external delete keeps the stored reference and a
  pending-purge state; replaying the same revoke completes the purge of that reference instead of
  orphaning a secret behind a 404. A revoked key resolves for no new call; a call already holding
  a decrypted copy can still be in flight, which is stated in the contract rather than papered
  over.
- The provider budget bounds each caller's cumulative wait by the quote attempt's absolute
  deadline, so an exhausted budget returns the typed refusal before the route's own timeout can
  turn it into a route failure.
- A permanent decryption failure (a rotated key) is not retryable; a store outage is.

**Consequences:** the platform can carry an operator's keys without holding a plaintext copy, and
a revoked key cannot be resurrected by creating another. The deployment now depends on the secret
store being reachable at creation time, and on the operator revoking a key before adding its
replacement. Losing the encryption secret loses the stored keys — they are re-entered, not
recovered, which is the intended failure direction for credentials.

## ADR-0034 — The kill switch's global level refuses every new entry

**Status:** accepted 2026-11-11.

**Context:** the persisted operator switch was enforced only on orders that claimed
strategy attribution. The REST order route, the MCP server and the web ticket carry no
strategy id, so an armed switch left them free to open new risk; a drill filled two paper
buys while it was armed. The wireframe for the risk page already promised "rejects every
new entry · exits, stops and reduce-only sells still work", and the runbook's scope table
puts global above strategy.

**Options:** (a) make the strategy check unconditional in the order service, (b) add a
second flag for the global level, (c) treat the existing `active` flag as the global level
and keep the engine's strategy wrapper as the narrower second level.

**Decision:** (c). One persisted flag, two levels. The order service — the single path
every caller shares — refuses any **buy** while the flag is armed, before the market read
and the quote, with the new reason code `KILL_SWITCH_ARMED`. Risk-increasing means a buy:
a sell is bounded by the held quantity and cannot open a short, so ordinary exits,
reduce-only exits and stops still settle while the switch is armed. The engine's
`KillSwitchExecutor` stays as the strategy level and keeps its own `KILL_SWITCH_ACTIVE`
hold in the run log. `GET` and `POST /system/kill-switch` report `scope: "global"` (the
widest level in force) and `scopes: ["global", "strategy"]` (both levels the flag governs).

**Correction (2026-12-18, #590):** the `strategy` entry was removed from the API's
`scopes`: `KillSwitchScope` is `Literal["global"]` and the response now reads
`scopes: ["global"]` (services/system_flags.py, schemas.py, pinned by
tests/api/test_kill_switch.py). The engine's strategy-attributed hold above is unchanged
and is not settable through this flag.

**Consequences:** a switch armed by an operator from now on stops entries from every
client, which is the behaviour the UI already described; clients that read the old
`scope: "strategy"` value must treat the widest level as armed. Two reason codes reach
observability, and they are distinct on purpose: `KILL_SWITCH_ARMED` is the refusal code on
the rejected order row, while `KILL_SWITCH_ACTIVE` stays on the engine's hold and the
`account_read` alert (`account_read.py:461`) because the run log and the stress readers
already key on that exact code; collapsing both into one string would break those readers.
A refused order still persists its rejected order row, so the attempt stays
replayable, but it writes no fill and no journal entry and never reaches a venue. The
stored `value.scope` of an existing row is ignored on read, so no migration is needed and
the next write records the new scope. The switch still never sells, closes or marks a
position.
## ADR-0035 — The execution mode is server-derived; live requires a signed gate record

**Status:** accepted 2026-11-13.

**Context:** the mode existed as a configuration literal, three read surfaces repeated their own
`paper` value, and `EZCHAIN_EXECUTION_MODE=live` failed with one sentence that never mentioned the
record an owner must produce. A client could not force a mode, but nothing proved it, and nothing
tied a live start to a specific build.

**Decision:** one function, `ezchain_api.mode.derive_execution_mode`, decides the mode from
settings only; no request field or header participates. `/healthz`, `/api/v1/agent/capabilities`,
`/api/v1/agent/state` and the strategy readiness document all report its result, so a probe and an
agent cannot disagree.

A live start requires a gate record signed with `EZCHAIN_LIVE_GATE_KEY` (HMAC-SHA256) and bound to
the deployed `EZCHAIN_BUILD_HASH`. The record is JSON with `schema_version`, `build_hash`,
`build_fingerprint`, `checklist_version`, `approver`, `approved_at` and `signature`; the signature
covers every other field in canonical form. `build_fingerprint` is the digest of the API version and
`EZCHAIN_BUILD_HASH`, so attesting it binds the record to the exact build that will serve it. The
record path is `EZCHAIN_LIVE_GATE_RECORD`. `Settings` verifies it during construction, so an
unsigned, tampered, wrong-build, wrong-fingerprint or placeholder-build start refuses before the
process serves. Every refusal names the record path and the field at fault, never a traceback.

**Consequences:** the key-holding executor is still unshipped, so a verified record currently ends
in a refusal that says so; enabling live is one constant in `mode.py`, and the gate stays in force.
Possession of `EZCHAIN_LIVE_GATE_KEY` is equivalent to approval, so it belongs with the owner and
rotating it invalidates every outstanding record — the intended fail-closed direction. The mode is
now safe to show on a public probe because a refused live start reports paper, not the requested
value, and the public reason omits the record's path (the boot refusal and the log keep it). A
signed record must be regenerated for each deployed build hash.

## ADR-0036 — A future-dated observation is rejected, and an unknown mark prices nothing

**Status:** accepted 2026-11-13.

**Context:** A market observation dated in the future reported `future` for any negative age,
so a far-future observation (skewed or malicious) kept a position's mark looking usable
indefinitely, priced equity while its status said `unknown`, and — once stored — vetoed every
later correct observation because its bogus timestamp outranked real ones.

**Decision:** The write side rejects an observation dated beyond a bounded clock-skew window
with `MARK_TIMESTAMP_FUTURE` and stores nothing. The receiver's clock is recorded separately
as `received_at`, so a row stored beyond the skew is a clock fault that never outranks an
accepted observation and a corrected write replaces it. On the read side a mark whose status
is `unknown` prices nothing: no mark value, no market value, no unrealized PnL, and the
account reports incomplete. The four-value vocabulary (`fresh`/`stale`/`unknown`/`future`)
is unchanged and the rule is computed once on the server in `_mark_status`.

## ADR-0037 — An order records the principal that placed it, decided on the server

**Status:** accepted 2026-11-13.

**Context:** the ledger could say what was bought and at what price but not who placed the
order. A person at the order ticket, a strategy firing from the engine and an agent key
calling the MCP tool all produced identical rows, so an incident review could not separate
an operator's manual trade from automation, and `paper_orders.strategy_id` only covered the
engine's own orders.

**Decision:** `paper_orders` and `ledger_entries` gain nullable `actor_kind` and `actor_id`.
`kind` is `human` (the deployment token, addressed by its subject), `agent` (a scoped key,
addressed by its key id) or `strategy` (the engine, addressed by the strategy id); a row
with no kind reads as `unknown`. The actor is resolved once, inside the single execution
path: `place_order` takes the API edge's resolved principal and derives strategy attribution
from `strategy_id`, which only the engine sets because the manual and MCP routes refuse the
field. It is stamped on the order and copied onto every leg of its journal group, so the
journal attributes itself without a join. `POST /paper/orders` refuses an `actor` field
outright, so a client cannot claim an identity, and an idempotency replay keeps the original
actor instead of adopting the replayer's.

A caller that cannot be named — the development process with no token, a direct service call
in a test, a row written before this revision — is `unknown`, never a plausible guess.
`actor_kind` is null only for those legacy rows; the read model maps it to `unknown`, and
nothing backfills it.

**Consequences:** migration 0019 is additive and forward-only; no existing row is rewritten
and no actor is invented for one. The agent key id, not its subject, is the address because a
key is revocable and reissuable: past orders keep naming the credential that placed them even
after the key is retired. The web ledger page does not render the actor yet — the API carries
it and the UI is a separate change (tracked follow-up). Because the value comes from
`request.state.principal`, a route that places orders without the auth middleware resolving
a principal records `unknown` rather than borrowing another field's value.

---

---

## ADR-0038 — A signature is bound to the approved intent by a decode before signing

**Status:** accepted 2026-11-13.

**Context:** The executor built and signed whatever the venue returned. Nothing proved the
bytes it signed were the order risk approved, so a compromised or buggy adapter could
substitute a mint, inflate the amount, redirect the recipient, call another program or
target another cluster, and the pipeline would broadcast it.

**Decision:** `ezchain_core.signing` owns an immutable `ApprovedIntent` (chain, cluster,
mint, side, amount, minimum output, recipient, program id, idempotency key) with a SHA-256
digest over those fields. The transaction adapter receives only that object and returns
bytes; it is never handed the order or the quote. The execution pipeline itself decodes the
bytes, compares every bound field with the approval and refuses with a typed
`TRANSACTION_*` code before any signer is called, so the binding holds whichever
`TransactionSigner` the boundary carries; the shipped signer repeats the check immediately
before touching the key ring (defence in depth). The signature that comes back is checked
against the pipeline's own decode: the approval it carries must be the approved one
(`TRANSACTION_APPROVAL_MISMATCH`), the bytes and payload digest must be the decoded ones,
and the payload must still reproduce the approval. The signed payload's digest is carried
on submission and the receipt must echo it; a missing or different digest is
`TRANSACTION_DIGEST_MISMATCH` and is never journaled.

**Consequences:** a mismatch costs a refused intent, never a broadcast, because no signer
is reached until the pipeline's own decode agrees and no signature is accepted unless it
covers those bytes and that approval. A substitute or buggy signer is therefore not a way
to disarm the binding. The fake venue is the signing boundary the tests drive; a real chain
adapter must deliver a decode of its chain-native message to the same payload, which is the
remaining work for live. Paper may run without a boundary and submits unsigned; a pipeline
whose mode is not paper refuses an unsigned submit with `SIGNING_BOUNDARY_REQUIRED` before
the venue is called.

---

## ADR-0039 — A stale mark never prices an entry or a valuation, but never traps an exit

**Status:** accepted 2026-11-13.

**Context:** The stale-source change made a mark-only chain (a `paper_mark`
rung with no executable provider) has no other price. Refusing the mark outright would trap
an open position: the position could not be sold, sized, or valued. At the same time, an
old mark must not price new risk or appear as equity.

**Decision:** Freshness is one per-class policy (`ezchain_core.freshness`) shared by the
order gate, the quote router and the alert tracker, and it speaks one vocabulary per
`MarkStatus`: past the budget is `stale` with `SNAPSHOT_STALE`/`QUOTE_STALE`; beyond the
clock skew is `unknown` with `MARK_TIMESTAMP_FUTURE`; a modest future is `future`. Every
snapshot producer passes the mark budget, so `TokenSnapshot.stale` is an age, not a
constant.

- An *entry* from a stale mark is refused with a persisted `SNAPSHOT_STALE` rejection row;
  a transient route/timeout failure still raises before the key is claimed, so a retry is a
  first order, not a replay of the refusal.
- A *reduce-only exit* sizes from the held quantity (`min(requested, held)`), never from the
  mark. On a chain with an executable venue the venue's fresh sell quote is the exit's
  price. On a `paper_mark`-only chain the exit settles at the last observed mark, because
  that is the chain's venue and the alternative is an unsellable position.
- `stale` and `unknown` never price: `mark_usd`, `market_value_usd`, `unrealized_usd` and
  `source` are `null`, and the account is incomplete. A sale settling at the last mark is a
  settlement fact, never a valuation.
- The transition alert is keyed `(chain, token, kind)`, drained into `GET /paper/alerts`
  through a bounded queue. The transition state is process-local: a restart re-raises once
  for a source that is still stale. A durable sink is a separate feature.

**Consequences:** a mark-only paper position can always be closed, entries and valuations
never use an old number, and the operator sees one alert per outage per process rather than
one per request. The stale settlement price is visible on the fill and in the order's quote
evidence, so nothing is hidden.

## ADR-0040 — Custody is the user's; the vault protects keys from everyone else

**Status:** accepted 2026-11-13. Amends the custody plan that named a hardware signer as
the only path; owner direction of the same day is the source.

**Context:** The custody line had been designed as an operator-only hardware signer: one
device, one key ring, live execution behind it. The product is user-facing, and users add
their own keys or link their own wallets. A design where only the operator's device can
sign cannot serve them, and one that forced a device approval on every order would impose
friction the owner explicitly rejected: automation, including full automation, is the
user's choice. What must not move is the engineering invariant — the platform keeps keys
safe from outsiders, and money still fails closed.

**Options:** (a) operator-held hardware signer only; (b) keys in the server's process
memory, gated by a per-order confirmation; (c) user-held keys in an encrypted vault the
server enforces, with a device as one custody option, and automation as a per-user setting.

**Decision:** (c). A key is added at runtime by the user who owns it and is addressed by an
opaque `KeyHandle` (id, owner, custody tier, chain, public address, public-key SHA-256
fingerprint). `ezchain_core.vault` owns the contract: a `Vault` signs one prepared
transaction for one owner's handle and returns a `VaultSignature`; there is no operation
that returns a key, a seed or a passphrase, and no field to store one. Custody tiers are
`local_vault` (key encrypted at rest under the user's credential), `hardware` (a device
approves each signature; one option, not the only one) and `watch` (no key; never signs).
`services/executor` implements the vendor-agnostic seam `HardwareSignerVault` over a
`SignerTransport` — USB device, local daemon on a unix socket, remote signer — so no vendor
SDK enters the tree and the device family is chosen without a dependency. Every non-answer
is one stable code (`VAULT_UNREACHABLE`, `VAULT_APPROVAL_DENIED`, `VAULT_UNKNOWN_HANDLE`,
`VAULT_LOCKED`, `VAULT_WATCH_ONLY`, `VAULT_SIGN_FAILED`); another user's handle refuses
exactly like an unknown one, so a caller cannot probe existence, and a signer that answers
for a different fingerprint is refused rather than trusted. Automation is a per-user
`AutomationSetting`: `manual` is the approval queue, and `full_auto` cannot be
constructed without a `RiskDisclosure` at the automation opt-in for that same user. The
execution path enforces it: an intent that names an automation runs unattended, so the
pipeline resolves that user's setting and refuses with `AUTOMATION_CONSENT_REQUIRED` when
there is none, when it belongs to another user, or when the tier still waits for per-order
approval — before any order exists. The second disclosure point, `key_add`, records what
custody of the added key means. The product tells the user what they are doing, once, and
then does what they asked.

The principal that a signature is authorised for is not a signer setting. It travels on the
order: `Intent.actor` (the actor attribution resolved server-side, never a request field) is
copied into `Order` and into the `ApprovedIntent`, and it is covered by the approval digest.
The pipeline compares the handle's owner with that principal before any signer runs, and the
signer refuses an approval naming another principal with `CUSTODY_OWNER_MISMATCH` before the
vault is called. `VaultTransactionSigner` therefore has no `owner` constructor field: an
executor cannot assert which user it is signing for.

**Consequences:** the key belongs to its user, so the platform's guarantee is against
outsiders — encryption at rest, the handle boundary, no key in any log, metric, error or
serialised object, no third-party access — and is not a paternalistic gate on the owner.
The ledger keeps a fingerprint per fill, never a key, so a fill names the key that signed
it without exposing it. The pipeline's live gate tightens rather than loosens: a non-paper
pipeline needs not only a signing boundary but a boundary whose signer carries a signable
per-user handle, and a bare in-memory signer refuses with `VAULT_BOUNDARY_REQUIRED` before
the venue. A `handle` that is present but not a `KeyHandle` is refused on the same code
instead of being dereferenced. The principal comparison is the isolation guarantee: a cross
user signature attempt refuses inside the pipeline with `CUSTODY_OWNER_MISMATCH`, not only at
the vault. The existing `SIGNING_BOUNDARY_REQUIRED` refusal still stands for a pipeline
with no boundary at all. Everything the executor already enforced is unchanged: one
ledger, one execution path, unknown data refuses, the kill switch gates entry only, and
the signed live gate record still gates a live start.

**Open, for the next vault tasks:** the cipher and KDF for the encrypted store and its
backup/restore path; the allow-list and per-key policy shape; the master-key source (the
operator's KMS or sealed file, and how a user's credential wraps their own key); key
rotation and revocation (a tracked follow-up) and the rotation's fingerprint history; the offline
known-answer vector and cluster guard (a tracked follow-up); the signing process's socket and per-start
secret (a tracked follow-up). Each is a design against this decision and needs owner review before live.

## ADR-0041 — Agent orders wait in a durable approval queue; automation is per user

**Date:** 2026-11-13 · **Status:** Accepted

**Context:** ADR-0037 made every order attributable, so an incident review can now tell an
agent's order from a person's. It also exposed the next hole: an agent's order filled as
soon as it was issued, with no human between the proposal and the fill. Attribution tells
you who acted; it does not let anyone stop them. The owner's product requirement is a
per-user choice — some users want every agent order approved, others deliberately run
agents unattended — so the control cannot be a single deployment-wide switch, and an
"unattended" mode must be an explicit, acknowledged opt-in rather than a silent default.

**Options:** (a) approve by holding the HTTP request open until a person answers;
(b) a second execution endpoint that fires an approved order; (c) a durable queue that
gates the one existing path; (d) a deployment-wide mandatory approval for every agent.

**Decision:** (c), with automation as a **per-user** setting. `automation_settings` holds
one row per user with tier `manual` or `full_auto`; a user with no row is `manual`, and
`full_auto` is only honoured while an append-only `automation_consents` row for that user
and the current disclosure version exists. Switching tiers is a person's act — the
deployment principal, recorded as `human` — and `full_auto` requires the risk
acknowledgement in the same request, so the consent and the setting are written together.

Under `manual`, an order attributed to an `agent` principal stops inside `place_order`
after risk has allowed it and before any fill: the order row is claimed by its idempotency
key, marked `pending_approval`, and an `order_approvals` row stores the intent, the
server's own risk evidence and the quote's cost sheet. Nothing is journaled. There is no
expiry timer process and no second write path: a read computes `expired` from
`expires_at` without writing, a decision transitions it, and each new proposal sweeps its
own expired rows. The queue is a gate *on* `place_order`, never beside it — approving
re-enters `place_order` with the stored intent and `approved=True`, so the approved order
runs `Intent → RiskDecision → Quote → Order → Fill → Journal` like any other and keeps its
original id and idempotency key. The decision claim (`approved`) is committed before the
attempt, so a second approver loses the row instead of filling twice; an attempt the gate
refuses ends the approval `failed` with the order's reason code.

**Consequences:** the queue is durable — a restart resumes it — and its state is one
declared lifecycle with a next action per state. Only a person may decide, enforced on the
principal kind rather than a scope, which is what makes an agent approving its own
proposal impossible. An approver reads the server's verdict, never agent-written prose. An
unreadable queue, an unreadable stored intent and an expired approval all refuse with a
reason code instead of placing an order. Migration `0021_approvals` is additive and forward-only:
`paper_orders.status` is already free text, so `pending_approval` needs no column change,
and no existing row is rewritten. The queue is a paper control, so it does not cover the
executor process's own venue path (services/executor), which is live-only and out of this
change's scope; when live execution reaches the approval surface it must gate there too.
The web queue screen is a follow-up: the API carries the queue and the tier, and no UI is
changed here.

**Amendment (review round 1):** the gate keys on the *automation*, not the actor label.
`resolve_actor` had mapped every `strategy_id` to `ACTOR_STRATEGY`, so an agent key with
`trade` could create a strategy and run it with no approval. Strategies now carry the
principal that created them (`created_by_kind`/`created_by_id`/`created_by_owner`, migration
`0022_strategy_creator`); an agent-created strategy is gated exactly like a direct agent
order, a person-created one is not, and unknown provenance fails closed. The tier and its
consent are bound to the ordering principal's owner — the authenticated subject, or the
strategy's creator — not to `workspace_id`, so one user's `full_auto` cannot authorize
another user's agent orders. A stored `full_auto` whose consent record is missing refuses
`AUTOMATION_CONSENT_REQUIRED` instead of being read as `manual`, and an unreadable queue
rolls its transaction back before the refusal is written.

---

## ADR-0042 — The built-in agent runtime is its own service that speaks only MCP

**Status:** accepted 2026-11-14. **Implementation note:** the minimal loop exists in
`services/agent-runtime` (model seam, MCP tool surface, six budgets, lifecycle table,
sourced answers), and the headless entry point exists in `services/harness` (one session on
the real loop, a printed trace, typed exit codes); the stdio transport, the session trace
store and the panel remain planned, not built.
sourced answers), and so does the append-only session trace (chain, verification and replay).
The stdio transport, the panel and the headless command remain planned, not built.

**Amendment (session trace, this change).** The trace is built as the audit trail below
describes: one JSON-lines file per session, written through a `TraceSink` whose only writing
operation is `append` (beside the sealing `key` it uses), with `read`/`sessions` beside it and no
update, delete or rewrite path anywhere in the API. Every event carries the previous event's
digest, and the event's own digest is taken over its
canonical encoding — one JSON object with sorted keys over a validated type domain, never a
delimiter join, because the ledger seal review found a `"|"` join let two different tapes hash the
same. `verify_events` names the event and the reason when a mutated, reordered, dropped or
duplicated event breaks the chain, and `replay` rebuilds a session summary (turns, tool calls,
spend, outcome) from the events alone; a test pins replay equal to the live summary for a completed
session, a budget stop, a kill-switch stop, an approval stop, a tool error and a model failure. The
store is a file or an in-memory sink behind the same interface, so the runtime still opens no
database and imports no platform package.

**Amendment (review round 2, what the chain proves).** Security review reproduced two forgeries
against the first chain, which had no key and no external anchor: keep `session_start` and a
kill-switch observation, append a fabricated `outcome` whose `prev` is the last real digest, and
verification passed while `replay` returned the forged `COMPLETED`; a full rewrite from GENESIS also
verified clean. That is inherent to an unkeyed hash chain — whoever can write the file can also
recompute every digest — so the chain is now sealed with a key that lives outside the trace
directory (`EZCHAIN_TRACE_KEY`, a key path handed to `FileTraceLog`, or a key passed directly):

- **Keyed**, the digest is `hmac-sha256:<hex>`. Someone holding the files but not the key cannot
  alter, reorder, drop or insert an event, cannot truncate the tail and forge a terminal outcome,
  and cannot rewrite the chain from GENESIS. `verify_events` and `replay` take the key, refuse a
  keyed trace when it is missing, and refuse an unkeyed trace when one is supplied, so a rewrite
  cannot shed the keyed prefix and pass. Two tests perform the two reproduced attacks verbatim and
  require rejection.
- **Unkeyed** is the default and is explicitly weaker: a checksum chain that detects corruption and
  proves nothing about authorship. Both reproduced attacks still pass in that mode, and a test
  asserts that too, so the documentation cannot quietly overclaim again.
- **Truncation** is not forgery and a key does not catch it, so `anchor_of(events)` (session id,
  event count, head digest) is persisted outside the trace directory and handed to
  `verify_events`/`replay`, which refuse a trace shorter, longer or differently headed than its
  anchor. Neither mode notarises time: a keyed trace proves the events were sealed by a holder of
  the key, not when.
- **Integrity is not completeness.** `verify_events` checks the events it is given, so an empty
  sequence and any prefix verify clean; that completeness question belongs to `replay`, which
  refuses a trace with no terminal outcome.
- **One writer.** The file is created `O_EXCL` and the read-last-then-append step runs under an
  exclusive `flock`, so two concurrent writers cannot both append step 1 (which formerly produced
  `[0, 1, 1]`, a permanently unverifiable file) and a second process cannot continue a session it
  did not record. `MemoryTraceLog.read` returns a deep copy, so a reader cannot mutate the log.
- **Redaction is literal.** It now covers agent, provider, GitHub (classic, OAuth, fine-grained),
  GitLab and npm tokens, AWS key ids and `AWS_SECRET_ACCESS_KEY` assignments, Slack tokens, JWTs,
  `x-api-key`, `?token=` and bearer headers, in field values *and field names*, and the end-to-end
  test drives a secret through the transport-failure detail path where text is actually stored,
  asserts `[redacted]` in the stored detail, and is proven to fail with redaction disabled.
- **A trace failure bills nothing.** A turn is debited in the trace before the budget is charged,
  so a `TraceWriteFailed` never charges the day for a turn the file did not record; the session
  then ends on a dangling, unreplayable prefix, which `replay` reports as `TraceIncomplete`.

**Amendment (replayable call rows, this change).** A `tool_call` row now carries the arguments as
called and a bounded result summary as JSON text, both redacted on write by the same
`TraceEvent.create` path, beside the digests it already carried; they are text because a float
has no canonical event form while it does round-trip through JSON. The row also carries the
`approval_id` an approval-producing call returns, which used to appear only on the terminal
outcome. `replay_tool_calls(events, toolbox)` verifies the chain, requires a whole session,
re-issues every recorded call with its recorded arguments and refuses a result whose digest or
error flag differs (`TraceReplayMismatch`); a call recorded with no result (refused or
transport-failed) is returned but never sent. The summary replay is unchanged.

**Amendment (review round 1, budgets).** "Per day" is per process, not per loop: the loop is
built per session, so the daily counters live in a process-scoped store keyed by
`(agent, UTC date)` (`budget.PROCESS_SPEND`) and every session in one day spends from one
budget. A multi-process runtime injects a persisted mapping through `DailyLedger(spend=...)`.
A turn is paid for after the pre-turn gate, so the budget is re-checked immediately after
consumption: reaching a limit exactly still delivers that turn's answer, crossing one stops
the session with the typed reason and discards the answer — a session that crossed a limit
never reports `COMPLETED`.

**Context:** the agent surface today is the MCP server in `apps/mcp`; the process that calls
it belongs to the user. The product's own agent is the next piece to build — one loop, a
model, the platform's tools, a panel and a headless command — and an owner may instead bring
an external agent over the Agent Client Protocol, a path that is planned and not built. All
of that is untrusted code driving money-adjacent tools: a model turns market text and tool
output into the next call, so its input is attacker-influenced by construction. Hosting that
loop inside the API or the engine, or letting it open the database, would put model output
next to the ledger, the keys and the admin surface. The other side of the boundary is
already decided: custody is the user's (ADR-0040), automation is a per-user
`manual`/`full_auto` choice (ADR-0041), and the platform has one execution path (invariant
I2).

**Options:** (a) host the loop inside `apps/api` or `services/engine`, beside the order
service and the database; (b) a separate `services/agent-runtime` whose only egress is a
child `ezchain-mcp` process holding a scoped `read`/`trade` key; (c) ship no built-in
runtime and support external harnesses only; (d) a separate runtime with a direct API client,
its own database reads and its own view of the ledger.

**Decision:** (b). The built-in runtime is its own service. It owns the loop, the model
clients, the budgets (turns, tokens and cost per session and per day) and its own session
trace; it owns nothing that moves money. Its only path to ezCHAIN is the MCP server over
stdio, with a scoped agent key minted for the session's owner. It has no REST client of its
own, no database connection, no message-bus client, and no shared process or filesystem with
the API, engine, executor or ingest. The external-agent path from option (c) remains
available through the same seam: an external agent is a different process implementing the
same contract, with the same tools and the same approvals, so the boundary is not
runtime-specific.

**What the runtime is.** On the platform side its capabilities are exactly the paths a
scoped agent key may drive: the `/api/v1/paper` order and approval routes, the strategy,
run and backtest routes, the agent read models, and behind them the engine's strategy host
and the executor's single `Intent → RiskDecision → Quote → Order → Fill → Journal` path. The
runtime adds no capability; it composes those paths through MCP. A route with no MCP tool
does not exist for it, and a new write tool widens the runtime's capability and is reviewed
as such. The runtime is not the engine, not a strategy host and not a key holder.

**Where agent code runs.** In the runtime, only the loop, the model clients, the budgets and
the trace. No strategy code runs there: a strategy is an external SDK package (invariant I5)
loaded by the engine's supervised worker, and the runtime can only ask the platform to
create, change or run a strategy record the platform validates. The model receives exactly
the MCP tools for the key's scope — no shell, URL fetch, filesystem, subprocess or generic
code execution. The runtime never loads a user-supplied executable into its own process.

**What an agent may and may not do.** The key is `read` plus `trade`, never `admin` and never
the deployment token.

| May | May not |
|---|---|
| Read state, markets, account, positions, orders, fills, ledger, reconciliation, strategies, plugins, backtests and readiness | Place a live order, choose an execution mode or reach the executor |
| Propose a paper order, create, change or delete a strategy record (`trade` scope; `ezchain_delete_strategy` is destructive and keeps order history), pause or resume a strategy, run a strategy or backtest | Approve or reject its own proposal, change the automation tier or supply the consent |
| Read the approval queue and its own tier | Arm or release the kill switch, reload plugins, mint or revoke keys |
| — | Read or write key material, the vault or a key handle |

Under `manual` (the default) an agent order is stored as `pending_approval` and nothing is
journaled; only a person decides, and an agent that tries gets `APPROVAL_REQUIRES_PERSON`
(ADR-0041). Under `full_auto` the user's recorded consent authorises the fill, and the
runtime still cannot turn the tier up. An armed kill switch refuses the next entry at
`place_order` (ADR-0034), so a session stops on the refusal; it cannot route around the
switch.

**The trust boundary.** The runtime never sees a wallet key, seed, passphrase, `KeyHandle` or
the vault. A paper order needs no signature; when the executor's live path exists, the vault
signs one prepared transaction for the owner's handle after the approval digest check
(ADR-0038, ADR-0040), and the runtime receives the order, fill and ledger outcome, never the
bytes or the key. There is no tool that signs or exports anything. An order placed through
the runtime is `agent`, addressed by the key id (ADR-0037); no route accepts an actor field,
so the runtime cannot claim an identity.

Model-provider credentials are the runtime's alone: read from its own environment at start,
never stored in the platform, the vault, the MCP server, a trace, a log line or the browser,
and a missing one stops the runtime at boot. Venue, chain and market-data credentials are the
platform's: they live in the operator's encrypted provider-key store (ADR-0033) or the
executor, and the runtime holds none. The one platform credential the runtime holds is the
scoped agent key — an API bearer token, not a signing key — and it never enters a prompt, a
tool argument, the trace or the model context.

**The audit trail.** The runtime writes one append-only trace per session in its own store,
never in the platform database: session, step, prompt hash, model id, tool, arguments
digest, result summary, latency, tokens, cost and approval id, redacted on write and
replayable against the recorded results. The chain is hashed so a mutated, reordered,
dropped or duplicated event is detected, and `replay` reconstructs the session summary from
the events alone. What the chain *proves* depends on its key (review round 2 above): keyed, an
outsider who can write the files still cannot reseal one; unkeyed, which is the default, it is
a checksum that detects corruption and cannot tell a rewrite from a recording. A tail
truncation is caught only by an anchor persisted outside the trace directory. The docs say
this wherever they claim anything about the trace, and the platform holds no trace today. The
platform keeps the money record it already had: the order row and every journal leg carry
the agent principal (ADR-0037); `order_approvals` carries the server's own risk evidence and
`decided_by`; the executor's pipeline decodes the transaction bytes and compares every bound
field with the approved intent and its digest before any signer is called (ADR-0038).
**Attribution of switch changes — not yet implemented.** The kill-switch row stores only its
active flag, reason and update time, and `set_kill_switch` takes no principal, so who armed
it is a required future capability. The two records join on approval id, order id and the
acting key id, and neither substitutes for the other. Every money number an answer states is
read from a tool result, never computed by the model.

**Consequences:** a compromised runtime costs a read/trade key, not the platform. It cannot
write the database, hold admin or sign, and under `manual` it cannot turn a proposal into a
fill — there the person's decision is the authority, and under `full_auto` the user's prior
consent is, never the runtime's. Revocation is immediate and the kill switch still refuses
entries. The runtime is not a system of record: its trace explains a session, the ledger
explains the money. The MCP tool surface becomes the runtime's security boundary, so write
tools and their annotations are reviewed with that in mind and no admin tool is ever added.
The runtime must mint one key per session owner rather than share a key, and an unreachable
MCP server fails closed — there is no fallback direct-API path. The import boundary is
documented: `services/agent-runtime` must import no `ezchain_core`, `ezchain_api`,
`ezchain_engine` or `ezchain_executor`, and nothing else under `services/` may import it. Its
mechanical enforcement — an import-linter contract and service isolation — is planned work;
neither the service nor the lint configuration exists yet, so the boundary is held by review
until both land. Provider-credential rotation is the runtime operator's job, not the
platform's. A panel and a headless command are two entry points to the same loop and the
same approval path, and the BYO-agent adapter inherits this boundary rather than defining a
second one.

## ADR-0043 — One reason-code taxonomy, one home, checked both ways

**Status:** accepted 2026-11-14. Implements the vocabulary half of GH-28.

**Context:** A failure that can block or move money had a code, but the code lived wherever
it was raised. `SNAPSHOT_STALE` existed as a private constant in `freshness.py`, a literal in
`risk.py` and a dict key in `types.py`; `KILL_SWITCH_ACTIVE` had six independent definitions
across core, the executor, the engine and the API. `MISSING_RISK_INPUTS` was emitted by the
execution path and had no message at all, so it rendered as its own name. The web app
rendered codes it could not enumerate, and nothing failed when a new code appeared: the
documentation drifted silently, which is the failure mode the codebase already fixed once
for kill-switch scopes.

**Options:** (a) document the codes by hand and review the doc; (b) make each module own an
enum and generate the doc from a merge; (c) put the whole vocabulary in one module that
every layer imports, and let one contract test police it in both directions.

**Decision:** (c). `ezchain_core.reason_codes` holds one frozen `ReasonSpec` per code —
string, category, emitting layer, source module, operator summary, display message, HTTP
status, retryable flag, severity — and `REASON_CODES` is the registry. The older registries
are derived, not copied: `RISK_REASON_MESSAGES`, `VAULT_REASONS` and `BINDING_REASONS` are
built from it, so a message or a membership test has one source. `docs/REASON-CODES.md`
enumerates every code and is checked against the registry by `tests/test_reason_codes.py`,
which scans the AST for every shape this project emits a code through and fails when a code
is emitted without a row, when a row names a code nothing emits, when a row is missing from
the document, or when the document lists a code the registry does not define. The scan is
syntactic rather than a grep, so a renamed variable cannot hide a code and a comment cannot
invent one.

**Consequences:** a code string and its meaning are permanent; a message may be corrected
within a release, and callers compare on `code`. Two codes that look like duplicates stay
distinct where they name different facts: `KILL_SWITCH_ARMED` is the order-row refusal and
`KILL_SWITCH_ACTIVE` stays on the engine hold and the account alert, because the run log and
the stress readers already key on it; `NO_ROUTE`, `NO_SELL_ROUTE` and `EXIT_NO_ROUTE` name
the request, the token and the position respectively. `ExecutionStatus` and a reason code
are deliberately not merged: the stage says how far the pipeline got, the code says why it
stopped. Adding a code is additive and cheap (one row, one table row, one test run); reusing
or renaming one is now a test failure rather than a silent divergence. The refusal
behaviour itself is unchanged: this ADR moves where the vocabulary lives, not what any
refusal does.

**Open, tracked elsewhere:** the web kill-switch e2e test asserts `KILL_SWITCH_REASON_REQUIRED`,
which no Python code emits; either the route gains that code or the test is corrected, and
the taxonomy will not list a code nothing emits. A generated TypeScript table could replace
the web's string keys once a shared types package exists; today the web renders the API
message unchanged, which the registry now makes safe.

## ADR-0044 — An agent spends from a capped bucket measured on the ledger

**Date:** 2026-11-14 · **Status:** Accepted

**Context:** ADR-0037 made every order attributable and ADR-0041 gated an agent's order
behind a person. Neither bounds the *money*: an agent with `full_auto`, or a person who
approves a proposal, can still reach the whole paper account. The owner's requirement is
that cash set aside for one agent is all that agent can ever deploy, per agent rather than
per workspace, so one runaway or compromised key cannot drain the account and one agent's
spending cannot starve another of its own allowance.

**Options:** (a) move cash into a second ledger account per agent; (b) keep a
`deployed_usd` balance column on a bucket row; (c) attribute the existing `cash:USD` legs
to a bucket and replay the deployment from them.

**Decision:** (c). `agent_buckets` holds one row per agent with `cap_usd` and the owner who
set it; `ledger_entries.bucket_id` attributes a cash leg to a bucket. What the agent has
deployed is `-(sum of cash legs attributed to its bucket)` — a replay, never a stored
number, so the bucket cannot drift from the journal and no write can grant room by editing
a balance. The gateway is `ezchain_core.bucket.check_bucket`, pure arithmetic, and the order
path calls it twice: before the market read on the requested notional, and inside the fill
window on the worst case (quoted notional plus the fill fee). Both are entry-only.

**Attribution follows the position, never the caller.** A cash leg carries the bucket that
owns the position it settles, so a leg is attributed by *what* traded, not by *who* placed
the order. That is the whole point: an agent's bucket is its own capital, and money that
belongs to a person's position is not the agent's to spend. Concretely, with `B` the bucket
that owns the position (or, for an entry, the bucket that will own it):

- an entry buys with `B`'s bucket and records its cash outflow against `B`;
- an exit of a position `B` owns credits `B`, whether the exit was placed by `B`'s agent, by
  another agent, by a person, or by a protection-arm exit whose actor is unknown;
- a sell of a position **no** bucket owns (a person's) debits no bucket, even when an agent
  placed it, and a buy into such a position is refused by the bucket gate, not attributed
  to the caller.

Attributing by the placing actor instead would be a cap escape in both directions: an agent
could sell a person's $500 position, drive its own deployment to `-500`, and buy $900 of
notional from the room a short position invented; and a person exiting an agent's position
would leave the agent's deployment at the cap, refusing every re-entry forever. The
position's bucket therefore always receives the exit proceeds.

**Consequences:** the invariant is one line — net cash deployed by one bucket never exceeds
the cap. The cap is per agent, keyed on the agent key id; an agent-created strategy resolves
to its creator's bucket, so wrapping the automation in a strategy does not escape the cap,
and a person's order (or a person-created strategy) draws from no bucket. An uncapped agent
has no row at all, which is the unchanged behaviour: it is not a zero cap and never invents
a limit. Exceeding the cap refuses with `AGENT_BUCKET_EXCEEDED`, carrying the cap, the
deployment, the available room and the worst case in dollars. Because the gate is
entry-only, lowering a cap below what is deployed stops new entries and never traps a
position: every exit still settles and returns cash to the position's bucket, which is what
brings the deployment back inside the cap (the reduce-only rule, ADR-0039). Approval is not
a bypass — approving re-enters `place_order`, so the bucket gate runs again on the
authoritative replay and a cap lowered after a proposal refuses the execution.

Only a person, and only the agent's own owner, may set a cap; an agent key may read buckets
and is refused `AGENT_BUCKET_REQUIRES_PERSON` on any write, which makes an agent raising its
own cap impossible. A cap can only be set for an agent id that already exists (a minted
`api_keys` row), so nobody can pre-set a cap — least of all a zero one — on a key that has
not been minted yet and refuse the real owner once it is. A bucket state that cannot be read
refuses `AGENT_BUCKET_UNREADABLE` rather than being read as unlimited (CONTRACT I3).

Migration `0024_agent_buckets` is additive and forward-only: nothing is backfilled and a leg
written before it has no bucket. `cap_usd` is stored in an exact form on every backend — the
money columns are `NUMERIC(38, 8)` on Postgres and a fixed-width `TEXT` on SQLite, because
SQLite has no decimal type and maps `NUMERIC` to `REAL`, which silently rounds a 17-digit
value. The registration, not the backend, decides the type. The two routes are
`GET /api/v1/agent/buckets` and `PUT /api/v1/agent/buckets/{agent_id}`. The GUI follows the
settings policy in a later change; the API and this document are the documented shape.

---

## ADR-0045 — The kill switch binds at sign time, before the key is used

**Date:** 2026-11-14 · **Status:** Accepted

**Context:** ADR-0034 made the switch global at the order edge, and the executor reads it
before the venue, after the quote and once after the signature. A post-signature read
satisfies "the venue never sees it", but not "the executor honours the switch": by then the
signer has already spent the key on an order the operator had stopped. The gap is real
because building the transaction awaits — `adapter.prepare` is a round-trip to the chain —
so an arm can land in the window between the quote and the signature, which is exactly the
window a scheduling tick spans.

**Options:** (a) rely on the post-signature read and discard the signature; (b) let each
signer consult the switch itself; (c) read the switch in the pipeline immediately after the
built transaction is decoded and verified, before the signer is called.

**Decision:** (c). The sign-time read belongs to the pipeline, not the signer, so a signer
that verifies nothing (or ships without a switch handle) cannot disarm it. It sits after the
decode and the binding check — there is nothing left to decide that could refuse cheaply
later — and immediately before `boundary.signer.sign`. The read is entry-only like every
other; a sell re-bound against the held position still settles, because blocking it would
trap funds. An unreadable state at that point refuses `KILL_SWITCH_UNAVAILABLE`, never
"off". A refusal produces no signature, no submit and no journal group. The post-signature
read stays as the last gate before the venue: it costs nothing and closes the window a
signer that awaits opens.

**Consequences:** a buy now crosses the switch four times per intent when a signing
boundary is configured — before the quote, after the quote, before the key and before the
submit — and three times on a pipeline with no signer, which never reaches the key read.
A test measures the four-read order and count as an event sequence, so a dropped read is
visible rather than inferred. The reason codes are unchanged: `KILL_SWITCH_ACTIVE` and
`KILL_SWITCH_UNAVAILABLE` already name these
refusals, and adding a "refused at sign time" code would split one fact into two strings.
The paper order service is untouched: it has no signer, and its fill-window read already
refuses an armed buy before any fill is booked, so manual paper orders behave exactly as
before. The cost is one extra read crossing the process boundary per buying intent, paid
only when a signing boundary is configured.

---

## ADR-0046 — Ledger money is integer minor units; the boundary rounds half-even and fails closed

**Date:** 2026-11-14 · **Status:** Accepted

**Context:** ADR-0011 declared `Money` = integer minor units, but the ledger wrote
`Decimal` USD with no documented rounding rule and balanced a group with a 1e-6
tolerance. A group one minor unit out could pass; a float could reach `<` comparisons; a
derived notional could be journaled at 28 digits while an explicit one was not
normalized; and the tape had no evidence of its own order. GH-155 requires bank-grade
bookkeeping to the cent.

**Options:** (a) migrate every ledger column to integer cents and change every read model;
(b) keep `Decimal` but define a single settlement quantum, a boundary rounding rule and a
tolerance-free invariant; (c) leave the tolerance and add a report that flags drift.

**Decision:** (b). USD is accounted as a whole number of minor units at scale 8
(`MONEY_QUANTUM = 0.00000001`), which the existing `NUMERIC(38, 8)` columns already
represent exactly. Computed values (a `quantity * price` notional, a bps fee, a derived
cost basis, a partial sell's proceeds, the paper service's notional/fee/basis) are
quantized **once, half-even**, at the ledger boundary by `quantize_money`. Explicit values
must already be whole minor units; otherwise `SubQuantumError` is raised. `LedgerEntry`
rejects floats and non-finite values, `assert_balanced` sums integer minor units and
requires exactly zero, and reads compare money via `to_minor_units`. Every conversion,
product and sum derives its precision from its operands (`exact_precision`,
`exact_product`, `exact_sum`): the ambient 28-digit default is never trusted, because a
notional with more digits than that would otherwise round a minor unit away before the
balance check saw it — and a bare `quantity * price` rounds there *before* the quantize,
a double round that loses thirteen minor units at 22 integer digits. The venue receipt is
the last computed input: `journal_from_fill` quantizes its `notional_usd` and `fee_usd`
once at that boundary, so a partial fill whose notional is a division result is journaled
rather than refused. The ordered tape also
gains a chained SHA-256 seal (`seal_entries`/`verify_seal`) over canonical JSON
(`ezchain.ledger/v2`) covering index, account, asset, amount, USD value, kind, `group_id`,
`created_at`, `wallet_id`, `bucket_id` and actor, plus a canonical `replay_balances`; both are
deterministic for the same tape, and no two distinct entries can serialize to the same
payload. The full policy and the control matrix are in [`LEDGER.md`](LEDGER.md).

**Consequences:** exact conservation is testable as integer equality, and a one-minor-unit
imbalance is now a hard failure instead of tolerated noise. A caller who hands the ledger
an explicit USD value with more than eight decimals receives a typed refusal rather than a
silently adjusted journal; adapters must quantize at their own boundary first. **The fee
quantum moved from 1e-6 to 1e-8, so every fee whose exact `notional * fee_bps / 10_000`
carries more than six decimals changes — not only dust:** 30 bps of `0.000412` was
`0.000001` and is now `0.00000124`, and 30 bps of `0.0000033333` was `0.000000` and is now
`0.00000001`; a fee already on a whole micro-dollar is unchanged. `LEDGER.md` §2.1 has the
worked table, and published rows are not rewritten. No schema migration is
needed, and existing rows already satisfy the quantum because the columns are scale 8. The
seal is computed over a supplied tape and is not yet persisted or anchored, so it is
tamper-evidence within one process/export until that follow-up lands. Period locks, the
asynchronous on-chain verification service with drift alerts and quarantine, and the
forensic audit command remain open under GH-155; there is no withdrawal or transfer
journal in this slice at all, so hardening one is not deferred work but a missing path.
The replay, balance and seal primitives the others need are now in core.
## ADR-0047 — The new-pairs feed lists a token as tradeable only with positive safety evidence

**Date:** 2026-11-14 · **Status:** Accepted

**Context:** The Launches page read `/api/v1/markets?sort=new` and presented the newest rows
as new pairs. That read could not prove a row was inside the feed window (an unknown
`pairCreatedAt` was admitted), could not say how many rows it had dropped, could not answer
"one row per token" when a token had several pools, and had nowhere to put safety evidence —
so it had nothing to gate a Trade action on. Token safety is the input the risk gate needs
and does not have: the DexScreener adapter ships `SAFETY_UNKNOWN` /
`SAFETY_NOT_IMPLEMENTED` and nothing implements a checker. CONTRACT I3 says unknown safety
means no new risk, and I12 says claim only what was measured.

**Options:** (a) keep the markets read and add filters on the client; (b) add a
`discovery_new_pairs` table filled by an ingest job; (c) a read model over the existing
bounded discovery pass, with an explicit safety-evidence field that defaults to unknown.

**Decision:** (c). `ezchain_api/services/discovery.py` is one pure ranking pass over
`MarketRow`s: dedupe to one row per `(chain, base_token)` keeping the pool that can reach the
table, drop and count stale / future / unknown-age / too-young / too-old / unknown-liquidity /
below-floor rows under their own reasons, then rank newest pair first and deepest pool
second. The router at `GET /api/v1/discovery/new-pairs` reports coverage (candidates,
deduped, per-reason drops, truncated, and the adapter's per-chain coverage), the bounds it
applied, the source and the read clock.

Two dedupe rules are load-bearing. The token address is case-folded only where its case
carries no meaning: an EVM address is hex, so a checksummed and a lowercase spelling are one
token, while an SVM address is base58, where `EPjFWdd5…` and `epjfwdd5…` are two different
mints and folding them would silently delete one from the feed. And the pool kept is the one
the floor can judge, not merely the one with a number: ranking pure depth let a $50 pool beat
a deep pool whose liquidity was unknown, the shallow row then won the dedupe, the floor
filter dropped it, and the token vanished with a `below_liquidity_floor` count naming the
wrong fact. A token whose every pool is unknown keeps its row and is counted under
`unknown_liquidity`, which says "nobody measured this" rather than "this was measured thin";
the row still does not reach the table, because unknown liquidity is fail-closed.

Coverage is carried, not discarded. The adapter swallows a per-chain exception and reports
`error` in that chain's coverage, so an all-chain provider outage produces zero rows and no
`AdapterError`; without the per-chain list a reader could not tell "the source failed" from
"there was nothing new". `coverage.chains` is `null` when the pass made no per-chain claim (a
global search), never a silent all-clear.

Safety is a parameter of the pass, not a field of the row: `SafetyCheck` returns a
`SafetyEvidence`, and a row is `tradeable` only when `status == "verified"`. The only check
that exists is the adapter's own `SAFETY_UNKNOWN`, so **with the real adapter no row is ever
tradeable**; every row carries `status: "unknown"`, `reason: "SAFETY_NOT_IMPLEMENTED"`,
`checked_at: null` and a `not_tradeable_reason`. A check that is absent, silent or raises is
unknown — never an empty pass — so the gate fails closed by construction rather than by a
caller remembering to check.

The floors reuse settings that already exist (`min_pair_age_minutes`,
`min_liquidity_usd`, `max_mark_age_seconds`) and are passed in, not defaulted, so there is
exactly one home per number (CONTRACT I7). Only the seven-day feed window is a module
constant, because `Settings` has no discovery section; adding one is a separate change with
its own review, and the response echoes every bound under `applied` meanwhile. There is no
new table and no migration: this is a read model over market reads (CONTRACT I8 is not
touched).

**Consequences:** the feed can be short and says exactly why, including the reason a row was
dropped, and it cannot overstate safety. Wire-format cost is four provenance-carrying metric
objects per row instead of bare strings, which is the price of "every number names its
source and age". *Superseded in part by owner decision 3 of 2026-11-30:* `tradeable` is the
automation gate, so an agent, a strategy or a plugin is refused a row without positive
evidence; a person is shown the Trade action on a flagged or unknown row with the reason code
as a warning and the standard 650 ms hold (see `docs/risk/checks.md` §4). The evidence rule
itself is unchanged: a row is `tradeable` only when every named check passed, and the source
ADR-0047 named as a follow-up is the GoPlus read in
`packages/adapters/src/ezchain_adapters/safety.py`.

Two pieces are deliberately left out of this change. The Launches page still reads
`/api/v1/markets?sort=new`; switching it to this endpoint changes the row shape (four metric
objects and a safety verdict instead of bare numbers) and is a separate UI change with its
own screenshot evidence. And the feed window stays a module constant until `Settings` gains a
discovery section.
## ADR-0048 — One decision window is claimed by the run log, before execution

**Date:** 2026-11-14 · **Status:** Accepted

**Context:** a strategy's interval gate is read from `strategies.last_run_at` before any
row is committed, so two evaluators of one strategy — two scheduler ticks, an inline tick
and a manual run, or a process that restarted while holding a row whose `last_run_at` it
still believes is `None` — can both pass the gate and both decide. The order idempotency
key collapsed the *fill*, so no extra money moved, but the decision log reported two
decisions for one order and one evaluation's reasoning was written as though it had
happened. ADR-0022 makes that log the only record of why a strategy traded, and CONTRACT
I9 requires the recorded reasoning to be the reasoning that ran.

**Options:** (a) rely on the order key and de-duplicate the log at read time; (b) take a
row lock on `strategies` for the whole evaluation; (c) make the run insert itself the
claim, under a unique `(strategy_id, decision_window)` pair.

**Decision:** (c). `strategy_runs.decision_window` names the interval bucket a decision
consumes, spelled exactly as the order idempotency key's bucket. The unique pair means the
insert is the claim: only one evaluator can commit the row for a window, and the loser
reads the winner's row and reports *that* decision instead of its own. The claim commits
before the order is placed, so the evaluator that loses never reaches the executor — this
is what makes it one window, one execution, rather than one window, one surviving order.
`last_run_at` moves in the same transaction as the claim, so a claim that did not commit
consumed nothing.

A row that does not consume the interval leaves the window NULL, and NULL never collides
in a unique constraint on either backend: an interval that has not elapsed and a market
read that failed closed stay retryable inside the same window (CONTRACT I3). A refusal
that fails closed after the claim (`KILL_SWITCH_ACTIVE`, `ORDER_REJECTED`,
`EXECUTION_FAILED`, `ORDER_EXECUTOR_UNAVAILABLE`) turns the claim into the hold it became
and releases the window, restoring `last_run_at`, so releasing the cause retries
immediately instead of waiting an interval. A wait is the window's decision and keeps the
claim: two ticks cannot each log one.

**Consequences:** the decision log can no longer overstate activity, and the execution
trail and the reasoning trail name the same window. The cost is a narrow liveness window:
a hard crash between the claim and the order commits loses that window with a run row and
no order, and the strategy resumes at the next interval — money is never at risk, and
`strategy.runs_linked` reconciliation reports the opposite crash (an order whose run row
never learned its id) rather than repairing either. `RunResult.amount_usd` is `None` for a
caller that lost the window, because the log holds no resolved size for it and an unknown
amount is not zero. Reconciliation's `strategy.runs_linked` requires that every live
strategy's order is named by *at least* one run row: a released window is retried, so a
rejected order is named by each attempt's own refusal row, and several rows for one order
is the log working, not drift.

Migration `0025_strategy_run_window` adds the nullable column and the unique pair, and
backfills nothing: existing rows pre-date the claim and keep NULL. On SQLite the constraint
is added through a batch rebuild, so the table's own indexes are preserved (checked in
`tests/api/test_strategy_run_window_migration.py`).

---

## ADR-0049 — Which parts of the engine belong in Rust

**Date:** 2026-11-16 · **Status:** Proposed (pending maintainer review; no rewrite is
authorised by this ADR)

**Context:** the platform is Python end to end (`apps/api`, `services/engine`,
`services/executor`, `packages/core-py`, `packages/adapters`). Money paths need stable
behaviour more than they need a new language, so the question is which parts, if any, have a
measured CPU cost that justifies a Rust kernel behind pyo3. There is no such measurement in
this repository. The only recorded timing is end-to-end HTTP latency in the stress harness
(`tools/stress/http.py:494`) and the release-drill report
(`docs/evidence/p0-production/stress-all-2026-10-23.md`); neither profiles a single function,
and CONTRACT I12 requires a claim to name what was measured. Every bottleneck below is
therefore **unmeasured**, with the measurement that would settle it named in its place; the
required run fields and the current "no run recorded" state are kept in the kernel benchmark
evidence ([benchmarks README](evidence/benchmarks/README.md)).

| Hot path | Where it lives | Bottleneck today | What would measure it |
|---|---|---|---|
| Event decode | `services/ingest/src/ezchain_ingest/eventlog.py:55` (`json.loads` per recorded line) and the provider wire parsers in `packages/adapters/src/ezchain_adapters/` | unmeasured | a benchmark that replays the recorded JSONL corpus through decode and normalisation, reporting time and allocations per event at a stated corpus size; fixtures live in `tests/adapters/fixtures/` |
| Quote ladders | `packages/adapters/src/ezchain_adapters/quotes.py` (`QuoteRouter.quote`, lines 317–421, and the decimal parsers at 71–93) | unmeasured; wall time is dominated by the 8 s ladder deadline and 5 s attempt timeout (lines 61–62), so CPU time must be separated from provider wait before anything is attributed to decoding | a transport-stubbed benchmark of parse and routing only, with p50 and p99 and provider HTTP excluded, against a recorded quote response per provider |
| Execution clock | `services/engine/src/ezchain_engine/scheduler.py` (`now = now or utcnow()` at line 439, injected clock at 761) and the decision-window claim in ADR-0048 | unmeasured | a tick benchmark on a fixed decision set with an injected clock, reporting decisions per second and scheduling jitter on the claim path, not just the evaluator |
| Ledger hot section | `packages/core-py/src/ezchain_core/ledger.py` (`buy_entries`/`sell_entries` at 241/293, `assert_balanced` at 352, `seal_entries`/`verify_seal` at 416/425, `replay_balances` at 435) | unmeasured | a benchmark replaying a recorded tape of N entries through journal construction, seal verification and replay, with integer conservation asserted inside the timed loop |

**Options:** (a) rewrite the engine in Rust now and expose it wholesale through pyo3; (b) keep
everything in Python and optimise only when a general slowdown appears; (c) make the benchmark
and the parity harness the entry gate, then move only measured, pure kernels into a Rust core
while Python keeps control.

**Decision:** (c), as a reference architecture and a proposal, not as permission to write
code. The **Rust core / Python control plane** split is the boundary: a Rust core may own only
pure, deterministic, side-effect-free kernels (event decode, quote arithmetic, seal hashing,
clock arithmetic) exposed through pyo3, with Python-owned values at the boundary. The Python
control plane keeps every I/O call, configuration, auth and scoped keys, the approval and kill
switch gates, strategy plugin hosting, and all ledger writes. The path is phased: phase 0 is
the benchmark and parity harness; phase 1 moves at most one kernel whose measured number
misses a declared target on a recorded corpus; later phases require their own measurements and
stop when a phase shows no gain. A rewrite does not land under this ADR without two things,
both red first: a **failing benchmark** that shows the Python path below a declared target on a
recorded corpus, and a **parity harness** that feeds the same inputs to the Python and Rust
implementations and requires identical outputs, including decimal rounding, error codes and
rejected-input behaviour. No benchmark number is claimed here: `docs/evidence` contains no
measurement of these four paths, so each is unmeasured and a rewrite is not yet justified.

**Consequences:** the boundary keeps money decisions, approvals and keys in Python, where the
platform's tests and invariants already live, and keeps a Rust failure from becoming a silent
change to a fill. While a kernel is moved, two implementations must coexist and the parity
harness is the only thing that makes that safe; dropping it turns a rounding change into an
accounting defect. pyo3 adds a build and ABI surface to a currently pure-Python install, and
that cost is paid before any speedup. A phase that does not move the measured number ends the
work rather than reaching for the next hot path. This ADR changes no code, grants no rewrite,
and stays Proposed until the maintainer reviews the boundary and the entry gate.

---

## ADR-0050 — Language policy: Rust core, Python support, TypeScript UI

**Date:** 2026-11-18 · **Status:** Accepted (explicit maintainer decision). This ADR
supersedes the *"no rewrite is authorised"* clause of ADR-0049 with respect to the components
listed below. ADR-0049's parity and benchmark gate is retained and made mandatory; its
"Proposed" status no longer blocks this policy.

> **Amendment (2026-11-26):** ADR-0054 supersedes this ADR's execution assignment for 0.1.0.
> Python owns the product process, the API and the live execution path in that release; the
> map below is kept as history, and the benchmark-and-parity gate and the new-component rules
> still apply.

**Context:** the maintainer has decided that ezCHAIN is to be an open-source, one-stop,
multi-chain trading platform with an AI harness, built to be trusted for performance,
footprint, stability and safety. Rust is the language for the components where those
properties matter most. The Python-only state of the repository is a starting point, not the
target design. A scratch parity proof in an uncommitted note reported that a small scope
normaliser ported to Rust through pyo3 matched all 53 recorded cases but ran slower, because
the FFI crossing cost more than the function's work. The parity half is reproducible: the
committed harness and corpus are listed in the kernel benchmark evidence
([benchmarks README](evidence/benchmarks/README.md)). No timing harness, corpus or raw output
was committed with the note, so its speed figure is **unrecorded** — it cannot be reproduced
or dated, and no multiplier is claimed here. The lesson stands on its own: port loops and
whole boundaries, not individual small functions, and prove parity before replacing anything.

**Decision — the language map is normative:**

| Layer | Language | Reason |
|---|---|---|
| Core engine, deterministic decision/scheduling kernels | **Rust** | Determinism, stable latency, no GC pauses |
| P2P networking | **Rust** | Protocol correctness, backpressure, memory safety |
| Consensus / validation | **Rust** | Deterministic state transitions across nodes |
| RPC server | **Rust** | Typed wire contract, throughput, one boundary for clients |
| Transaction execution | **Rust** | Deterministic, replayable, bounded resource use |
| CLI and operator tooling shipped to users | **Rust** | One small static binary, low footprint |
| Indexer / analytics | **Python** | Data tooling and rapid queries |
| AI / ML components, agent harness integration | **Python** | Ecosystem and model clients |
| Strategy plugins | **Python** | Third-party authors, SDK stays approachable |
| Dashboard and all product UI | **TypeScript** | Web UI; the TypeScript lane owns all product UI |

**Migration rules:**

1. The integration branch is `rust/migration`, based on `origin/main`. One field per worker
   (`rust/core-py`, `rust/engine`, `rust/executor`, `rust/api-rpc`, `rust/p2p-consensus`,
   `rust/cli`, …), one worktree per field, PRs into `rust/migration`, then one reviewed PR into
   `main`. Conventional commits, signed off, one logical change per commit.
2. **No reduction in quality.** Every ported unit keeps or improves test coverage: the
   recorded cases from the Python original must all match before the Python implementation is
   removed. `record → diff → gate → bench` is the definition of done for a ported unit.
3. `docs/CONTRACT.md` invariants are unchanged. The ledger remains the only accountant until
   a separate accepted ADR defines chain state; live execution stays owner-blocked; keys stay
   in the executor boundary. A language change is not a permission to change a money rule.
4. Money arithmetic (`money.py`, ledger entries, seal hashing) stays in Python until a Rust
   decimal with equivalent per-operation precision exists and a parity harness proves it.
   `rust_decimal`'s fixed 28-digit precision cannot do this today.
5. P2P, consensus and validation do not exist in the repository yet. They are built in Rust
   from the start, but each needs its own design ADR (validator set, fork choice, message
   contract) before code is written. "Rust" is the language decision, not a protocol design.
6. The local gate (`bash tools/ci.sh`) and the Rust gate (`cargo fmt`, `cargo clippy`,
   `cargo test`, rust-anything `gate`) both stay green. A red gate is never merged.

**Consequences:** the build gains a Rust toolchain and a pyo3 ABI matrix during the migration;
the Python suite remains the behavioural oracle until each field's parity gate passes. Agents
must read this ADR and the language map in `AGENTS.md` before choosing a language for new code.
A new component in a Rust-owned layer written in Python is a review failure, not a preference.

---

## ADR-0051 — P2P and consensus boundary: a permissioned replicated log with pure validation kernels

**Date:** 2026-11-18 · **Status:** Proposed (pending maintainer acceptance of the validator model,
the concrete set-size and quorum parameters, the message contract and the fork-choice rule)

**Context:** ezCHAIN has no peer-to-peer networking, consensus, validators or chain state today.
The platform consumes public RPC and market data through adapters; it does not gossip messages,
validate blocks, elect a leader or maintain a replicated state. ADR-0050 assigns P2P networking and
consensus/validation to Rust from the start, but clause 5 of that decision requires each of them to
have its own design ADR — validator set, fork choice and message contract — before code is written.
This ADR supplies that design.

The need is narrower than a blockchain. A small set of operator-controlled nodes must be able to
exchange validated messages and agree on one ordered tape of deterministic state transitions, so a
decision that gates money can be replayed from persisted inputs (CONTRACT I9) and every node can
hold the same state. This is reproducibility and audit infrastructure, not a new asset. The ledger
remains the only accountant (I1), live execution stays owner-blocked (ADR-0026, ADR-0035, ADR-0050
clause 3), and keys remain inside the executor boundary (I4).

**Options:** (a) stand up a public, permissionless chain with a token, staking and slashing —
rejected, because no such product decision exists and it would introduce money paths the owner has
not authorised; (b) adopt a full gossip and BFT stack now — deferred, because the ecosystem survey
names those projects as precedents rather than dependencies to import, no validator set or fork
choice has been accepted, and the first slice needs pure kernels rather than a transport; (c) define
a permissioned replicated log with a static, operator-provisioned validator set, specify gossip and
agreement as design only, and implement the pure validation and replay kernels first.

**Decision:** (c), with the following contract.

**Validator and deployment model.** The validator set is an ordered, operator-provisioned list of
opaque node identifiers. Two deployment shapes are in scope: a single operator running all nodes,
and a consortium of a small, fixed number of known operators. There is no public membership, no
token, no staking, no bond, no slashing and no dynamic join or leave. A membership change is an
explicit operator action that publishes a new set version; automating it requires a further ADR.
The set version travels on every message and every tape event, and a node accepts only material
naming a set version it holds. Set size and quorum thresholds are parameters passed into the
kernels, never literals inside them (I7); no concrete number is decided here. The recommendation
for the first deployment is one operator and one node, with three nodes as the fault-tolerant
consortium shape, but the maintainer must accept those numbers. Authentication of a node
identifier is a separate ADR: this slice carries no keys and produces no signatures.

**Message contract.** An envelope is a deterministically encoded record with six fields plus a
digest: `schema` (version string, `ezchain.p2p/1` in this slice), `kind` (a declared set whose only
member today is `tape_event`), `sender` (opaque node id), `set_version`, `seq` (a per-sender
monotonic integer starting at one), `payload` (opaque bounded bytes) and `timestamp` (a declared
clock value, never trusted for ordering). The digest is taken over a canonical, length-prefixed
encoding of those fields in a fixed order, so different field boundaries cannot produce the same
bytes. Validation is a pure function of the envelope and an explicit limits value; it returns the
envelope's deterministic id on success and one typed rejection reason on failure. The reasons are
`UnsupportedSchema`, `UnknownKind`, `SenderEmpty`, `SetVersionEmpty`, `SequenceZero`,
`PayloadEmpty`, `PayloadTooLarge`, `EnvelopeTooLarge` and `DigestMismatch`, checked in that order so
the reported reason is reproducible. The digest is a dependency-free, non-cryptographic content id
(FNV-1a over the canonical bytes). Its job is deterministic identity and in-process tamper
evidence within a trusted operator group; it is not a signature and not a security boundary.
Reordering and dropping are detected by the consensus kernel through sequence and replay, not by a
content id.

**State contract and replay.** The replicated state is the deterministic projection of an ordered
tape of accepted events. Each event carries an opaque content id supplied by a validated envelope,
a per-sender sequence, its sender, its set version and a non-monetary command over a string
register (`Set` or `Delete` of a key and value). State consists of the applied ids in tape order,
the register map and the last sequence per sender, using ordered maps so two nodes serialise and
compare their state identically. Applying one event is the only writer of state: it refuses a
duplicate id, a sequence that does not advance for that sender, an event from another set version,
an empty sender or an empty command key, and leaves state unchanged on every refusal (fail closed,
I3). Replay folds a whole tape from the empty state with that same transition, so an identical tape
always yields an identical state and state digest; a changed, dropped or reordered tape yields a
different state or a typed refusal. The register carries no monetary meaning and no arithmetic.

**Lifecycle.** Admission has one declared state set with one writer, the validation and replay
kernels: `Received` is resolved by validating the envelope, `Validated` by handing it to the
transition in sequence order, `Applied` is terminal for the message, `Rejected` is terminal with a
typed reason and no state change, and `Quarantined` is terminal for a tape version until an
operator resolves a divergence and publishes a new set version. Readers project the resulting
state; no parallel boolean flag records the same fact.

**Fork and failure handling (designed, not implemented).** A fork is two nodes holding different
accepted tapes at the same position. Detection compares tape length and last applied id. The
deterministic resolution rule, to be implemented later, selects the candidate with the lowest
lexicographic head digest, breaking ties by lowest set version and then lowest node id. A node that
cannot resolve a divergence enters `Quarantined`, stops advancing state, refuses further events and
never writes to the platform ledger; an operator records the resolution in a new set version. An
invalid envelope is refused with its typed reason and applies nothing; it is never read as an empty
command. Propagation, peer discovery, transport, leader election, quorum certificates, view changes
and any claim about liveness or availability are out of scope; this ADR designs those boundaries but
makes no promise about them and implements no BFT algorithm or gossip protocol.

**Live money and keys remain owner-blocked.** These kernels carry no private keys, no signatures, no
wallet addresses, no money arithmetic, no ledger writes and no execution path. A P2P or consensus
node cannot arm live mode, reach the executor, move funds or alter the ledger. The replicated
register is not a chain state of record for accounting; the Python ledger keeps that role. Any
future decision that lets consensus state gate real money requires a separate accepted ADR.

**Consequences:** the design gives the maintainer a concrete permissioned model to accept or
change before any network code is written, and the two Rust crates in this change implement only
the pure kernels that the design requires — envelope validation and deterministic tape replay.
Because this is new capability with no Python original, the written contract in this ADR is the
oracle for their tests, and the parity requirement of ADR-0050 is satisfied by recording the
contract's cases as unit tests instead of diffing against a removed implementation. Status is
Proposed: the validator model, set-size and quorum parameters, digest choice and fork-choice rule
are recommendations awaiting maintainer acceptance, and no gossip, BFT, transport or persistence
work is claimed as delivered.

---

## ADR-0052 — Hybrid architecture: what each language owns

**Date:** 2026-11-18 · **Status:** Accepted (maintainer instruction). Refines ADR-0050; where
this ADR is more specific, it wins.

**Decision — Rust owns the execution and trust boundary:**

- High-performance execution and processing.
- Networking, P2P and WebSockets.
- Transaction processing and validation.
- Concurrency and parallel execution.
- Memory management and storage.
- Cryptographic operations.
- Performance-critical algorithms.
- Security-critical components.

**Decision — Python owns the application and intelligence layer:**

- Business logic and orchestration.
- AI/ML models and inference.
- Analytics and data processing.
- Strategy development and experimentation.
- Automation and scripting.
- Monitoring and reporting.
- APIs and integrations.
- Prototyping and developer tools.

**Interpretation of the one overlap:** ADR-0050 assigns the RPC server to Rust and this ADR
assigns APIs and integrations to Python. They describe two different surfaces. Rust owns the
node-facing RPC and WebSocket transport — the wire protocol clients speak to the node. Python
owns the application-level HTTP API, the product-facing WebSocket gateway in `apps/api`, and
third-party integrations that compose those calls for the product. Only the **node-facing**
P2P/WebSocket transport is Rust; the product-facing gateway stays with the Python API that
serves the same clients. If the maintainer intends the public HTTP API itself to be Rust, this
paragraph is the single place to change.

**Integration contract:**

1. Use PyO3 where Python calls into a Rust kernel in-process; use gRPC or IPC for separately
   deployed services. Keep the boundary typed and versioned so either side can be replaced.
2. Keep performance-critical and security-sensitive logic in Rust. Keep rapidly evolving
   intelligence, automation and application logic in Python.
3. Avoid unnecessary rewrites. Preserve working code and migrate bottlenecks incrementally,
   with recorded behavioural parity as the gate. A working Python implementation is not
   replaced by an unproven Rust one.
4. Design clear interfaces between both languages, with independent testing, benchmarking and
   deployment. A Rust crate has its own gate; a Python package has its own suite; neither is
   validated only by the other's tests.

**Consequences:** agents must classify a new component before writing it: if it is
performance-critical, security-critical, a network transport, or part of the trust/money
boundary, it is Rust; if it is business logic, model inference, analytics, automation or an
integration, it is Python. UI stays TypeScript. Money arithmetic stays
in Python until decimal parity is proven (ADR-0050 rule 4), and live mode stays owner-blocked.

---

## ADR-0053 — Native deployment, an enforced language map, and a frozen node stack

**Date:** 2026-11-21 · **Status:** Accepted (explicit maintainer decision). Adds enforcement
to ADR-0050 and ADR-0052; it does not change what either language owns.

**Context:** three facts, each measured in this tree, made the policy above unenforceable by
review alone.

1. **The deployment target was wrong.** The only documented install path was Docker Compose,
   but the product is a workstation an operator runs on their own machine, or a single-user
   desktop app. The API image in `apps/api/Dockerfile` installed Python only, with no Rust and
   no `ezchain_bridge`, while `apps/api/src/ezchain_api/observability.py` calls the bridge on
   every request. The shipped image therefore answered no request at all, and the recorded
   deployment evidence predated the bridge by three weeks. A language policy that a packaging
   mistake can turn into a total outage is not enforced by being written down.
2. **Review could not hold the line.** The map is prose, so nothing failed when a Python
   module appeared in a Rust-owned layer, when a fourth implementation showed up, or when a
   second compiled-bridge client grew its own probe and fallback after the first one had
   deliberately removed it.
3. **The Rust programme measured about twice its product value.** Of 18 crates, five
   (`ezchain-p2p`, `ezchain-p2p-transport`, `ezchain-consensus`, `ezchain-node`,
   `ezchain-rpc-server`, 5,118 source lines) had no consumer anywhere — no Python caller, no
   Compose service, no installer, no desktop resource — and 5,617 of `ezchain-rpc`'s 5,856
   lines were reached only by those five. ADR-0051 remains Proposed, its digest is explicitly
   non-cryptographic, and no second machine exists to agree with. The ledger seal and the
   replay projection, by contrast, are proven kernels with no caller in the Python write path.

**Options:** (a) keep Docker as the primary install and patch the image; (b) keep the policy
as prose and rely on review; (c) name the native host as the deployment target, record the
freeze, and make the map a gate that fails a pull request; (d) delete the frozen crates.

**Decision:**

1. **The native host is the primary deployment.** A venv under a system supervisor
   (systemd user units), or the Electron desktop app, runs the same API and web bundle. The
   container stack stays as a secondary, reproducible artifact and must build the bridge.
   Rust reaches a user through two artifacts only: the PyO3 extension and the read-only CLI.
   The CLI is required to ship through the installer and the desktop resource list, not merely
   to build. **Status:** the extension is wired; the CLI is not shipped yet — it builds and its
   tests pass, and no installer or desktop resource list carries it — so RUST-08 stays open and
   the map's `shipping`/`binaries` text says "not yet in any installer release" rather than
   implying a user can obtain it.
2. **`architecture/language-map.json` is normative and machine-read.** It declares every
   Python layer with its allowed imports, every Rust crate as shipping or frozen, the two
   sanctioned bridge clients, the third-party seams, and the forbidden shapes. A new
   deployable or crate cannot appear without an entry. `tools/check-language-map.py` enforces
   it in `tools/ci.sh` step 2/9 and in `tests/architecture/`.
3. **The freeze is real because it is checked, and "shipping" is a reachability claim.** No
   shipping crate may depend on a frozen one, and every crate is declared. The checker also
   walks the crate graph from the two shipped entry points (the bridge extension and the CLI):
   a crate nothing links is not shipping, however good its tests are. Seven proven but
   uncalled kernels (`ezchain-seal`, `ezchain-replay`, `ezchain-fingerprint`,
   `ezchain-executor`, `ezchain-protection`, `ezchain-scheduler`, `ezchain-flow`) are recorded
   as unwired with the wiring each one lacks, and the gate fails a stale entry the moment that
   wiring lands. This is the specific mistake the audit found: thirteen crates counted as
   product value while nothing started six of them. The frozen set is the five crates above plus every
   `ezchain-rpc` module other than `scopes` and `method`. They are built and tested; they are
   not deleted, because they are a rehearsal of a topology the product may one day need, and
   deleting them would discard 638 passing tests. They rejoin the product on one condition,
   and only one: **a second, independently operated machine must agree on the same ordered
   tape**, together with an accepted P2P/consensus design. Federation ambition is not that
   condition.
4. **Money stays Python-owned.** The Rust money kernels remain the faster, parity-proven
   implementation of the functions they already cover (measured 2.25x for `quantize_money`,
   7.85x for `to_minor_units`, 1.61x for `normalize_scopes`, on this host, through the typed
   wrappers). But `normalize_method` is a single string comparison of a few hundred
   nanoseconds, and the bridge crossing costs about the same again. Measured on this host
   through the raw module (300,000 calls per sample, twelve interleaved samples, taskset
   pinned), Python ran at a median of 457 ns per call and the bridge at 624 ns: the paired
   ratio had a median of 1.56x with an interquartile range of 1.06x to 2.24x on a host under
   heavy load. The honest reading is that the bridge is never *faster* here and often slower;
   the exact ratio is below this machine's noise floor. It also sits on the liveness path, so
   routing it through a compiled extension bought no speed and made a missing build artifact
   fatal. It returns to Python, and the wrapper stays exported as a parity-checked oracle.
   This reverses part of the change that routed the call through the bridge: the kernel and
   its 70 recorded cases stay, the request path does not use them. The lesson is not "PyO3 is
   slow" or "PyO3 is fast": a port must move a whole boundary measured on whole work units,
   never a single small call.
5. **The bridge must be able to be absent without taking the product down.** A component whose
   absence fails a health probe, a boot or a read path may not sit behind a compiled
   extension. The money kernels are mandatory and shipped; observability is neither.
6. **The pump.fun firehose stays Python.** It is a third-party integration, not a trust
   boundary, and a compiled rewrite cannot shorten a remote provider's timeout.

**Consequences:** the local gate now fails on the architecture rules, so an agent that does
not read this ADR still cannot break it. Two recorded import inversions (`engine` and `ingest`
importing `ezchain_api` rows) are listed as known violations with file paths; the list may
only shrink, and the checker fails on a stale entry so a fixed inversion cannot leave an
exception behind. Every new Python package or Rust crate needs a map edit, which is the review
point. The freeze means the migration board must stop counting unstarted crates as progress,
and the ledger seal must be wired into the Python write path before any further Rust work is
called migration.

## ADR-0054 — Migration order and the Rust boundary

**Date:** 2026-11-26 · **Status:** Accepted (owner instruction). This decision corrects the
language decision recorded for 0.1.0 and supersedes the execution assignment in ADR-0050 for
that release. The parity and benchmark gate in ADR-0050 and the new-component rules in
ADR-0051 and ADR-0052 remain in force.

**Numbering:** the language-map pull request (#437), which references ADR-0053, is still
unmerged. This decision takes number 0054 so the two changes cannot claim the same number. If
#437 never merges, 0053 stays unused.

**Context:** the 2026-11-21 review measured the shipped tree, not the working copy. Four
results correct the earlier note. First, 5,118 lines of the Rust workspace (P2P, transport,
consensus, node and RPC server) have no consumer: no Python caller, compose service, systemd
unit or installer entry. A further 5,617 lines of the RPC crate duplicate wire schemas,
framing, order DTOs and dispatch that the Python API already publishes as OpenAPI; only 239 of
that crate's 5,856 lines are reachable. About 45% of the Rust workspace cannot execute in the
shipped product. Second, the API image installed Python wheels only and never built or
installed the bridge, while the observability middleware called the bridge on every request:
`GET /healthz` raised `NativeBridgeUnavailable`, the container's own health check failed, and
the installer's `compose up --build` reproduced it. Third, the 0.61× result in the 2026-11-18
note was an artifact of a generated prototype binding on macOS, not a law about PyO3. Rebuilt
against the hand-written bridge, the money kernels are 2.25×–7.85× faster than Python and carry
417 recorded parity cases, while `normalize_method` is 2.4× slower across FFI (161 ns in
Python vs 391 ns in Rust) and runs on every request. Fourth, the absolute stakes are
microseconds against quote paths bound by 5–8 s network deadlines; Rust is justified here by
who may touch the bytes, not by nanoseconds. The earlier policy was right in its headings and
wrong in its implementation order: it ported the cheap, safe functions and left the signer
boundary, the seal and the replay unwired.

**Decision:**

- Python owns the product process, the API and the live execution path. The backend, money
  authority and execution orchestration stay in Python; live mode remains owner-blocked.
- Rust owns the boundaries where memory safety, process isolation and determinism change what
  a user can rely on: the signer boundary, with no key material in the Python heap; the
  parity-proven pure money kernels; an independently verifiable ledger seal and replay
  projection; the shipped operator CLI; and a future capability-scoped WASM plugin host. The
  first four are in this migration, the plugin host is a later, measured step.
- P2P, consensus and the duplicate RPC server stay frozen, not deleted. They unfreeze only
  when a second machine must agree on the same tape — not because a rehearsal exists.
- Unreachable and duplicate crates are not migration progress. Reachability, not line count
  or board state, is the measure of what shipped.
- A further kernel enters only through the recorded gate: Python behaviour captured as cases
  including refusals and decimals, exact parity, a benchmark that fails a declared target,
  one reversible flag at a time, Python kept as the oracle. `normalize_method` stays in
  Python: FFI makes it slower and it sits on every request.
- Migration order — the order is the decision:
  - **Phase 0 — deployability:** build and install the bridge in the API image, freeze a
    working sidecar, and gate image, freeze and bridge import in CI.
  - **Phase 1 — trust boundary:** intent, attest and preflight kernels with golden vectors;
    a Rust signer over a loopback socket with no local vault; a latching kill state machine
    with capability revocation at the signer.
  - **Phase 2 — wire seal and replay:** call the Rust seal from the ledger write path and
    add an offline `verify --bundle`; batch kernels per event set; shadow every paper event
    through both implementations before flipping one kernel.
  - **Phase 3 — UI foundations:** a replaceable desktop host interface, CSP and IPC sender
    validation, one reference route on TanStack Query, one ticker store, container queries,
    and freshness and risk tokens; assert the same values across phone-to-workstation widths
    in one Playwright suite.
  - **Phase 4 — only if measured:** Granian under the same ASGI app, a Tauri spike, DuckDB
    analytics and the WASM plugin host.
- Custody is not decided here. External-signer-first versus a local encrypted vault is a
  separate owner decision to be recorded as ADR-0055; no vault code follows from this ADR.

**Phase 0 is a release blocker:** the image defect above is not a stylistic port gone wrong.
The API image shipped without the compiled bridge while `ObservabilityMiddleware` called
`normalize_method` on every request, so every route — `/healthz` included — answered
`NativeBridgeUnavailable`; the container's health check could not pass and the installer
shipped that image. A 0.1.0 release decision is not honest while the deployable artifact is
dead. The fix is being prepared separately and is not part of this decision.

**Consequences:** the Python suite and the 417 parity cases remain the oracles, and this ADR
makes no speed claim and no claim about live trading. Reaching for the frozen crates is not a
shortcut: their digest is explicitly non-cryptographic and node identity unauthenticated, so
they become a trust boundary only with a second machine. Custody stays undecided until
ADR-0055. Agents must read this ADR before changing the language map, a bridge caller or the
migration order.

## ADR-0059 — The API hosts the executor's orchestration in-process; signing stays out of process

**Status:** Accepted (owner, 7 Dec 2026). Amends the ADR-0053 language map.

**Context:** the live order routes (#637) put `prepare`, `submit-signed-order` and `status`
in front of `UserSignedOrderFlow`, the executor's one write path. The ADR-0053 map listed no
layer that may import `ezchain_executor`, so the API could not reach that path, yet the vault
daemon already assumes this shape: the API builds the bytes and relays them to the daemon,
which is the only process that signs. The executor's orchestration is Python with no I/O of
its own beyond the ports it is given; its key-holding half is the daemon.

**Decision:** `ezchain_api` may import `ezchain_executor`. The API process hosts the
executor's orchestration (pipeline, wallet flow, outbox, reconciliation) and composes its
ports. Signing does not move: keys, seeds and passphrases stay in the vault daemon behind its
three operations, and nothing in the API process receives one.

- The direction is one-way. `ezchain_executor` still imports only `ezchain_core`; it never
  imports the API, and `ezchain_executor.native` remains its own compiled-bridge client.
- Every live write still goes through `UserSignedOrderFlow`. This ADR adds no second
  accounting route and enables nothing: live mode still comes from the server-derived gate.
- The map gains exactly one edge. Any other new edge still needs its own ADR.

**Consequences:** the live order API can call the executor directly, and
`tools/check-language-map.py` enforces the edge. Running the orchestration in a separate
process later would mean replacing this edge with a client, with its own ADR.

## ADR-0056 — The EVM aggregators get a venue contract suite, and network cost gets its own field

**Date:** 2026-12-02 · **Status:** Accepted

**Context:** ADR-0020 priced every non-Solana chain with a capped DexScreener mark. ADR-0025
superseded that in a blanket decision and put 18 chains on keyless aggregator ladders — Base
and the other EVM majors on `kyberswap → velora → lifi` — so Base was already quoting through
that ladder before this change and no registry entry moves here. What was missing was the
per-chain evidence ADR-0014 asks for before a tier is claimed: each aggregator had only
scattered per-provider tests, no recorded full-size sell, and no field separating the
provider's fee from the chain's own cost. `Quote.fee_usd` carried gas, so a trader could not
see what the venue charged and what the network charged.

**Options:** (a) record fixtures and one contract module per aggregator, split the network
cost into its own field, and use Base as the recorded chain; (b) treat the suites as a
promotion for every aggregator chain at once; (c) keep the existing per-provider tests and
wait for the executor.

**Decision:** (a). The three contract modules —
`tests/adapters/test_kyberswap_contract.py`, `test_velora_contract.py` and
`test_lifi_contract.py` — replay one Base recording each (2026-12-02) for a 100 USDC buy and
the full-size sell of the exact amount received, and assert route identity, the receiver's
minimum, price impact, the provider fee and the network cost. `Quote` gains two fields:
`network_fee_usd` (gas, an L1 data fee, rent) and `min_amount_out` (the provider's own
threshold when it publishes one, otherwise the floor at the requested slippage). A provider
answer with no network-cost field leaves `network_fee_usd` as `None` — unknown, never zero.
The cost sheet echoes `network_fee_usd`, and the journaled fill fee is still
`max(paper fee, provider fee + network cost)` — one payment, never their sum.

This ADR promotes no chain: Base was already on the `quote` ladder, and the evidence it adds
is the fee split and the recorded contract modules. `live_execute` stays `false`: a quote is
not a signing path, and no concrete adapter implements the build/sign/submit `VenueAdapter`
surface.

**Consequences:** the EVM aggregators now have a replayable contract for what a fill depends
on, and the cost sheet can finally say what the network charged. The other aggregator chains
share the same three modules (one per venue), so their rows reference the suite the venue
passes rather than a chain-specific one; a chain whose provider is not one of the three keeps
per-provider tests. The `paper_mark` chains cannot be promoted on this evidence: the recorded
probe of 2026-12-02 answered 404 from KyberSwap for Blast, Fantom and Moonbeam, and LI.FI no
longer lists those chain ids, so there is no keyless source to contract-test. They stay marks,
and the UI badge keeps naming `paper_mark`.

## ADR-0057 — Jupiter's swap lifecycle is built on the keyless endpoint and never submits live

**Date:** 2026-12-02 · **Status:** Accepted

**Context:** the Jupiter quote adapter answered half of `docs/CHAINS.md` §2. The other half —
`build_swap`, `simulate`, `submit`, `status` — has two questions the quote path did not: where
the build call goes, and who is allowed to submit. A signing path does not exist yet (#527),
and a venue adapter that held a key would break CONTRACT I4 (keys live only in the executor).

**Decision:** one `JupiterVenue` over the existing quote client. Build and simulate use the
keyless `lite-api.jup.ag` endpoint; an operator-stored key moves a call to `api.jup.ag`
through the same provider-key store, and the platform never ships its own key. The build
returns the unsigned transaction and Jupiter's server-side simulation verdict; this adapter
does not run its own RPC simulation of the same bytes. `submit` is a paper broadcaster that
fills at the quote's effective price and records the quoted fee; it simulates first and
refuses `SIMULATION_FAILED` rather than filling. `status` answers over the paper receipt.
Three checks gate a build: `QUOTE_EXPIRED` for a quote past its TTL or dated ahead of the
clock, `QUOTE_ROUTE_DIVERGED` when the payload's pair, route identity or minimum no longer
matches the priced envelope, and `QUOTE_SLIPPAGE_TOO_HIGH` when the build would widen the
slippage the quote was priced at. `submit` binds its idempotency key to the build, so the
same key with another chain, pair, side, size, route or quote is refused
`IDEMPOTENCY_CONFLICT` rather than replaying the first receipt.

**Consequences:** the lifecycle is exercised end to end in paper against a real build, which
is what makes the executor's future signing path testable. Live submission stays impossible
from this package — there is no signer, no key and no broadcast — so a caller cannot mistake
a paper fill for a real one: the receipt carries `mode: "paper"`. Jupiter's quote still does
not price Solana account rent, but the build reports the ATA it creates and the priority fee,
and the receipt claims both in lamports plus a USD network cost priced from the venue's own
SOL price; a quote with no SOL leg leaves the USD figure unknown, never zero.

## ADR-0056 — One ledger, two books; the partition is a column, not an account prefix

`docs/LIVE-EXECUTION.md` §3.8 planned a `live:` account prefix to keep the two books apart.
A prefix changes every live account string and then makes every read, every position account
and every seal payload carry a second spelling of the same account. GH-461 asks for a
discriminator the server derives, not a second name space. The decision is a `book` column
on `ledger_entries` (`paper` or `live`), NOT NULL with a `paper` server default so every
existing row keeps its meaning, and `ezchain_core.ledger.book_for_mode` as the only mapping
from the server's `execution_mode` to that column. Accounts keep their names; the book is
the partition.

- A read model names its book (the paper surfaces filter `paper`) and can never sum the
  other book, even when both books hold the same account name. `services/ledger_read.py` is
  the single query helper; the engine's position reads apply the same filter.
- The genesis single-writer index becomes `(book, group_id, account)`: each book gets its
  own genesis, and neither book's second genesis can land.
- The seal schema becomes `ezchain.ledger/v3` and covers `book`. Moving a row between books
  changes its head, so the partition is tamper-evident like every other attribution field.
- The paper order service is the paper writer. It derives the book from the server's mode and
  refuses to run when that mode is `live`; the live writer does not exist yet.

**Consequences:** paper accounts and their published rows are unchanged. A future live
writer must pass its book to the journal sink and to every read; it does not get a second
account vocabulary, and its numbers remain separable from paper by the same column.

---

## ADR-0055 — Custody for 0.1.0: a local encrypted trading vault, imported by its owner

**Date:** 2026-12-18 · **Status:** Accepted (owner, 2026-12-18)

**Context:** live trading stays in 0.1.0. Two custody options exist:
an external browser wallet (`UserSignedOrderFlow` with Phantom `signTransaction`) and the
local encrypted vault already built and tested (`vault_local.py`, a vault daemon, the OS
keychain backend, session scopes, the device signer).

**Options:** (a) the browser wallet as the 0.1.0 live signer; (b) a local encrypted
trading vault, imported by its owner, as the 0.1.0 live signer, with the browser-wallet
path kept as a seam for 0.1.1.

**Decision:** (b). The browser-wallet path stays as a seam and ships in 0.1.1.

**Why:** stops must fire while the user is away, and an external signer cannot sign an
unattended reduce-only exit, so live positions would be unprotected. The product is trader
UX (#364 quick-buy, priority fee, #692 sell %), and a wallet popup on every order defeats
it. The vault is already built and tested; the browser path still needs a
`signTransaction` connector and a wallet SDK. The risk is bounded: live caps start at zero,
the vault is a dedicated trading wallet ("never your main wallet; fund only what you will
trade"), and the key never leaves the vault daemon.

**Rules:**

- Import only, on the host: `ezchain-vault import`, reading from stdin with no echo. No key
  generation, no export, and no key or passphrase through the browser or the API
  (LIVE-EXECUTION §2, CONTRACT I4).
- Unlock and lock on the host CLI, with auto-lock after `EZCHAIN_VAULT_IDLE_MINUTES`. A
  locked vault refuses `VAULT_LOCKED`. The web shows locked or unlocked, never a
  passphrase field.
- Manual live orders sign through the vault daemon after the L2 confirm.
- Unattended live orders (protection exits, strategies, agents) need a per-wallet
  `SessionScope` (chain, token allow-list, per-trade and per-day USD caps, expiry). A
  reduce-only exit passes the scope's caps (existing rule).
- Language map: the `local_vault` switch trigger is replaced by this ADR. `vault.json` is
  allowed.

**Consequences:** live orders can be signed unattended, so protection exits work while the
user is away. The owner carries one more operational step (import, unlock). A compromised
host compromises the trading wallet, which is why it is dedicated and small.

---

## ADR-0060 — 0.1.0 live scope and mechanics: Solana via Jupiter, bound by structure and effect

**Date:** 2026-12-18 · **Status:** Accepted (technical; decided)

**Context:** `docs/LIVE-EXECUTION.md` lists which parts of the live path exist and which are
not composed into a running path yet. This ADR fixes the mechanics the missing parts implement. It amends ADR-0057 (Jupiter's lifecycle never submits live) and ADR-0059.

**Decision:**

1. **One live venue: Solana via Jupiter.** `live_enabled_chains` accepts only chains whose
   adapter declares the `live_execute` capability, and only `solana` declares it in 0.1.0.
   EVM, CEX (#630) and other chains stay paper in 0.1.0. The new `JupiterLiveVenue` holds
   no key either.
2. **Binding has two layers before any signature.**
   - **Structure:** a v0 message decoded with ALT resolution (read-only
     `getMultipleAccounts` on the lookup tables). The fee payer and the only signer is the
     vault wallet. Top-level programs come from an allow-list (Jupiter v6 aggregator,
     ComputeBudget, System, SPL Token, Token-2022, Associated Token). The recent blockhash
     and last-valid block height are recorded.
   - **Effect:** `simulateTransaction` with `accounts` set to the wallet's SOL account and
     its input and output token accounts. The pre/post deltas must show the input
     decreasing by at most the approved amount and the output increasing by at least
     `min_out`. No other wallet-owned account may decrease, except SOL by at most fee +
     priority-fee cap + ATA rent. A violation refuses with the existing `TRANSACTION_*` or
     `SIMULATION_FAILED` codes.
   - Why both: Jupiter's instruction layout changes, but the effect on the wallet is what
     matters.
3. **Broadcast:** `sendTransaction` with `skipPreflight: true` and `maxRetries: 0`. The same
   signed bytes are re-sent every 2 s until confirmed or until the chain's block height
   passes `lastValidBlockHeight`. Never re-sign the same intent.
4. **Outbox resolution rule:** a claim whose signature has no status after the block height
   passes `lastValidBlockHeight` (checked at `finalized`) is definitively failed. That is
   the one case where "no answer" becomes proof. Every other unknown stays pending and
   quarantines the wallet, as today.
5. **Fill from receipt:** `getTransaction` (`maxSupportedTransactionVersion: 0`,
   commitment `confirmed`, booked when `confirmed`). The fill is the wallet owner's exact
   `postTokenBalances − preTokenBalances` per mint (raw integer amounts with decimals).
   Native SOL is `postBalances − preBalances` plus the fee. The network fee is `meta.fee`,
   plus rent if an ATA was created. A failed `meta.err` means no fill. Deltas pointing the
   wrong way, or a receipt exceeding the approval, refuse (`RECEIPT_EXCEEDS_ORDER`) and
   leave the claim pending for an operator. The transaction signature is the digest echo.
6. **Ledger:** live fills write through the same sealed write path with `book="live"`, in
   the same transaction as the order and fill rows. Reads and `PositionView` filter by
   book. No new `live_*` tables: the existing orders and fills tables gain `book` if they
   lack it (forward-only migration).
7. **One path:** the API order service builds an `Intent` and calls `ExecutionPipeline` for
   both modes. Paper injects `PaperVenue`; live injects `JupiterLiveVenue` +
   `VaultTransactionSigner` (daemon) + simulator + durable outbox + spend limits. The mode
   comes only from the server. `apps/api/services/paper.py` stops appending ledger rows
   itself (closes readiness B6).
8. **Composition:** the API builds the live service at startup only when the derived mode is
   `live`, `LIVE_EXECUTOR_SHIPPED`, a verified gate record, a durable outbox path, an RPC
   URL for each live chain, and a reachable vault daemon all hold. Otherwise the live routes
   keep answering 503 with the missing piece named in `/vault/live-readiness`.
9. **Priority fee:** Jupiter `prioritizationFeeLamports` with `maxLamports` from config
   (`live_max_priority_fee_lamports`, schema-validated, default 0 = Jupiter auto, capped).
   Its cost lands in the fill's network fee.
10. **Strategies live:** strategy-originated live entries stay refused in 0.1.0 unless the
    version is in `live_strategy_gate_versions` (existing). Defaults stay empty.

**Consequences:** 0.1.0 live is Solana/Jupiter only, signed by the local vault, bound by
both the transaction's structure and its simulated effect, with a definitive outbox
answer only for an expired blockhash. Everything else stays paper, and the owner's canary
is the last gate.

## ADR-0061 — The second review on money-path pull requests is a declared machine review

**Date:** 2026-12-18 · **Status:** Accepted (owner, 2026-12-18)

**Context:** `tools/check_reviews.py` requires two distinct approving logins on any pull
request whose diff touches `packages/core-py/`, `apps/api/alembic/`, `services/engine/`,
`services/executor/` or `packages/adapters/`. Bot logins never count. The project has one
human maintainer, `0xJ1nn`, so every money-path change, including the whole live track,
could not merge. Much of the code is written with AI models, and more than one model is
available, so a model that did not write a change can read it.

**Options:** (a) a second GitHub account run by an AI and presented as a human reviewer:
rejected, it defeats the "bot is never an approver" rule by disguise and the record would
lie about who reviewed; (b) drop the rule to one approver: rejected, money paths would get
no independent read at all; (c) owner approval plus a declared independent machine review
on the exact head commit, written by a different model from the one that wrote the change:
chosen.

**Decision:** a money-path pull request merges when `check_reviews.py` finds both of these:

1. **One human approver:** an `APPROVED` review or an `approved` comment by an OWNER,
   MEMBER or COLLABORATOR, as today.
2. **One independent machine review**, as a pull request comment shaped like this:

   ```text
   independent-review: approve
   sha: <40-hex head commit>
   reviewer-model: <model id>
   author-model: <model id>
   invariants: I1=ok I2=ok I3=ok ... (each invariant the diff touches, with ok or n/a)
   findings: none open
   ```

   It counts only when all of these hold:

   - `sha` equals the pull request's current `headRefOid`, so any new push voids it;
   - `reviewer-model` differs from `author-model`;
   - `author-model` matches the `Authored-by-model:` line in the pull request body;
   - `findings` reads `none open`.

   It counts as at most one approver. It never stands in for the human approver.

**Delegated testing and merging (owner, 2026-12-18):** the owner delegates the
approve-and-merge step to an orchestrator, which runs under the owner's GitHub token. Its approval is a PR comment whose first line reads
`approved (orchestrator, delegated by owner per ADR-0061)`. It counts as the human
approver because it acts with the owner's authority, and the record says so. The
orchestrator merges only when all of these hold:

1. **Green gate:** the merge goes through a train (`train/MMDD-HHMM`, `--no-ff` merges),
   and `bash tools/ci.sh` exited 0 on the train's final head commit.
2. **Review evidence:** `tools/check_reviews.py` passes for every PR in the train. A
   money-path PR also needs a valid independent review on the exact commit merged into
   the train.
3. **No owner-only content:** the diff does not change `LIVE_EXECUTOR_SHIPPED`, add a gate
   record or its key, raise `LiveSpendLimits` defaults above zero, edit `docs/CANARY.md`,
   or change `tools/check_reviews.py`, this ADR, or the review rule in `AGENTS.md` and
   `CONTRIBUTING.md`. A PR that does any of these waits for the owner to merge it. That
   includes the pull request that adds this ADR. `check_reviews.py` treats the whole of `docs/DECISIONS.md` and the
   whole of `packages/core-py/src/ezchain_core/live_limits.py` as owner-only, because the
   path alone cannot say which section or which default changed.
4. **Red main gets reverted:** if `main` goes red after a merge, the orchestrator reverts
   that train with `git revert -m 1` in a new train and merges the revert. It never
   rewrites history.

A train PR is checked against its parts: `check_reviews.py --train` reads the
`train MMDD-HHMM: merge #N` commit messages, evaluates each `#N` at the commit merged into
the train, and requires the orchestrator's delegated approval on the train PR itself.

What still needs the owner alone, outside any review: flipping `LIVE_EXECUTOR_SHIPPED`,
creating or signing a gate record, raising `LiveSpendLimits` above zero, and running
CANARY.md. Changes to `tools/check_reviews.py` and to this ADR are not money path, but
they still need the owner's approval, and the machine review cannot approve them.

**Model routing:** the reviewing model is never the authoring model. Each money-path pull
request head gets one review, plus one re-review per push that answers its findings.

**Consequences:** the live track can merge without a second human, and without the owner
clicking merge. The owner's review moves to one point: before flipping live, the owner
reads the cumulative live diff
(`git diff <0.1.0 base>..main -- services/executor packages/adapters packages/core-py`).
A machine review is weaker than a human one; the live canary keeps the smallest caps in
CANARY.md, `docs/PRODUCTION-READINESS.md` records the second review as "machine
(ADR-0061)", and 0.1.0's release notes say so. Withdrawal trigger: when a second human
maintainer exists, this path is removed and the rule returns to two humans. The review
comment is posted from the owner's token, so `check_reviews.py` cannot prove which model
wrote it; the owner attests to it by running the review, and the record makes the
attestation visible without making it verifiable.

## ADR-0062 — The ledger seal is served by Rust; Python stays the oracle

**Date:** 2026-12-21 · **Status:** Accepted (the owner accepted it for 0.1.0 on 2026-12-21).

**Context:** GH-441 and GH-499. `ezchain-seal`, `ezchain-replay` and `ezchain-fingerprint`
were proven kernels with no caller, and `architecture/language-map.json` recorded them as
`shipping_unwired`: an integrity kernel nothing calls cannot be what makes the tape
tamper-evident (CONTRACT I1/I9). The gap had grown worse than the map said: `ledger.py`
moved its payload to `ezchain.ledger/v3` when the ledger gained a `book` column (ADR-0056,
the book ADR), while the seal crate still committed to `v2` without `book`, so the recorded
parity no longer described the accountant at all.

**Options:** (a) keep the Python seal and mothball the Rust crates; (b) serve the seal, its
verification order and the replay projection from Rust through the existing PyO3 bridge,
with the Python implementation kept as the permanent oracle; (c) a separate seal service.

**Decision:** (b).

- `ezchain-bridge` links `ezchain-seal`, `ezchain-replay` and (through the seal)
  `ezchain-fingerprint`, and exposes `seal_entries`, `verify_seal` and `replay_balances`.
  The map moves all three crates to `shipping`.
- `apps/api/src/ezchain_api/native.py` is the only client, as ADR-0053 declares. It
  projects a leg to the canonical lexemes the kernel commits to; the canonical spelling
  helpers are the oracle's, the seal, verification order and replay fold are Rust's.
- `apps/api/src/ezchain_api/services/ledger_seal.py` is the write path: it verifies and
  seals every journal commit through the bridge, and `ledger_periods.py` serves the
  forensic period report the same way. A missing bridge raises `NativeBridgeUnavailable`
  and refuses the write; there is no silent Python fallback.
- The Python implementation in `packages/core-py/src/ezchain_core/ledger.py` stays. The
  recorded case corpus is generated from it (`rust/ezchain-*/tests/parity_oracle.py`) and
  a Python test checks it has not drifted, so the Rust kernel is always compared against
  the accountant rather than against a hand-edited fixture.

**Consequences:** the persisted seal row keeps its `(count, head)` shape and schema `v3`
covers `book`, so no migration is needed. On this host a whole-tape seal of 20,000 real
journal entries takes a median 156 ms in the Python oracle and 112 ms through the bridge,
1.40x faster; the crossing costs enough that the gain is modest, and the reason to keep it
is the tamper-evidence guarantee, not the speed. The seal still cannot name which entry a
mutation touched from `(count, head)` alone: locating one needs per-entry links recorded at
seal time, which the seal row does not store, and adding that is a separate decision.

## ADR-0063 — Paper never books a price far better than the market

**Date:** 2026-12-23 · **Status:** Accepted (owner)

**Context:** a paper order always fills at its quote. On 23 December the aggregator offered
$59.40 to $60.39 for SOL through a small pool while the market was $58.32, unchanged for
minutes. A $50 paper buy sold one second later for $50.92. The journal was right and the gain
was not: a real order gets the quoted price or fails.

**Options:** (a) refuse a quote far better than the market, in paper and live; (b) book the
market price in paper and leave live alone; (c) only label the order.

**Decision:** (b). When a paper quote is more than 1% better than a fresh market price from an
independent source, the order fills at the market price and carries `PAPER_PRICE_CAPPED` with
both prices. A worse quote is never improved. With no fresh market price the quote stands, so an
exit stays possible.

- (a) could stop an exit when it is needed, and the market price of a small, fast token can lag
  by more than 1%. A live order already carries a signed minimum.
- 1% is a judgement. The ordinary SOL quotes seen that day were within about 0.01% of the market
  and the bad ones 1.8% to 3.5% above it.

**Consequences:** paper results can read slightly low on a fast token, never high from this
cause. Invariants 1 and 3 hold: the ledger books the capped fill, and nothing is guessed. The
rule is a pure function of the stored quote and market price, so it can be replayed
(invariant 9). The market price comes from one provider and can itself be wrong; the rule is
only as good as that price.

## ADR-0064 — Only a pool against a known asset may set a price

**Date:** 2026-12-26 · **Status:** Accepted (owner)

**Context:** the market price came from the pool that reported the most liquidity. On 26 December
that was, for JUP, a pool quoted in an unknown token. Its dollar price and its dollar liquidity were
both worked out from that token, so both were false: $3,939.23 against a real price near $0.20.
ADR-0063 then replaced a correct quote with it, and a $300 paper buy was booked at that price. The
same choice of pool fed position marks, charts, signals and token metadata, in paper and in live, so
it could also have sized an order or fired a target or a stop.

**Options:** (a) compare the pools with each other and drop outliers; (b) trust only pools whose
other side is an asset the registry knows; (c) only refuse an order when quote and market disagree.

**Decision:** (b), and (c) as a second barrier.

- A pool sets a price only against a *reference asset* of its chain: the wrapped native coin, a
  major stable or a major wrapped asset, by address and never by symbol. Pools are ranked by the
  value of that side alone, because a pool that offers only the token can claim any price.
- The token may be on either side of the pool. On the quote side the source works the reference
  asset's price out from the token's own, so an extreme ratio would fake both. There the asset is
  valued by the token's other pools; without such a value the pool's depth is unknown, it loses to
  any pool with a known depth, and it sets no price unless the token is itself a reference asset.
- The rule sits where a provider's pool becomes a row of this app. A pool quoted in any other asset
  loses its dollar figures there, so no list, mark, chart, signal, stop, paper order or live order
  can read them. It has no price, so it is not a market row and is not shown as a pool of its token.
- With no such pool, price, liquidity, volume and changes are unknown. A buy is refused, a sell
  still fills at its quote, and a position shows no value.
- A held token, in either book, is valued only from its full list of pools. A market scan sees some
  of them, so it no longer writes a held token's mark. Stored candles are served only for the pool
  that prices the token today, so bars kept from a false pool are replaced.
- A buy whose quote and fresh market price are more than twice apart is refused with
  `PRICE_SOURCES_DISAGREE`, in the one risk gate paper and live share. In live that is before
  anything is signed, for a person and for automation.
- A sell quoted far *below* the market is never refused; that is what a collapsing token looks
  like. One quoted far *above* it is refused in paper, which would book a gain nobody received. A
  live exit is not refused, because it receives what the chain pays.
- (a) was not chosen because creating several false pools is as cheap as creating one.

**What this changes in ADR-0063:** a paper quote 1% to 100% better than the market still fills at the
market price. Further away, nothing is booked. ADR-0063 kept every exit possible; this refuses one
kind of paper exit, for as long as the two sources disagree. A stop or target stays armed and tries
again.

**Consequences:** a token traded only against an asset missing from the list has no price here:
its buys are refused, its stops hold, and while it is held the account's equity is unknown, which
also refuses other buys. A deep pool with the token on its quote side is passed over when no other
pool of the token prices the asset it trades against. Adding an asset is a reviewed change to one list. Twice is a judgement: the
bad quotes seen so far were under 4% away and the false price about 20,000 times. Invariants 1, 3,
6 and 9 hold. Fills already booked at a false price are not rewritten; the ledger is append-only.
