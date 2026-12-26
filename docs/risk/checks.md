# Risk checks — what refuses, what warns

Decision 3 of `docs/OWNER-DECISIONS-2026-11-30.md` in the company workspace splits the checks on
an order into two kinds. An **integrity** check protects the user from software that is
wrong: an unknown price, a stale mark, a missing quote, an idempotency conflict, a kill switch, a
key or a mode mismatch. Those stay refusals, exactly as
[`../CONTRACT.md`](../CONTRACT.md) and SAFETY.md §4 require. A **choice** check second-guesses a
decision the user is entitled to make: how much to trade, how much of the book one token may be,
how much slippage to accept, how young a token may be, or how much loss to take in a day. Those
warn where the user acts and then let the order proceed on the normal 650 ms hold. An agent, a
strategy or a plugin never passes a choice limit: the same finding refuses their order.

Each choice check has one `warn | stop` setting for the person; it is saved per user through
`PUT /api/v1/risk/checks` and read by the order gate for the actor the server proved. A missing
row means `warn`, and an unreadable row holds every choice limit at `stop`. Only a person may
write these rows: an agent key shares the user it acts for, so a scoped key that could write
them would be able to lower the limit that binds it, and the write is refused with
`RISK_LIMIT_REQUIRES_PERSON` (403) before any row is touched. Automation has no row: every
choice finding refuses an agent, a strategy or a plugin whatever a person saves, and the write
body has no agent field that could lower that limit.

The `mode` column carries a database `CHECK (mode IN ('warn', 'stop'))`. The read path already
fails closed — an unknown or blank mode raises and the caller holds every choice limit at
`stop` — so a row written around the API cannot loosen a gate. What it can do is turn every
one of that person's toggles to `stop` with only a logged error and no signal in the UI; the
constraint is there so the honest failures are corruption, not a writer with a typo.

This table is the inventory of every refusal the risk path, the order service and the web can
produce today. Each Python code has one permanent meaning in
[`../REASON-CODES.md`](../REASON-CODES.md); the two `WEB_*` codes come from the typed client, which
cannot read the server. The class here says how a finding is handled, not what it means. Codes that do not exist yet in the taxonomy are not invented: the last section
names the decision-3 categories with no check in this build.

## 1. Core risk gate — `ezchain_core/risk.py`

| Reason code | Class | Why |
|---|---|---|
| `INVALID_SIDE` | integrity | A side outside buy and sell cannot be routed; it is a malformed intent, not a preference. |
| `INVALID_AMOUNT` | integrity | A zero or negative size cannot be priced or journaled. |
| `MISSING_RISK_INPUTS` | integrity | There is no snapshot and no exit quote, so any verdict would guess a number. |
| `PRICE_UNKNOWN` | integrity | No usable mark exists; unknown is never zero. |
| `LIQUIDITY_UNKNOWN` | integrity | Pool liquidity could not be read, so a size cannot be proven against a floor. |
| `SNAPSHOT_STALE` | integrity | The mark is older than its own freshness budget. |
| `QUOTE_STALE` | integrity | The executable quote is older than its budget. |
| `MARK_TIMESTAMP_FUTURE` | integrity | An observation dated ahead of the clock is a clock fault, never fresh evidence. |
| `NO_PAIR` | integrity | There is no market pair to trade. |
| `PAIR_AGE_UNKNOWN` | integrity | The pair's creation time could not be read; an unknown age is not an old age. |
| `EQUITY_UNKNOWN` | integrity | Equity could not be read, so a percentage cap has nothing to size against. |
| `EXIT_NO_ROUTE` | integrity | An exit has no executable route, so the position would be trapped. |
| `NO_SELL_ROUTE` | integrity | No sell route is executable for this token. |
| `NO_ROUTE` | integrity | No route of any kind was found. |
| `PAPER_MARK_LIMIT` | integrity | A paper mark is a settlement price, not an executable quote; it may not price a large entry. |
| `ORDER_LIMIT` | choice | The absolute per-order cap is a limit on the user's own size. |
| `SIZE_BELOW_MIN` | choice | The ticket is under the profile's minimum size. |
| `SIZE_ABOVE_MAX` | choice | The ticket is over the profile's maximum size or percentage of equity. |
| `POSITION_LIMIT` | choice | The order would breach a per-token or total position cap. |
| `MAX_OPEN_POSITIONS` | choice | The account already holds the allowed number of positions. |
| `DAILY_LOSS_LIMIT` | choice | Realized loss today reached the user's own daily stop. |
| `PRICE_IMPACT_TOO_HIGH` | choice | The quote's impact is above the slippage ceiling the user set. |
| `LIQUIDITY_TOO_LOW` | choice | The pool is below the user's liquidity floor; thin and new tokens are a preference, not a bad read. |
| `PAIR_TOO_YOUNG` | choice | The pair is younger than the age the user is willing to trade. |
| `SAFETY_UNVERIFIED` | choice | The feed has no positive verified safety evidence: missing, unknown and flagged all mean the token has not been proven safe. Honeypot and rug signals are the owner's named example of a choice check, so the person is warned and may proceed while automation is refused. |
| `CONCENTRATION_LIMIT` | choice | The position plus this order would be more than the configured share of equity in one token. |
| `SINGLE_ASSET_SHARE` | choice | This one order would be more than the configured share of equity. |
| `PRIORITY_FEE_BOUND` | choice | The quoted fee is above the configured ceiling for one order. |
| `HONEYPOT_RUG_RISK` | choice | The safety feed flags the token as a honeypot, a rug or otherwise unsafe to buy. |
| `NEW_OR_ILLIQUID_TOKEN` | choice | The pair is younger or thinner than the configured new-token floor. |
| `HIGH_RISK_TAGS` | choice | The safety feed attaches high-risk tags to this token. |
| `MISSING_STOP` | choice | A new position would be opened without a stop. |
| `UNUSUAL_HOURS` | choice | The order is outside the person's configured trading hours, compared as UTC hours on the UTC clock (a window may wrap midnight). |

