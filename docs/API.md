# API — ezCHAIN

Live is a first-class mode, off by default, and enabled only by a signed gate record for
this build. The live executor is shipped inert in this release, so no live order is
executed. The HTTP surface browses live markets, serves paper and live-mode accounting
reads, and accepts paper order, strategy, backtest and protection mutations. It holds no
key material and signs nothing. `EZCHAIN_EXECUTION_MODE=live` is refused at startup until
the gate is verified and the live executor is enabled.

The OpenAPI document and interactive UI are served at `/openapi.json` and `/docs` on a
local API process. The Compose edge does not publish them.

## Base, formats and errors

- Base path: `/api/v1`. Health and metrics live at the site root.
- JSON, UTF-8, snake_case field names and UTC ISO-8601 timestamps.
- Money is a decimal USD string. Token quantities are decimal strings. No float crosses
  a money path.
- An unknown value is `null`, never `0`.
- History endpoints accept `limit`; market lists also accept cursor or offset pagination.

Errors use one of two shapes. Auth, adapter and domain errors carry a code object:

```json
{
  "detail": {
    "code": "CHAIN_NOT_FOUND",
    "message": "unknown chain ...",
    "retryable": false
  }
}
```

A request that fails schema validation returns FastAPI's `422` list under `detail`. The
order body, the kill-switch body and the `/quotes` query refuse fields the route does not
declare (`type: "extra_forbidden"`), and each entry's `loc` names the offending field, so
a misspelt limit is an error rather than a silent drop. Response models stay permissive:
a new field never breaks an existing client.
Status codes:

| Status | Meaning |
|---|---|
| 200 | Read or evaluation result |
| 201 | Order, strategy, backtest, arm, profile or key created |
| 204 | Delete or revoke succeeded |
| 400 | An unreadable cursor or a malformed `If-Match` precondition |
| 401 | Missing or invalid bearer token; `UNAUTHORIZED` |
| 403 | Principal lacks the route's scope; `FORBIDDEN` |
| 404 | Unknown chain, token, strategy, plugin, backtest, arm or profile |
| 409 | A route refused the current state, or no executable sell route |
| 422 | Invalid body, parameter, graph, strategy parameters or protection rules |
| 429 | An upstream provider rate-limited the request |
| 500 | The strategy run completed but its log row could not be written |
| 502 | An upstream provider failed or was unreachable |
| 503 | The paper order executor is not wired |

Every code in this table, and every code that only appears as a stored `reason`, is
enumerated with its meaning, source module, HTTP status, retryability and severity in
[REASON-CODES.md](REASON-CODES.md). That document is hand-maintained and test-checked
against every emission site in one module, `ezchain_core.reason_codes`, and a contract
test fails the build when a code is emitted without a row there. Compare on `code`, never
on `message`.

## Authentication and scopes

Reads (`GET`, `HEAD`, `OPTIONS`) under `/api/` are open by default for a self-hosted
workspace. A hosted deployment sets `EZCHAIN_REQUIRE_AUTH_FOR_READS=true` so reads also
require a principal with the `read` scope.

Every other request under `/api/` requires `Authorization: Bearer <token>`. The
deployment token in `EZCHAIN_API_TOKEN` is an admin principal with every scope. A scoped
key minted through `POST /api/v1/agent/keys` carries only the scopes it was given.
An unset token is tolerated in development with one warning; production refuses to boot
without a token of at least 32 characters.

| Scope | Routes |
|---|---|
| public | `/health`, `/healthz`, `/readyz`, `/metrics` (outside `/api/`) |
| `read` | Every `GET` under `/api/v1`; `POST /graph/validate`; `POST /graph/dry-run`; `POST /plugins/{id}/validate` |
| `trade` | Paper orders, strategy create/update/delete/run, backtests, protection arms and profiles |
| `admin` | Every `/api/v1/agent/keys` request; `POST /api/v1/plugins/reload`; `POST /api/v1/system/kill-switch`; `POST /api/v1/system/agent-control` |