`PAPER_PRICE_CAPPED` is a note and not a check: it refuses nothing. A paper quote more than 1%
better than a fresh market price fills at the market price
([ADR-0063](../DECISIONS.md)), because a real order would not get that gain. It is not applied
to live orders.

`PRICE_SOURCES_DISAGREE` is an integrity check on paper and live orders
([ADR-0064](../DECISIONS.md)). When the quote and a fresh market price are more than twice
apart, one of them is wrong, so a buy is refused in both directions, in the one gate both modes
run. A sell is never refused for a quote far *below* the market: a collapsing token can still be
sold. One far *above* it is refused in paper, which would book a gain nobody received, and not for
a live exit, which receives what the chain pays. The market price itself comes only from a pool against an asset the registry knows; without one, price and
liquidity are unknown and a buy is refused with `LIQUIDITY_UNKNOWN`.

A CEX spot pair gets its evidence from the venue itself (owner decision, 6 Dec 2026): the
pair's `exchangeInfo` entry with status `TRADING` is `verified`, with source `binance-listing`
and the moment the entry was read. Evidence past its freshness budget, a future-dated read, an
entry that is not `TRADING` and a missing entry are all `unknown` — never a pass — so a
testnet order on a listed pair reaches its own integrity refusal (`NOT_FOUND`,
`SIZE_BELOW_MIN`, `KILL_SWITCH_ACTIVE`) instead of stopping at `SAFETY_UNVERIFIED`. DEX tokens
are unchanged and still need their own evidence (`#667`). The rule lives in
`tools/testbench/binance.py` (`listing_safety`), not in `risk.py`: the gate still accepts only
`status == "verified"` and this is one more producer of that verdict.

Reduce-only exits are exempt from every entry gate in this table. Quote freshness, a positive
executable price and a route still refuse an exit, because those are integrity facts and a stop
that cannot settle is not a stop.

## 2. Order service and API edge — `ezchain_api/services/paper.py`, `routers/paper.py`

| Reason code | Class | Why |
|---|---|---|
| `IDEMPOTENCY_CONFLICT` | integrity | The same key named a different order; a replay would move money twice. |
| `POSITION_CHANGED` | integrity | The position moved between pricing and submission. |
| `INSUFFICIENT_POSITION` | integrity | A sell asks for more than the ledger holds. |
| `WALLET_UNKNOWN`, `SETTLEMENT_ASSET_UNKNOWN` | integrity | A buy has no wallet that settles its chain and ledger asset. |
| `KILL_SWITCH_ARMED`, `KILL_SWITCH_ACTIVE`, `KILL_SWITCH_UNAVAILABLE` | integrity | The operator switch is on or cannot be read; no new risk may be taken. |
| `PROFILE_UNKNOWN`, `PROFILE_LOOSENS_STRATEGY` | integrity | The requested profile is unknown or would loosen a strategy's bound. |
| `INSUFFICIENT_CASH`, `TOPUP_CAP_REACHED` | integrity | The wallet cannot fund the buy, or the paper shortfall is larger than the funded cap. |
| `AGENT_BUCKET_UNREADABLE` | integrity | An agent's bucket could not be read, so its budget is unknown. |
| `AGENT_BUCKET_EXCEEDED` | integrity | The agent's own budget is spent. It is not a person's choice limit: `buckets.check` returns immediately when no agent is named, so a person's order never reaches this code, and the agent is refused whatever a person's settings say. |
| `APPROVAL_STATE_UNREADABLE`, `APPROVAL_INTENT_INVALID` | integrity | The approval queue or its stored intent could not be read. |
| `APPROVAL_EXPIRED`, `APPROVAL_NOT_PENDING`, `APPROVAL_SUPERSEDED`, `APPROVAL_REQUIRES_PERSON`, `APPROVAL_DECISION_NOTE_INVALID` | integrity | The approval lifecycle is a gate on the order path, not a user preference. |
| `AUTOMATION_CONSENT_REQUIRED`, `AUTOMATION_TIER_UNKNOWN` | integrity | Unattended trading needs provable consent and a known tier. |
| `CHAIN_NOT_FOUND` | integrity | The chain is not in the capability registry. |
| `SHORTFALL_FUNDED` | outcome | The paper shortfall was funded; this is recorded, not refused. |
| `AWAITING_APPROVAL` | outcome | An agent order waits for a person; no money has moved. |

## 3. Trade policy and web — `ezchain_api/services/trade_policy.py`, `apps/web`

| Reason code | Class | Why |
|---|---|---|
| `POLICY_INVALID` | integrity | A stored policy would not validate; the UI must not render a limit the gate cannot enforce. |
| `STRATEGY_NOT_FOUND` | integrity | The strategy row named by the request does not exist. |
| `RISK_ACK_REQUIRED` | integrity | A strategy setting needs an explicit acknowledgement before it is saved. It is raised on the settings write, not on an order, so it is a gate on a change to a bound, not a warning on a trade. |
| `SIZE_BELOW_MIN`, `SIZE_ABOVE_MAX`, `POSITION_LIMIT`, `EQUITY_UNKNOWN` | as above | The preview uses the same sizing helper as the order gate, so the ticket and the order cannot disagree. |
| `WEB_ERROR`, `WEB_MODE_INVALID` | integrity | The web could not read the server or its own mode is invalid; it shows the reason instead of a number. |

The web renders integrity findings where they occur and never turns one into a dismissible notice.
Choice findings use the one `Warning` presentation from the approval card risk rows and toast
styles; the normal hold is the only confirmation.

## 4. Discovery safety — `ezchain_adapters/safety.py`, `ezchain_api/services/discovery.py`

A row's safety verdict is an entry signal on the new-pairs feed, and decision 3 makes it a
choice check: the person is warned and may still trade, automation is refused. The feed carries
the reason code in `trade_warning`; the client shows it where the Trade action sits and the
standard hold is the only confirmation.

| Reason code | Class | Why |
|---|---|---|
| `SAFETY_FLAGGED` | choice | A source found positive evidence the token is unsafe: a live mint authority, a honeypot, unlocked liquidity. The evidence is a token signal, so it warns the person and refuses automation. |
| `SAFETY_UNKNOWN` | choice | A safety check could not answer. Missing evidence is not a pass: the person is warned, automation is refused. |
| `SAFETY_CHECK_DEFERRED` | choice | The read's safety budget ended before this row. It is a bound on our traffic, not evidence about the token, so it warns the person and refuses automation. |
| `SAFETY_NOT_IMPLEMENTED` | integrity | No safety source is configured, so there is no token signal to warn about. Every caller is refused. |
| `SAFETY_VERIFIED` | outcome | Every named check passed; no warning is owed and automation may trade. |

## 5. Decision-3 categories with no check in this build

Missing stops still have no check of their own: the order model carries no stop, so
`MISSING_STOP` can only be emitted by a caller that supplies `NamedChoiceFacts.has_stop`.
Every other category named in decision 3 now has a taxonomy row and a check in
`named_choice_reasons`, driven by `RiskLimits` thresholds that are off until a deployment
sets them. A check whose fact is unknown emits nothing: unknown is not a warning.