A paired device (see [Paired devices](#paired-devices)) never holds `admin`; its one scope
is `read`, `trade-paper` or `approve`. Every device may read. `trade-paper` may place paper
orders and run read-only previews, `approve` may decide a queued order, and every other
mutation is refused with `403 DEVICE_SCOPE_DENIED`.

`GET /api/v1/system/kill-switch` follows the read rule, not the `/system/` prefix: a
self-hosted workspace serves it without a credential, and a hosted deployment with
`EZCHAIN_REQUIRE_AUTH_FOR_READS=true` serves it to a principal holding the `read` scope.
Only the `POST` is `admin`. The Next.js server injects the deployment token in its
server-side `/api/[...path]` proxy; the browser never receives it.

`POST /api/v1/system/agent-control` is narrower than its `admin` scope: it arms or
releases the signal every running agent session reads before its next model turn and
tool call, so only the deployment token may write it. A scoped agent key is refused
even with `admin`, because an agent cannot hold the control that stops it.

## Read-only POSTs

`POST /api/v1/graph/validate` and `POST /api/v1/graph/dry-run` evaluate a graph without
placing an order. `POST /api/v1/plugins/{id}/validate` checks a plugin configuration.
Those three routes require only the `read` scope. Every other mutation is a paper or
operator action.

## Endpoints

### System and chains

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/healthz` | public | Process liveness and the server-derived execution mode; does not touch the database |
| GET | `/readyz` | public | Database reachability and Alembic head |
| GET | `/health` | public | Database, data mode and scheduler flags |
| GET | `/metrics` | public | Prometheus text; keep it on loopback |
| GET | `/api/v1/chains` | read | Registry, capabilities and paper/live flags |
| GET | `/api/v1/system/agent-control` | read | The operator's stop signal for running agent sessions, with its attribution |
| POST | `/api/v1/system/agent-control` | admin | `{active, reason?}`: arm or release it; the deployment token only, never an agent key |
| GET | `/api/v1/system/kill-switch` | read | Persisted operator switch, one global level |
| POST | `/api/v1/system/kill-switch` | admin | `{active, reason?}`: arm or release the switch in one step |

#### `/metrics` and the money-path question

`/metrics` is Prometheus text with bounded labels: no token mint, pair address, wallet,
order id or request id is ever a label. Two families answer "why was this order
rejected":

- `ezchain_paper_rejects_total{reason}` — persisted refusals, grouped from
  `paper_orders.reason` where the status is `rejected`, one series per reason code. A value
  outside the [reason-code taxonomy](REASON-CODES.md) is counted as `OTHER`; a rejection
  that stored no code is `UNKNOWN`. Neither is a label a caller can choose.
- `ezchain_venue_latency_seconds{venue}` — a fixed-bucket histogram of one venue call, so
  `histogram_quantile()` yields a p95. `venue` is a quote provider `kind` from the chain
  registry, or `other`.

The reject family is omitted, not zeroed, when the database cannot be read; `ezchain_up 0`
says why. The query set that walks from reject rate to reason, venue p95 and source
staleness is [OBSERVABILITY.md](OBSERVABILITY.md).

### Markets, tokens and quotes

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/markets` | read | Live discovery rows plus per-chain coverage |
| GET | `/api/v1/markets/overview` | read | Per-chain observation status, age and errors |
| GET | `/api/v1/markets/stored` | read | Latest persisted observations |
| GET | `/api/v1/tokens/{chain}/{address}` | read | Token header, pairs, safety and quote preview |
| GET | `/api/v1/tokens/{chain}/{address}/candles` | read | Closed OHLCV bars, oldest first |
| GET | `/api/v1/quotes` | read | Quote or `paper_mark` envelope for a side and size |

`/markets` accepts `chain`, `q`, `sort`, `limit`, `cursor`/`after`/`offset`, and the
optional filters `min_liquidity_usd`, `min_volume_24h_usd`, `min_change_h24`,
`max_change_h24`, `min_pair_age_minutes`, `max_pair_age_minutes` and `dex`. Rows carry
`source`, `observed_at` and decimal-string money. Unknown liquidity, volume or change is
`null`, never zero. A `chain=all` query is a per-chain round robin, not one global
ranking; a feed-wide search is a global sort of the matching rows, and a single-chain read
is `per_chain_sort`. `sort_semantics` and `ordered_by` say which ordering was used.
Coverage `reason` is `pairs`, `no_pairs`, `no_seeds` (nothing was requested, so the chain's
population is unknown), `error` or `timeout`.

### Token metadata

`GET /api/tokens/{chain}/{address}/metadata` serves one token's market and safety evidence
in a single read. It adds no mutation route and holds no key of its own. The response is
grouped into `market` (price, market cap, FDV, liquidity and its change), `liquidity`
(burned and locked percentages, lock duration and the resulting state), `holders` (count,
one-hour change, top-10 and dev holdings), `pair_age_seconds`, `windows` and `safety`.

Every value is an object with `value`, `known`, `unit`, `source` and `observed_at`. Money,
percentages and ratios are decimal strings; counts and durations are strings. `source`
carries the provider name, URL and observation time, so a number reported by a keyed
provider is distinguishable from the same kind of number reported by a free source. A
missing value is `null` with `known: false` and still names the source that was asked;
no unavailable field is reported as zero.

`windows` holds the `5m`, `1h`, `6h` and `24h` views. Each carries price change, buys,
sells, buy and sell volume, buying and selling makers, and `bsr` (buys divided by sells,
null when either count is unknown or sells is zero). A window whose duration exceeds the
pair's age is null throughout and contributes `WINDOW_EXCEEDS_PAIR_AGE:<window>` to
`degraded`: activity from before the pair existed is never presented as observation.

`safety.checks` holds seven verdicts: `mint_revoked`, `freeze_revoked`,
`lp_burned_or_locked`, `top_10_under_30`, `dev_under_5`, `sells_work` and `buy_sell_tax`.
Each has `status` (`pass`, `fail` or `unknown`), an optional measured `value`, a `reason`,
and the same provenance as the rest of the response. The top-10 and dev limits are 30%
and 5%, and the buy and sell tax limit is 10%. A check with no evidence is `unknown` with
reason `NO_EVIDENCE`, never a false pass; the buy and sell tax percentages themselves are
also returned under `safety`.

Sources are tried free first: DexScreener pairs for market and activity, and a public RPC
for SPL mint and freeze authorities. Birdeye enrichment is attempted only when the caller
has supplied its own credential; a keyless process never makes that request. All fetches
are made by the API, none by the browser. Responses are cached per token for a short TTL.
A source outage contributes `UNAVAILABLE:<source>[:<code>]` to `degraded`; the values the
other sources answered are still returned, and a total outage is a response of nulls with
a reason rather than an error or invented numbers.

This read model is advisory: it never emits the risk gate's `verified` verdict and does not
by itself permit a buy. Buys stay gated until an owner-reviewed mapping from this evidence
to the gate is agreed. A liquidity lock counts as protection only when its duration is known
and positive; a reported lock without a duration leaves `lp_burned_or_locked` as `unknown`.
Negative counts from a provider and a pair timestamp in the future are reported as unknown
rather than clamped to zero.

`profile` carries an auto profile derived from that same response. Its `tags` name the
chain, the coin type (`major`, `meme`, `stablecoin`, `bridged`), the age band (`new` under
one hour, `young` under 24 hours, `established` after that), the LP state and the risk
band from the seven checks. A tag is written only with evidence: the chain comes from the
requested token, the stablecoin and major tags from the registered pricing stable and
native asset, the bridged and meme tags from an explicit label in the provider's name or
symbol, the age from an observed pair age and the risk from the checks. Missing evidence
leaves the tag null, never guessed. An unlocked LP also appears under `warnings`.
`default_exit_profile` names the built-in exit profile that matches the tags — `Stablecoin`,
`Majors swing`, `Fast meme` or `Standard` — and stays `Standard` when no type is known.
The profile is published as data, not a trade verdict. Agent tools can read it from this
response once they are registered on the metadata route; no agent tool reads that route in
this change.

### Metadata alerts

`POST /api/tokens/{chain}/{address}/alerts` stores a rule on one numeric metadata field.
The body names a `field` from the served response, a `direction` (`down` or `up`), a
`threshold_pct` between 0 and 100, one of the four `window` values and an `action`
(`notify` or `exit`). `GET` lists the rules on that token, `DELETE` removes one by id and
`GET .../alerts/fired` lists the alerts already raised, newest first. Repeating a rule
with the same terms returns the same row.

The API evaluates rules itself, so a closed browser does not stop them. Each pass fetches
one metadata response per watched token and records a sample only when the field has a
known value with an observation time inside the window. Two samples are needed before a
change can be measured; a source outage, a missing value, a zero baseline and an
observation older than the window all produce no sample and no alert. A rule fires once
per window and records a reason code, the before and after values and the time.

An `exit` rule never places an order. It arms the existing protection path for the held
position, and that path places the same reduce-only sell a manual exit uses; with no
position the alert still stands but no arm is created. The web form for these rules lives
on the Automate screen, not in this API.

### Market freshness

Every market read model — `/markets` rows, `/markets/stored` rows and the token header —
reports provenance from the one `MarketEvent` contract, never from the adapter that
happened to answer:

- `source` is the observation's `SourceRef` (`name`, `url`, `observed_at`).
- `age_seconds` is that source timestamp measured against the read clock, computed at read
  time and floored to whole seconds. It is `null` when the read has no usable source.
- `stale` is the contract's verdict on the same clock (`DEFAULT_STALENESS_SECONDS`, 60s),
  derived from the same floored age, so the number shown and the verdict always agree.

A row whose persisted source is blank or the writer's `unknown` sentinel has no
observation behind it: `source` is `null` and `age_seconds` and `stale` are `null` too, so
an unprovenanced row is never presented as fresh. A source dated further ahead than the
tolerated clock skew is likewise an unusable unknown (ADR-0036): its `age_seconds` and
`stale` are `null` rather than a fresh-looking zero. On `/markets/stored` this makes
`stale` nullable; `/markets` always has a discovery source. The token header keeps its
boolean `stale` field and adds `age_seconds`; a token with no source reports `stale: false`
and a null age, while a token dated beyond the tolerated skew reports `stale: true` and a
null age so it never reads as fresh.

`/quotes` requires `chain`, `token`, `side` (`buy` or `sell`) and `amount_usd`, with an
optional `quantity`. It returns the quote kind, route, price, fee and the same cost sheet
the journal records. A non-executable `paper_mark` is labelled as such.

### Candles

`GET /api/v1/tokens/{chain}/{address}/candles?timeframe=5m&limit=300` serves closed bars
from `market_candles`, oldest first. Supported timeframes are `1m`, `5m`, `15m`, `1h`,
`4h` and `1d`; `limit` is 1 to 1000 and defaults to 300. Prices and volumes are decimal
strings; unknown volume is `null`. The forming bar is never returned.

A `200` with an empty `candles` list carries `reason: "NO_POOL"` when the token has no
indexed pool or `reason: "CANDLES_EMPTY"` when the provider has no history. A chain
without a candle provider is `404 CANDLES_UNSUPPORTED_CHAIN`; a provider that reports no
series for an indexed pool is `404 CANDLES_NOT_FOUND`; an exhausted provider is `502
UPSTREAM_UNREACHABLE` with `retryable: true`. A chain outside the registry is `404
CHAIN_NOT_FOUND`.

The token page and the per-position detail page both render this series. The chart names
its source, age, stale state and reason; it never draws a fabricated line.

### Paper account and orders

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/paper/account` | read | Cash, equity, realized/unrealized PnL and composition |
| GET | `/api/v1/paper/wallets` | read | Paper wallets and the unallocated cash bucket |
| GET | `/api/v1/paper/positions` | read | One server-computed `PositionView` per open position |
| GET | `/api/v1/paper/orders?limit=&offset=` | read | Order attempts, including rejected orders and reasons, newest first |
| POST | `/api/v1/paper/orders` | trade | Submit one paper order |
| GET | `/api/v1/paper/fills?limit=&offset=` | read | Fills with quantity, price, notional and fee, newest first |
| GET | `/api/v1/paper/ledger?limit=&offset=&account=&kind=` | read | Append-only journal entries, newest first |
| GET | `/api/v1/paper/performance` | read | Paper performance summary and daily realized series |
| GET | `/api/v1/paper/attribution` | read | Per-token paper attribution |
| GET | `/api/v1/paper/limits` | read | Server limits in force for this account |
| GET | `/api/v1/paper/alerts` | read | Reconciliation, mark, rejection and kill-switch alerts |
| GET | `/api/v1/paper/reconciliation` | read | Journal, fill and order agreement checks |
| GET | `/api/v1/paper/approvals?status=&limit=` | read | Agent orders waiting for a person |
| GET | `/api/v1/paper/approvals/{approval_id}` | read | One approval and its decision |
| POST | `/api/v1/paper/approvals/{approval_id}/approve` | trade | Approve the stored order and execute it |
| POST | `/api/v1/paper/approvals/{approval_id}/reject` | trade | Reject the stored order with a reason |
| GET | `/api/v1/paper/automation` | read | This user's automation tier and disclosure |
| PUT | `/api/v1/paper/automation` | trade | Switch the tier; `full_auto` needs the acknowledgement |
| GET | `/api/v1/agent/buckets` | read | Every capped agent with its cap and ledger-derived deployment |
| GET | `/api/v1/agent/buckets/{agent_id}` | read | One agent's bucket |
| PUT | `/api/v1/agent/buckets/{agent_id}` | trade | Set an agent's cap; only its owner, only a person |
| GET | `/api/v1/paper/export/orders.csv` | read | CSV export |
| GET | `/api/v1/paper/export/fills.csv` | read | CSV export |
| GET | `/api/v1/paper/export/ledger.csv` | read | CSV export |

`POST /paper/orders` takes:

```json
{
  "chain": "base",
  "token_address": "0x...",
  "side": "buy",
  "amount_usd": "100.00",
  "idempotency_key": "a-unique-key"
}
```

It returns `201` with the stored order. A risk refusal is also a stored order, with
`status: "rejected"` and a comma-joined `reason`; it is not an HTTP error. The order row
is the record of the attempt. Example reasons: `ORDER_LIMIT`, `PAPER_MARK_LIMIT`,
`POSITION_LIMIT`, `MAX_OPEN_POSITIONS`, `DAILY_LOSS_LIMIT`, `INSUFFICIENT_CASH`,
`INSUFFICIENT_POSITION`, `PRICE_UNKNOWN`, `QUOTE_STALE`, `SNAPSHOT_STALE`,
`MARK_TIMESTAMP_FUTURE`,
`LIQUIDITY_UNKNOWN`, `LIQUIDITY_TOO_LOW`, `PAIR_AGE_UNKNOWN`, `PAIR_TOO_YOUNG`, `NO_ROUTE`,
`NO_SELL_ROUTE`, `PRICE_IMPACT_TOO_HIGH`, `PROFILE_LOOSENS_STRATEGY` and
`KILL_SWITCH_ARMED`.
`NO_SELL_ROUTE`, `PRICE_IMPACT_TOO_HIGH`, `KILL_SWITCH_ARMED` and
`AGENT_BUCKET_EXCEEDED`.

An order may name a risk profile (`risk_profile`, also spelled `trade_risk_profile` or
`profile`): any of `low`/`mid`/`high` is accepted, the deployment profile is only the
default, and an unknown name is a stored `PROFILE_UNKNOWN` rejection. The profile owns its
own order ceiling — `high` is $250 — and the profile's percent-of-equity, per-token and
slippage policy applies with it. `GET /paper/limits` reports that same effective ceiling in
`max_order_usd`, so the displayed limit is the one the gate enforces.

**Profile precedence, decided once.** The gate resolves exactly one profile per order
(`paper.resolve_order_profile`), in this order:

1. **The strategy's pinned profile** is the bound. When the order names a `strategy_id`
   whose row carries a profile, that profile applies — the request cannot replace it.
2. **A per-order `risk_profile` may only tighten it.** A profile tighter than the
   strategy's (or the same one) is accepted. A looser one is refused as a stored
   `PROFILE_LOOSENS_STRATEGY` rejection on an entry, so a strategy pinned to `low` can
   never be placed at `high` through the route or through a direct `paper.place_order`
   call. A sell is exempt: the bound is an entry gate and never traps an exit.
3. **`settings.trade_risk_profile`** is the default when neither names a profile. A
   strategy with no profile therefore follows the deployment settings, exactly as before.

The strategy row is read server-side, so attribution and policy come from the same fact:
the caller supplies neither the bound nor the actor.

The history reads (`/paper/orders`, `/paper/fills`, `/paper/ledger`) accept `offset`
alongside `limit` so history older than the newest page stays reachable. `offset` is
bounded to `10000`; a larger value is `422`, so a paging client cannot ask the database to
skip an unbounded number of rows.

`QUOTE_STALE` and `SNAPSHOT_STALE` mean a price was too old to trust: the venue quote and
the market mark respectively. `MARK_TIMESTAMP_FUTURE` means a timestamp ran further ahead
of the clock than the tolerated skew, which is a clock fault rather than fresh evidence.
None is ever zero-filled or carried forward — a stale source refuses to price, and the
order row is the record of the refusal. A stale mark refuses an *entry* with a persisted
`SNAPSHOT_STALE` rejection row (a deterministic data-quality refusal, so a retry does not
replay it); a transient `NO_ROUTE`/timeout still raises without claiming the key, so the
same idempotency key can retry.

A reduce-only exit is never trapped by a mark. It sizes from the held quantity, never from
a stale mark. On a chain with an executable venue the venue's fresh sell quote is the
exit's price. On a `paper_mark`-only chain there is no other price, so the exit settles at
the last observed mark rather than remain unsellable; that mark never values the account
(see `mark_status` below).

Every order, including a rejected one, carries an `actor` object recording who placed it.
The server sets it from the authenticated caller and never from the request body: `actor`
is a refused field on `POST /paper/orders` (`422`), so a client cannot claim an identity.

```json
{"actor": {"kind": "agent", "id": "3f6c…"}}
```

`kind` is `human` for the deployment token (addressed by its subject), `agent` for a
scoped agent key (addressed by the key id, so revoking and reissuing a key leaves past
orders attributed), or `strategy` for an order the engine placed (addressed by the
strategy id). `id` is `null` exactly when `kind` is `unknown`, which is what a row written
before the actor was recorded reports — it is never derived from another column after the
fact. A development process with no token has no caller, so its orders are `unknown`.

The same actor is copied onto every leg of the order's journal group, so
`GET /paper/ledger` and the ledger CSV report `actor_kind` and `actor_id` per entry
without joining back to the order. The genesis journal is `unknown`. A replay of an
idempotency key returns the original order and its original actor; a later caller cannot
re-attribute it.

### Agent orders wait for a person

Automation is a per-user setting with two tiers:

| Tier | Agent order |
|---|---|
| `manual` (default) | Stored and queued for a person; nothing fills until a person approves |
| `full_auto` | Fills through the normal path with no approval |

`GET /api/v1/paper/automation` returns the tier and the risk disclosure; a user with no
setting is `manual`. `PUT /api/v1/paper/automation` switches it, and **only a person may**
(the deployment token, recorded as `human`). The setting is bound to the authenticated
principal's owner (the deployment subject for a person, the key's subject for an agent),
never to the workspace: one user's `full_auto` does not authorize another user's orders.
Switching to `full_auto` requires
`{"tier": "full_auto", "acknowledge_risk": true}`: without the acknowledgement the request
is `422`, and with it the server appends a consent row naming the user, the disclosure
version and the moment. Returning to `manual` leaves that history in place
(`{"tier": "manual"}`). A `full_auto` setting whose consent row is missing (or is for an
older disclosure version) refuses an automated order closed as
`AUTOMATION_CONSENT_REQUIRED`; it is never silently read as `manual`.

The same gate covers automation that did not come from an agent key directly. A strategy
records the principal that created it: an order the engine places for an agent-created
strategy waits exactly like an agent order, while a strategy a person created is not
gated. A strategy whose creating principal predates this record is treated as automation
and fails closed; it never runs unattended by default.

Under `manual`, `POST /paper/orders` from an agent key answers `201` with the stored order
and `status: "pending_approval"`, `reason: "AWAITING_APPROVAL"`, plus `approval_id` and
`approval_status`. Nothing is journaled. The order is claimed by its idempotency key at
proposal time, so a retry from the same agent returns the same pending order.

```json
{
  "id": "…", "status": "pending_approval", "reason": "AWAITING_APPROVAL",
  "approval_id": "…", "approval_status": "pending",
  "actor": {"kind": "agent", "id": "3f6c…"}
}
```

An approval has one lifecycle, and every state names its next action:

| Status | Next action |
|---|---|
| `pending` | `approve_or_reject` |
| `approved` | `execute` (the single attempt a decision takes) |
| `rejected`, `expired`, `superseded`, `executed`, `failed` | `none` |

A pending approval expires after `EZCHAIN_APPROVAL_TTL_SECONDS` (300 by default); a read
reports it as `expired` without writing, and a decision on it transitions it and is
refused with `APPROVAL_EXPIRED`. A newer proposal from the same agent for the same chain,
token and side supersedes an older pending one. An unrecognised stored status is reported
as `failed`, never as pending.

The approver sees the server's own evidence, never agent-written text: `risk_decision`
carries the stage, the verdict, the structured reason codes, and the quote with its cost
sheet, captured when the order was gated. The stored `intent` is what executes.

`POST /paper/approvals/{id}/approve` (body `{"note": "…"}` optional) runs the stored intent
through the same `Intent → RiskDecision → Quote → Order → Fill → Journal` path. It cannot be
widened into a different trade, and the order keeps its original id and idempotency key. If
the gate refuses the order at execution, the approval ends `failed` with the order's reason
code. `POST /paper/approvals/{id}/reject` requires a `note`; the order is refused with
`APPROVAL_REJECTED` and the note is kept on the approval and in the order's reasons.
Decisions are attributed: `decided_by` names the person.

An agent key may read the queue; only a person may decide. Any other principal gets
`403 APPROVAL_REQUIRES_PERSON`, which is how an agent approving its own proposal is made
impossible. An expired approval and an already-decided one are `409 APPROVAL_EXPIRED` and
`APPROVAL_NOT_PENDING`; a missing one is `404 APPROVAL_NOT_FOUND`. If the queue cannot be
read, an agent's order is refused closed as `APPROVAL_STATE_UNREADABLE` instead of
filling.

An armed operator switch refuses every buy here, whoever places it, before the market read
and the quote; the rejected order row is the record of the attempt. Sells are not refused
by the switch: an exit can only reduce risk, so reduce-only sells still settle.

### An agent spends from its own capped bucket

An agent key's orders draw only from the cash its owner set aside for that agent. The cap
is **per agent**, keyed on the agent key id, not per workspace: one agent's spending never
consumes another agent's room.

`GET /api/v1/agent/buckets` returns every agent whose owner set a cap; an agent with no cap
is absent, which means "no bucket limit", not "a zero cap". `GET /api/v1/agent/buckets/{agent_id}`
returns one, `404 AGENT_BUCKET_UNKNOWN` when the agent has none.

The read is scoped to the caller. A person — or an open deployment where reads carry no
credential, which is the self-hosted default — sees every capped agent. An **agent key sees
its own row only**: its list holds that one bucket, and any other agent's id answers
`404 AGENT_BUCKET_UNKNOWN` — the same answer as an id that was never minted, so the refusal
does not itself disclose that another agent exists. That is how one compromised key is kept
from measuring the room its neighbours have left.

```json
{
  "agent_id": "3f6c…",
  "cap_usd": "250",
  "deployed_usd": "100",
  "available_usd": "150",
  "capped": true,
  "owner": "alice",
  "updated_at": "2026-11-14T10:00:00+00:00",
  "updated_by": {"kind": "human", "id": "deployment"},
  "mode": "paper"
}
```

`deployed_usd` is not stored: it is the net cash the agent's journal legs moved, replayed
from the append-only ledger (CONTRACT I1). `available_usd` is the cap minus that figure.

A cash leg is attributed to the bucket that **owns the position it settles**, never to
whoever placed the order. A buy opens shares for the placing agent's bucket; an exit credits
the bucket that already owns the shares, so a person closing an agent's position returns the
agent's cash and a protection arm whose actor is unknown does too. An agent selling a
position no bucket owns gets no credit, and a sale spanning two owners is left unattributed:
both directions keep the deployment high rather than invent room the bucket never had.

`PUT /api/v1/agent/buckets/{agent_id}` takes `{"cap_usd": "250"}`; it is the only settable
field, so a body cannot carry a balance or a different agent id. Only a person may set a
cap, and only the agent's own owner (the `api_keys.subject` the key was minted for). The
agent must already exist: a cap for an id with no key row is `404 AGENT_BUCKET_UNKNOWN`, so
nobody can pre-set a cap — least of all a zero one — on a key that has not been minted.
An agent key is refused `403 AGENT_BUCKET_REQUIRES_PERSON`, which is how an agent raising
its own cap is made impossible; a negative or absurd cap is `422 AGENT_BUCKET_CAP_INVALID`.

An order that would take the deployment past the cap is a stored rejection with
`AGENT_BUCKET_EXCEEDED`, refused **before the market read and the quote**. Its `reasons[0].detail`
carries the arithmetic in dollars:

```json
{"agent_id": "3f6c…", "cap_usd": "250", "deployed_usd": "200", "available_usd": "50",
 "requested_usd": "75", "fee_usd": "0", "worst_case_usd": "75"}
```

The gate is **entry-only**. Lowering a cap below what is already deployed refuses new buys
and never refuses a sell: an exit must still settle, because a cap that trapped a position
would be a worse failure than the overspend it prevents. The exit returns cash, which
brings the deployment back inside the cap. The fill fee counts as deployment, so the
in-window check uses notional plus fee as the worst case. Approving a queued agent order
re-enters the same path, so a cap lowered after the proposal refuses the execution. A
bucket state that cannot be read refuses `AGENT_BUCKET_UNREADABLE` rather than reading as
unlimited.

**The one gate order for a paper order.** Every gate is a gate *on* `place_order`, in this
order, and nothing is asked twice:

1. Idempotency replay and integrity (side, amount) — no network, no second fill.
2. The kill switch, **entry-only**, before the market read: `KILL_SWITCH_ARMED` /
   `KILL_SWITCH_UNAVAILABLE` for a buy; a sell is never refused.
3. The settlement wallet, entry-only: `WALLET_UNKNOWN` / `SETTLEMENT_ASSET_UNKNOWN`.
4. The trade-policy profile, resolved once from the strategy row and the request
   (`resolve_order_profile`): `PROFILE_UNKNOWN` / `PROFILE_LOOSENS_STRATEGY`.
5. The agent's bucket, **entry-only**, before the market read: `AGENT_BUCKET_EXCEEDED` /
   `AGENT_BUCKET_UNREADABLE` for a buy; a sell is never refused.
6. The market read and the quote. A stale mark refuses an entry with `SNAPSHOT_STALE`; a
   reduce-only exit sizes from the held quantity and still settles.
7. Inside the fill window: the kill switch is re-read (again entry-only), then the bucket is
   re-checked at the quoted notional plus fee, then the position replay and the quote-size
   checks.
8. The risk decision.
9. The **automation tier / approval queue**: an agent order, and a strategy order whose
   strategy an agent created (or whose provenance is unknown), is stored as
   `pending_approval` and queued under `manual` — nothing is journaled; an unreadable
   queue refuses `APPROVAL_STATE_UNREADABLE`, and an unconsented `full_auto` refuses
   `AUTOMATION_CONSENT_REQUIRED`. A strategy a person created is not gated.
10. Fill and journal.

Approving re-enters the same function with the stored intent, so steps 2–8 and 10 run again
(the trade keeps its original id and key) and step 9 is skipped because a person already
decided. Consent is therefore asked in exactly one place — the `PUT /paper/automation`
acknowledgement — and is never re-asked at placement. The executor's live-path
`AUTOMATION_CONSENT_REQUIRED` validates the same `AutomationSetting` for an unattended run,
so a `manual`-tier intent cannot reach a venue by the executor path either.


A fill journals a simulated fee: 30 bps of the notional by default on a `paper_mark`, or
the quote's own venue cost when that is larger. No money reaches a venue or network.

The idempotency key is unique. A retry with the same key returns the stored order; send a
new key for a new intent. What could not be computed is `null`: `equity_usd` and
`unrealized_usd` are withheld when any open mark is unknown, and the account payload
lists the unpriced positions instead of reporting a partial total as complete.

A position's `mark_status` is the server's verdict (`fresh`, `stale`, `unknown` or
`future`). An observation only modestly ahead of the clock is tolerated as `future`; one
further ahead than the skew bound reports `unknown` with no age, so a skewed or
malicious future observation cannot freeze a mark indefinitely. The age is `null`
whenever the status is `unknown`. Both `unknown` and `stale` fail closed: `mark_usd`,
`market_value_usd` and `unrealized_usd` are `null`, and `age_seconds` is withheld for
`unknown`, so no money number is ever derived from a mark the server will not vouch for,
and the account reports the position as unpriced rather than pricing it from an old or
frozen number. `source` is *not* withheld: it is the observation's provenance, not a money
number, and `GET /paper/alerts` needs it to name the source an alert is about. A position
whose row never had an observation reports `source: null`; a stale or unknown mark that
does have one keeps it.

`GET /paper/performance` and `GET /paper/attribution` apply that same policy. A mark the
account read refuses prices nothing on these surfaces either: `mark_usd`,
`market_value_usd`, `unrealized_usd`/`unrealized_pnl_usd` and `equity_usd` are `null`, the
row is reported as incomplete, and the equity series carries a `null` point for the gap
rather than interpolating or carrying the last known value forward. A mark is never
fresh on one read and stale on another.

`GET /paper/alerts` carries one code per derived condition, including
`POSITION_MARK_UNKNOWN`, `POSITION_MARK_STALE`, `POSITION_MARK_FUTURE` (a source clock
ahead of ours; `warning` beyond the tolerated skew, `info` within it),
`RECONCILIATION_FAILED`, `ORDERS_REJECTED`, `KILL_SWITCH_ACTIVE` and `PROVIDER_STALE` (one
per fresh→stale transition, keyed `(chain, token, kind)`). The transition state is
process-local: a restart re-raises once for a source that is still stale.

`GET /paper/account` and `GET /paper/wallets` are read-only. They never create genesis or
re-declare a missing wallet: bootstrap happens at boot and on `POST /paper/orders` only, so
a GET reports a missing wallet row as missing. A sell is an exit, not an entry: on a chain with no declared wallet, or a wallet that
declares a settlement asset other than USD, the fill still happens and its proceeds
settle to the settlement wallet. An identical buy is refused with
`WALLET_UNKNOWN` or `SETTLEMENT_ASSET_UNKNOWN`, naming the chain and, for an asset
mismatch, the asset the wallet declares.

`GET /paper/wallets` lists the declared wallets, settlement first, with the cash the
ledger settled to each. A final `unallocated` row (`id: null`, `chain: "unallocated"`,
`asset: "USD"`) holds cash whose attributed wallet id no longer has a row, so
`sum(balance_usd)` is a complete partition of `cash_usd` rather than a partial answer.

Every ledger entry reports `wallet_id`, the paper wallet that received its cash leg. It is
`null` on legs that are not cash (positions, the `fees:USD` expense, `pnl:realized:USD`
and `equity:genesis`). The no-risk funding top-up is cash: its `cash:USD` leg carries the
settlement wallet id because the shortfall is booked as settlement capital, while its
`funding:USD` contra leg carries none. A `null` is not backfilled: on a legacy cash row it means the row predates wallet
attribution, and the replay reports that cash in the settlement wallet.

Every ledger entry also reports `actor_kind` and `actor_id`, the principal that placed the
order its group belongs to. They are copied onto the legs when written and are `unknown`
with a `null` id for the genesis journal and for rows written before the actor was
recorded; a null is never attributed after the fact.

### Strategies

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/strategies` | read | User strategies and last run |
| POST | `/api/v1/strategies` | trade | Create a declarative, graph or plugin strategy |
| GET | `/api/v1/strategies/{strategy_id}` | read | Strategy detail |
| PATCH | `/api/v1/strategies/{strategy_id}` | trade | Pause, resume or change parameters |
| DELETE | `/api/v1/strategies/{strategy_id}` | trade | Delete the strategy and its run log |
| POST | `/api/v1/strategies/{strategy_id}/run` | trade | Evaluate now and return the decision |
| GET | `/api/v1/strategies/{strategy_id}/runs` | read | Decision log |
| GET | `/api/v1/strategies/{strategy_id}/performance` | read | Per-strategy paper performance |
| GET | `/api/v1/strategies/{strategy_id}/live-readiness` | read | Computed paper-gate evidence |

Strategy create and patch validate parameters against the strategy kind. A bad parameter
is `422` with `STRATEGY_PARAM_TYPE`, `STRATEGY_PARAM_RANGE`, `STRATEGY_PARAM_MISSING` or
`STRATEGY_PARAM_UNKNOWN`. An unknown strategy is `404 STRATEGY_NOT_FOUND`. `POST
/strategies/{strategy_id}/run` is an explicit manual request, so it evaluates exactly one
cycle even for a paused strategy (and even inside the strategy's interval) and leaves the
strategy paused: the pause gates automatic scheduling only. Resuming separately is what
re-enables the scheduler.

### Trade policy

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/trade-policy` | read | Profiles, their sizing fields, and each strategy's effective policy |
| GET | `/api/v1/trade-policy/preview?amount_usd=&equity_usd=&profile=` | read | Server sizing verdict for one proposed buy |
| PUT | `/api/v1/trade-policy/strategies/{strategy_id}` | trade | Set or clear a strategy's profile override |

The read model serves the five sizing fields the order gate reads — `min_order_usd`,
`max_order_usd`, `max_order_pct_of_equity`, `per_token_cap_usd` and `max_slippage_bps` —
with each value, range and description, plus the three `low`/`mid`/`high` profiles. The
values come from the same registry the gate applies, and the preview runs the gate's own
sizing resolver, so a verdict here is the verdict the order receives. Preview reasons are
`SIZE_BELOW_MIN`, `SIZE_ABOVE_MAX` and `EQUITY_UNKNOWN`; an unknown profile is
`PROFILE_UNKNOWN`.

A strategy may carry its own profile. `risk_profile: null` (or an empty PUT) inherits the
deployment default. A change that loosens a fund-affecting limit is refused as
`RISK_ACK_REQUIRED` unless the body carries `acknowledge_risk: true`, and every accepted
change appends a `TRADE_POLICY_UPDATED` entry to the strategy's run log. The entry records
the stored override before and after, the effective profile each resolved to, the
principal that made the change (`actor`) and whether the loosening was acknowledged
(`acknowledged`), so the run log is the whole decision.

The loosening test compares the enforced per-order ceiling, not profile names. With no
profile stored, the *before* side is the deployment's own `max_order_usd`, because a
strategy with no profile is already bounded by it. So on a deployment capped at $100 per
order, opting into `high` ($250) is a loosening and needs the acknowledgement; opting into
`low` ($50) or `mid` ($100) only adds gates and does not. Clearing an override is measured
the same way: it needs the acknowledgement when the deployment ceiling admits a larger
order than the profile being removed (for example clearing `high` on the default $1000
deployment ceiling), and not otherwise. Every other profile field only adds a gate — a
minimum size, a percent-of-equity ceiling and a per-token cap do not exist without a
profile, and `max_position_usd` / `max_price_impact_pct` keep applying beside one — so none
of them can be widened by a profile.

The engine passes the strategy's profile into the same `OrderRequest` the gate resolves,
and the gate also reads the strategy row itself, so a strategy cannot silently exceed the
profile's caps: a looser per-order profile is refused, never honoured (see **Profile
precedence** under paper orders).

### Graph and backtests

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/graph/catalogue` | read | Node catalogue and pin types |
| POST | `/api/v1/graph/validate` | read | Validation report; never places an order |
| POST | `/api/v1/graph/dry-run` | read | Evaluate against live context; never places an order |
| POST | `/api/v1/backtests` | trade | Run one graph or graph-strategy backtest |
| GET | `/api/v1/backtests?strategy_id=` | read | Stored backtest list, newest first |
| GET | `/api/v1/backtests/{backtest_id}` | read | One stored backtest |

A JSON graph object always returns `200` from `/graph/validate`, with `ok: false` and
`errors` when invalid. A missing or non-object `graph` is `422 STRATEGY_GRAPH_INVALID`.
The dry run returns the decision, trace and context with `mode: "DRY_RUN"`; an invalid
graph there is `422 STRATEGY_GRAPH_INVALID` with the report, and an unknown chain is `404
CHAIN_NOT_FOUND`.

A backtest stores its request, data source, fill model, fee and slippage assumptions and
metrics. An unknown id is `404 BACKTEST_NOT_FOUND`. Invalid input is `422
BACKTEST_INVALID`; a graph with no candles is `422 BACKTEST_NO_CANDLES`; more than 1000
bars is `422 BACKTEST_BARS_LIMIT`.

### Plugins and agents

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/plugins` | read | Installed plugin catalogue and validation issues |
| POST | `/api/v1/plugins/reload` | admin | Rescan plugin paths and entry points |
| GET | `/api/v1/plugins/{plugin_id}` | read | One manifest and installation metadata |
| POST | `/api/v1/plugins/{plugin_id}/validate` | read | Validate a parameter document |
| GET | `/api/v1/plugins/{plugin_id}/health` | read | Last worker/quarantine state |
| GET | `/api/v1/agent/capabilities` | read | Agent-facing capabilities and paper mode |
| GET | `/api/v1/agent/state` | read | One state document for agents |
| GET | `/api/v1/agent/keys` | admin | Key metadata; never a hash or token |
| POST | `/api/v1/agent/keys` | admin | Mint a scoped key; the token is shown once |
| DELETE | `/api/v1/agent/keys/{key_id}` | admin | Revoke a key immediately |

Plugin errors are `404 PLUGIN_NOT_FOUND` and `422 PLUGIN_VERSION_MISMATCH`,
`PLUGIN_NOT_CONFIGURED` or `PLUGIN_CHAIN_UNSUPPORTED`.
Minting a key with an unknown scope or no scopes is `422`; production without
`EZCHAIN_API_KEY_PEPPER` is `409 API_KEY_PEPPER_REQUIRED`.

### Paired devices

A remote surface such as a phone gets a narrow credential from a one-time code instead of
a copy of the deployment token. The code names the gateway origin, expires in five
minutes and redeems once; the device token is shown once and stored only as a hash.

| Method | Path | Auth | Purpose |
|---|---|---|---|
| POST | `/api/v1/devices/pairing-codes` | admin | Mint a one-time code; the code is shown once |
| POST | `/api/v1/devices/pair` | none | Redeem a code; the device token is shown once |
| GET | `/api/v1/devices` | admin | Paired devices; never a hash or token |
| GET | `/api/v1/devices/me` | device | The calling device's own record |
| DELETE | `/api/v1/devices/{device_id}` | admin | Revoke one device immediately |

The code request takes `scope` (`read`, `trade-paper` or `approve`), an optional `label`,
optional `strategy_ids` and `order_ids` bindings, and an optional `origin`. The response
carries `code`, `expires_at`, `gateway_origin` and a QR-able `pairing_uri`. Redemption
errors are `401 DEVICE_PAIRING_CODE_INVALID`, `401 DEVICE_PAIRING_CODE_EXPIRED` and
`409 DEVICE_PAIRING_CODE_REDEEMED`. A device outside its bindings is refused with
`403 DEVICE_RESOURCE_NOT_BOUND`, a verb outside its scope with `403 DEVICE_SCOPE_DENIED`,
and a revoked device is simply an invalid bearer token (`401`).

### Position protection

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/v1/protection/arms?status=&chain=&token_address=` | read | Arms for the account |
| POST | `/api/v1/protection/arms` | trade | Arm a stop-loss, trailing stop or take-profit |
| GET | `/api/v1/protection/arms/{arm_id}` | read | One arm and its state |
| GET | `/api/v1/protection/arms/{arm_id}/events?limit=` | read | Newest-first append-only arm event trail |
| PATCH | `/api/v1/protection/arms/{arm_id}` | trade | Edit an armed rule |
| POST | `/api/v1/protection/arms/{arm_id}/cancel` | trade | Cancel an arm |
| POST | `/api/v1/protection/arms/{arm_id}/evaluate` | trade | Run one evaluation tick |
| GET | `/api/v1/protection/profiles?chain=` | read | Manual and smart profiles |
| POST | `/api/v1/protection/profiles` | trade | Create a profile |
| GET | `/api/v1/protection/profiles/effective?chain=` | read | Effective profile for a chain |

Protection arms close through the same order path as a manual sell. In this release
live execution is shipped inert, so protection arms execute in paper until the owner
enables live. An unknown
arm or profile is `404 ARM_NOT_FOUND` or `PROFILE_NOT_FOUND`; a rule that cannot be edited
or cancelled in its current state is `409 ARM_NOT_EDITABLE` or `ARM_NOT_CANCELLABLE`;
invalid parameters are `422 PROTECTION_PARAM_*` or `PROFILE_PARAM_*`. A process whose
composition root did not wire the order executor fails at startup; there is no placeholder
executor and no 503-shaped stand-in.


## Route index (generated)

Every public route in the OpenAPI document, generated from the code by `python tools/gen-api-doc.py`.
The sections above add detail and examples; this table is the completeness check.

<!-- BEGIN GENERATED API ROUTES -->

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/api/tokens/{chain}/{address}/alerts` | read | The caller's own rules on one token, never another owner's |
| POST | `/api/tokens/{chain}/{address}/alerts` | trade | Persist one rule for the caller. A repeated rule with the same terms returns the row |
| GET | `/api/tokens/{chain}/{address}/alerts/fired` | read | Alerts the caller's own rules already raised, newest first. Missing data never appears |
| DELETE | `/api/tokens/{chain}/{address}/alerts/{rule_id}` | trade | Remove a rule the caller owns; another owner's rule is never removed |
| GET | `/api/tokens/{chain}/{address}/metadata` | read | Market, liquidity, holders, per-window activity and safety checks for one token |
| GET | `/api/v1/agent/buckets` | read | Every agent whose owner set a cap, with the deployment replayed from the ledger |
| GET | `/api/v1/agent/buckets/{agent_id}` | read | One bucket. Another agent's id and a never-minted id answer identically |
| PUT | `/api/v1/agent/buckets/{agent_id}` | trade | Set one agent's cap. Only the agent's owner, and only a person, may |
| GET | `/api/v1/agent/capabilities` | read | What an agent may do on this deployment, before it calls a single tool |
| POST | `/api/v1/agent/chat` | trade | One model turn with its token use and cost, when the provider reports them |
| GET | `/api/v1/agent/keys` | admin | Operator view. Hashes and plaintext are never returned |
| POST | `/api/v1/agent/keys` | admin | Mint a scoped key. The plaintext token is shown once and never stored |
| DELETE | `/api/v1/agent/keys/{key_id}` | admin | Revoke Agent Key |
| GET | `/api/v1/agent/models` | read | The selectable models, each marked free, your key or paid. Never holds a key |
| GET | `/api/v1/agent/permission-decisions` | read | Read Decisions |
| GET | `/api/v1/agent/permission-mode` | read | Read Mode |
| PUT | `/api/v1/agent/permission-mode` | trade | Change Mode |
| GET | `/api/v1/agent/pin` | read | Whether a PIN is set. The hash is never returned, and no digit is hinted at |
| PUT | `/api/v1/agent/pin` | trade | Set or replace the caller's PIN. A person only; replacing proves the current one |
| DELETE | `/api/v1/agent/pin` | trade | Clear the caller's PIN after proving it. A person only |
| GET | `/api/v1/agent/state` | read | One bounded snapshot: mode, account, positions, strategies, plugins, risk |
| POST | `/api/v1/alerts/evaluate` | trade | Evaluate enabled rules (or one rule) against the latest market snapshots |
| GET | `/api/v1/alerts/history` | read | List History |
| GET | `/api/v1/alerts/rules` | read | List Rules |
| POST | `/api/v1/alerts/rules` | trade | Create Rule |
| GET | `/api/v1/alerts/rules/{rule_id}` | read | Get Rule |
| PATCH | `/api/v1/alerts/rules/{rule_id}` | trade | Update Rule |
| DELETE | `/api/v1/alerts/rules/{rule_id}` | trade | Delete Rule |
| GET | `/api/v1/backtests` | read | List Backtests |
| POST | `/api/v1/backtests` | trade | Create Backtest |
| GET | `/api/v1/backtests/{backtest_id}` | read | Get Backtest |
| GET | `/api/v1/chains` | read | Chains |
| GET | `/api/v1/devices` | admin | The operator view. A scoped key sees only the devices its own subject paired |
| GET | `/api/v1/devices/me` | read | A paired device's own record: label, scope, bindings and timestamps |
| POST | `/api/v1/devices/pair` | read | Redeem a code once. The device token is returned here and never again |
| POST | `/api/v1/devices/pairing-codes` | admin | Mint a single-use code. The code is shown once and never stored in plaintext |
| DELETE | `/api/v1/devices/{device_id}` | admin | Revoke one device. Its next request and next stream connection are refused |
| GET | `/api/v1/discovery/filter-presets` | read | List Filter Presets |
| POST | `/api/v1/discovery/filter-presets` | trade | Create Filter Preset |
| DELETE | `/api/v1/discovery/filter-presets/{preset_id}` | trade | Delete Filter Preset |
| GET | `/api/v1/discovery/new-pairs` | read | The new-pairs feed for one chain, or every registered chain |
| GET | `/api/v1/graph/catalogue` | read | The one node table the editor renders. Read-only and deterministic |
| POST | `/api/v1/graph/dry-run` | read | Evaluate one tick against live data. Never places an order |
| POST | `/api/v1/graph/validate` | read | Compile a document |
| GET | `/api/v1/live/account` | read | The live book alone. It stays readable after a return to paper |
| GET | `/api/v1/live/executions/{order_id}` | read | One order's state after any restart; an id this principal does not own is unknown |
| POST | `/api/v1/live/orders` | trade | Send one confirmed order. The answer is what the ledger and the outbox prove |
| POST | `/api/v1/live/orders/prepare` | trade | Build, simulate and hold the exact unsigned bytes the wallet is asked to sign |
| GET | `/api/v1/live/orders/{order_id}` | read | Read the mode-tagged status; a paper read can never answer for a live order |
| POST | `/api/v1/live/orders/{order_id}/submit` | trade | Submit the wallet's answer; only a verified one can reach a venue or the journal |
| POST | `/api/v1/live/quote` | trade | Price a live trade for the confirm step. Nothing is built, signed or sent |
| GET | `/api/v1/markets` | read | Markets |
| GET | `/api/v1/markets/overview` | read | What this process can see right now, one row per registered chain |
| GET | `/api/v1/markets/stored` | read | Market Stored |
| GET | `/api/v1/paper/account` | read | The paper account as a pure ledger projection |
| GET | `/api/v1/paper/alerts` | read | Derived operator alerts. Empty list means the account is clean |
| GET | `/api/v1/paper/approvals` | read | The queue, newest first. An agent key may read it; it shows who decided what |
| GET | `/api/v1/paper/approvals/{approval_id}` | read | Get Approval |
| POST | `/api/v1/paper/approvals/{approval_id}/approve` | trade | Approve the stored order and execute it, through the normal paper path |
| POST | `/api/v1/paper/approvals/{approval_id}/reject` | trade | Refuse the stored order with the person's own reason |
| GET | `/api/v1/paper/attribution` | read | Per-token realized PnL and its share of absolute realized PnL |
| GET | `/api/v1/paper/automation` | read | This user's automation tier. A new user is ``manual``: agent orders wait |
| PUT | `/api/v1/paper/automation` | trade | Switch the tier. Only a person may, and ``full_auto`` needs the acknowledgement |
| GET | `/api/v1/paper/export/fills.csv` | read | Export Fills |
| GET | `/api/v1/paper/export/ledger.csv` | read | Export Ledger |
| GET | `/api/v1/paper/export/orders.csv` | read | Export Orders |
| GET | `/api/v1/paper/fills` | read | Newest-first fills. ``offset`` pages past the newest ``limit`` rows |
| GET | `/api/v1/paper/ledger` | read | Newest-first journal slice, filterable by account and kind, pageable by offset |
| GET | `/api/v1/paper/limits` | read | The risk limits the UI may show, plus the persisted operator switch |
| GET | `/api/v1/paper/orders` | read | Newest-first orders. ``offset`` pages past the newest ``limit`` rows |
| POST | `/api/v1/paper/orders` | trade | Create Order |
| POST | `/api/v1/paper/orders/{order_id}/cancel` | trade | Cancel a resting limit order. A final or in-flight order is left alone |
| POST | `/api/v1/paper/orders/{order_id}/match` | trade | Evaluate one resting limit order against the current market |
| GET | `/api/v1/paper/performance` | read | PAPER cash, equity, realized/unrealized PnL, trade counts and daily realized |
| GET | `/api/v1/paper/positions` | read | Positions |
| GET | `/api/v1/paper/reconciliation` | read | Read-only proof that the journal, fills and orders agree |
| GET | `/api/v1/paper/wallets` | read | Every paper wallet with the cash the ledger has settled to it |
| GET | `/api/v1/plugins` | read | List Plugins |
| POST | `/api/v1/plugins/install` | trade | Validate a local folder's manifest, then add it to the catalogue. No import, no fetch |
| POST | `/api/v1/plugins/reload` | admin | Rescan installed entry points and configured paths, then retire live workers |
| GET | `/api/v1/plugins/{plugin_id}` | read | Get Plugin |
| GET | `/api/v1/plugins/{plugin_id}/capabilities` | read | Plugin Capabilities |
| POST | `/api/v1/plugins/{plugin_id}/disable` | trade | Disable Plugin |
| POST | `/api/v1/plugins/{plugin_id}/enable` | trade | Enable Plugin |
| GET | `/api/v1/plugins/{plugin_id}/health` | read | Plugin Health |
| GET | `/api/v1/plugins/{plugin_id}/limits` | read | The limits the host will enforce, not a request the plugin may widen |
| GET | `/api/v1/plugins/{plugin_id}/logs` | read | Bounded diagnostics from this plugin's own strategy runs, newest first |
| POST | `/api/v1/plugins/{plugin_id}/validate` | read | Validate and default a configuration without creating a strategy |
| GET | `/api/v1/protection/arms` | read | List Arms |
| POST | `/api/v1/protection/arms` | trade | Create Arm |
| POST | `/api/v1/protection/arms/set` | trade | Store one screen's exit set for one position in one transaction (#870) |
| GET | `/api/v1/protection/arms/{arm_id}` | read | Get Arm |
| PATCH | `/api/v1/protection/arms/{arm_id}` | trade | Patch Arm |
| POST | `/api/v1/protection/arms/{arm_id}/cancel` | trade | Cancel Arm |
| POST | `/api/v1/protection/arms/{arm_id}/evaluate` | trade | One engine tick for one arm, through the same OrderExecutor the loop uses |
| GET | `/api/v1/protection/arms/{arm_id}/events` | read | Newest first. The trail is read-only; there is no event mutation route |
| GET | `/api/v1/protection/profile-drafts` | read | List Profile Drafts |
| POST | `/api/v1/protection/profile-drafts` | trade | Record an agent's proposed profile; save it only when the mode and policy allow |
| GET | `/api/v1/protection/profile-drafts/policy` | read | Whether an agent may save a drafted profile without the person, in auto |
| PUT | `/api/v1/protection/profile-drafts/policy` | trade | Put Profile Draft Policy |
| GET | `/api/v1/protection/profile-drafts/{draft_id}` | read | Get Profile Draft |
| POST | `/api/v1/protection/profile-drafts/{draft_id}/approve` | trade | Approve Profile Draft |
| POST | `/api/v1/protection/profile-drafts/{draft_id}/reject` | trade | Reject Profile Draft |
| GET | `/api/v1/protection/profiles` | read | Built-in smart profiles first, then the person's saved ones, newest first |
| POST | `/api/v1/protection/profiles` | trade | Create Profile |
| GET | `/api/v1/protection/profiles/effective` | read | The profile that applies to one coin, the smart pick beside it, and why |
| PATCH | `/api/v1/protection/profiles/{profile_id}` | trade | Patch Profile |
| DELETE | `/api/v1/protection/profiles/{profile_id}` | trade | Delete Profile |
| GET | `/api/v1/provider-keys` | admin | Metadata for every key in this workspace. Fingerprints only, never the key |
| POST | `/api/v1/provider-keys` | admin | Store a user-supplied key and return its fingerprint, not the key |
| DELETE | `/api/v1/provider-keys/{key_id}` | admin | Revoke Provider Key |
| GET | `/api/v1/quotes` | read | Quote |
| GET | `/api/v1/risk/checks` | read | The effective warn \| stop mode for every choice limit in this build |
| PUT | `/api/v1/risk/checks` | trade | Persist one person's mode for the named limits and return the effective rows |
| GET | `/api/v1/signals/movers` | read | The ranked movers for one window and one direction |
| GET | `/api/v1/strategies` | read | List Strategies |
| POST | `/api/v1/strategies` | trade | Create Strategy |
| GET | `/api/v1/strategies/{strategy_id}` | read | Get Strategy |
| PATCH | `/api/v1/strategies/{strategy_id}` | trade | Patch Strategy |
| DELETE | `/api/v1/strategies/{strategy_id}` | trade | Delete Strategy |
| POST | `/api/v1/strategies/{strategy_id}/arm` | trade | A person's arming decision: limits, evidence and the exact strategy approved |
| DELETE | `/api/v1/strategies/{strategy_id}/arming` | trade | A person revokes the arming; the strategy stops scheduling in the same write |
| GET | `/api/v1/strategies/{strategy_id}/live-readiness` | read | Paper-gate evidence for an owner decision. This endpoint never promotes |
| GET | `/api/v1/strategies/{strategy_id}/performance` | read | PAPER performance from this strategy's own fills, never the whole account |
| POST | `/api/v1/strategies/{strategy_id}/run` | trade | Run one cycle now, at the owner's explicit request |
| GET | `/api/v1/strategies/{strategy_id}/runs` | read | Strategy Runs |
| GET | `/api/v1/stream/{session_id}` | read | Tail a session's trace as Server-Sent Events |
| GET | `/api/v1/system/agent-control` | read | The operator's stop signal for running agent sessions, with its attribution |
| POST | `/api/v1/system/agent-control` | admin | Arm or release the signal every running session reads before its next call |
| GET | `/api/v1/system/build-source` | read | Signed-provenance verdict for this installation, with the reason for a refusal |
| GET | `/api/v1/system/kill-switch` | read | Operator switch with one settable global level. Persisted in ``system_flags`` |
| POST | `/api/v1/system/kill-switch` | admin | Arm or release the switch |
| GET | `/api/v1/system/ops` | read | The four operational families as one read model for the ops page |
| GET | `/api/v1/tokens/{chain}/{address}` | read | Token |
| GET | `/api/v1/tokens/{chain}/{address}/candles` | read | Closed OHLCV history for one token, oldest bar first |
| GET | `/api/v1/trade-policy` | read | Every profile, its fields, and each strategy's effective policy |
| GET | `/api/v1/trade-policy/preview` | read | Check one proposed buy against a profile with the order gate's resolver |
| POST | `/api/v1/trade-policy/preview` | trade | Check a ticket sized by USD, equity percent or risk to the stop |
| PUT | `/api/v1/trade-policy/strategies/{strategy_id}` | trade | Set or clear one strategy's profile, with acknowledgement at a loosening |
| GET | `/api/v1/vault/identities` | read | The caller's signing identities: which public key signs, and under what policy |
| POST | `/api/v1/vault/keys/revoke` | admin | Stop the active signing key from signing, with no replacement |
| POST | `/api/v1/vault/keys/rotate` | admin | Replace the active signing key; the old handle stops signing in the same step |
| GET | `/api/v1/vault/live-readiness` | read | Every check the live switch reads. A failed check is named, never summarised |
| POST | `/api/v1/vault/live/switch` | trade | Ask to go live or return to paper. Live is granted only when every check passes |
| GET | `/api/v1/vault/rotation` | read | The durable audit history, newest first. It carries fingerprints, never keys |
| GET | `/api/v1/vault/signer` | read | The local signer: locked or not, its public address, and what it may sign alone |
| GET | `/api/v1/watchlist` | read | List Watchlist |
| POST | `/api/v1/watchlist` | trade | Add once. A repeat returns the same row with the same 200, never a duplicate |
| DELETE | `/api/v1/watchlist` | trade | Remove From Watchlist |
| GET | `/health` | public | Compatibility health endpoint: 503 when the database is down |
| GET | `/healthz` | public | Liveness: the process is up. Never touches the database |
| GET | `/metrics` | public | Prometheus text exposition with bounded labels. No third-party dependency |
| GET | `/readyz` | public | Readiness: database reachable and schema exactly at the Alembic head |

<!-- END GENERATED API ROUTES -->

## What the API does not expose

There is no route that accepts a private key. The `/api/v1/live` routes answer 503 in this
release, because no live service is composed. None of them can switch live on: the mode is derived from the
signed gate record on every call, and the executor is inert in this release. There is no
fiat on-ramp, withdrawal or copy-trading route. The
agent surface has no live order tool; its mutation tools are limited to paper orders and hidden unless
the MCP server is started with writes enabled. Live is a first-class mode, off by default,
and enabled only by a signed gate record for this build; the live executor is shipped
inert in this release.
