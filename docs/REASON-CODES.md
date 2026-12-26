# REASON CODES — the stable failure vocabulary

One code, one meaning, one home. Every failure that can block or move money is named
here, and the list is hand-maintained and test-checked against every emission site in a
single module:
[`packages/core-py/src/ezchain_core/reason_codes.py`](../packages/core-py/src/ezchain_core/reason_codes.py).
The API, the executor, the engine, the adapters and the web UI all read that module (or
the derived registries it exports) instead of re-typing a literal. A drift guard fails the
suite when a code is emitted anywhere without a row here, so this document cannot fall
behind the code.

**Scale:** 415 codes across 17 categories, 6 layers.

---

## 1. The stability promise

| Promise | Detail |
|---|---|
| A code string is permanent | `QUOTE_STALE` is `QUOTE_STALE` in every release. Never renamed, never re-used for a different failure. |
| A code's meaning is permanent | If the meaning changes, it is a new code. Two meanings never share one string. |
| A code is never removed | A retired failure keeps its row. Persisted `order.reason` values and log lines outlive the code that wrote them. |
| `message` may change | Display text is not the contract. Compare on `code`, never on `message`. |
| New codes are additive | Adding a code is a non-breaking change. A client that meets an unknown code renders it verbatim (see §6). |

The code is the contract. Everything else — the message, the severity, the HTTP status —
may be corrected within a release. Anything that consumes a code must branch on the string
and must tolerate a code it has never seen.

---

## 2. The mechanism

The taxonomy is a module, not a spreadsheet:

- `ReasonSpec` is one frozen record per code: `code`, `category`, `layer`, `source`,
  `summary`, `message`, `http_status`, `retryable`, `severity`.
- `REASON_CODES` is the registry: `dict[str, ReasonSpec]`, keyed by code.
- The older registries are **derived, not duplicated**: `RISK_REASON_MESSAGES`,
  `VAULT_REASONS` and `BINDING_REASONS` are built from `REASON_CODES`, so a message or a
  membership test has exactly one source.
- `reason(code)`, `message_for(code)` and `codes_in(category)` are the accessors. An
  unknown code raises in `reason()` and renders as itself in `message_for()` — an unknown
  code is never blank and never a zero.
- `EXECUTION_STAGES` is the stage vocabulary of the single execution path. A stage says
  how far the pipeline got; `ExecutionResult.reason` says why it stopped. They are
  different axes and are deliberately not merged (see §4).

The `source` column names the module that defines the behaviour, so an operator reading a
log knows where to look. The string never appears in two modules as an independent
literal.

---

## 3. The codes

Layer is where the code is emitted today: `core`, `sdk`, `adapters`, `api`, `engine`,
`executor`. HTTP is the status the code actually returns at the HTTP edge; `—` means the
code never crosses HTTP as an error (it is a persisted row reason, a WS-free body `reason`
or a process-local refusal).

### Request rate limits (1)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `WRITE_RATE_LIMITED` | api | 429 | yes | warning | A principal exceeded its per-minute state-changing request budget; the request was refused before a handler ran. |

### Authentication, keys and scopes (22)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `UNAUTHORIZED` | api | 401 | no | warning | The bearer token is missing or invalid. |
| `FORBIDDEN` | api | 403 | no | warning | The principal lacks the route's scope. |
| `RESOURCE_NOT_OWNED` | api | 403 | no | warning | The principal named a strategy, bucket, approval or backtest another principal owns. |
| `DEVICE_PAIRING_CODE_INVALID` | api | 401 | no | warning | A device presented a pairing code that no row matches. |
| `DEVICE_PAIRING_CODE_EXPIRED` | api | 401 | no | warning | A device presented a pairing code past its five-minute life. |
| `DEVICE_PAIRING_CODE_REDEEMED` | api | 409 | no | warning | A device presented a pairing code that already issued a credential. |
| `DEVICE_NOT_FOUND` | api | 404 | no | warning | No paired device has that id, or the request is not from one. |
| `DEVICE_SCOPE_DENIED` | api | 403 | no | warning | A paired device asked for a route or verb its one narrow scope does not allow. |
| `DEVICE_RESOURCE_NOT_BOUND` | api | 403 | no | warning | A paired device named a strategy or order outside its resource bindings. |
| `API_KEY_RESOURCE_INVALID` | api | 422 | no | warning | A key names a resource or ceiling that cannot exist. |
| `KEY_RESOURCE_DENIED` | api | 403 | no | warning | The key is not allowed to act on that strategy, token or chain. |
| `KEY_NOTIONAL_ABOVE_CEILING` | api | 403 | no | warning | The order is larger than the key's own notional ceiling. |
| `API_KEY_NOT_FOUND` | api | 404 | no | warning | No agent key has that id. |
| `API_KEY_PEPPER_REQUIRED` | api | 409 | no | warning | Agent keys cannot be managed without a pepper. |
| `API_KEY_SCOPES_REQUIRED` | api | 422 | no | warning | A key was minted with no scopes. |
| `API_KEY_SCOPE_UNKNOWN` | api | 422 | no | warning | A key names a scope that does not exist. |
| `API_KEY_SUBJECT_INVALID` | api | 422 | no | warning | The key's subject is empty or too long. |
| `API_KEY_WRITE_LIMIT_INVALID` | api | 422 | no | warning | A key's per-key write budget is outside the allowed range. |
| `PROVIDER_KEY_ERROR` | api | 422 | no | warning | A provider credential operation failed. |
| `PROVIDER_KEY_INVALID` | api | 422 | no | warning | The supplied provider credential is invalid. |
| `PROVIDER_KEY_PROVIDER_UNKNOWN` | api | 422 | no | warning | The named provider is not in the catalogue. |
| `PROVIDER_KEY_MISSING` | api | 422 | no | warning | The selected model needs a provider key, but this workspace has none. |
| `PROVIDER_KEY_NOT_FOUND` | api | 404 | no | warning | No stored credential exists for that provider. |
| `PROVIDER_KEY_ALREADY_EXISTS` | api | 409 | no | warning | A credential for that provider already exists. |
| `PROVIDER_KEY_ENCRYPTION_UNAVAILABLE` | api | 503 | no | warning | The credential cipher is not configured. |
| `PROVIDER_KEY_FORGET_FAILED` | api | 503 | no | warning | The stored credential could not be deleted. |
| `PROVIDER_KEY_PEPPER_REQUIRED` | api | 503 | no | warning | Provider keys cannot be stored without a pepper. |

### Request validation and not-found (12)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `MODEL_CHAT_ERROR` | api | 422 | no | warning | The chat could not be started. |
| `STRATEGY_NOT_FOUND` | api | 404 | no | warning | No strategy has that id. |
| `PROFILE_NOT_FOUND` | api | 404 | no | warning | No protection profile has that name. |
| `PROFILE_IN_USE` | api | 409 | no | warning | A profile delete was refused because armed exits still use the profile. |
| `PROFILE_DRAFT_POLICY_INVALID` | api | 422 | no | warning | The exit-profile draft policy was set to a value other than ask or allow. |
| `PROFILE_DRAFT_REQUEST_INVALID` | api | 422 | no | warning | A profile draft request is invalid: empty, over the length limit, or naming an unknown chain. |
| `PROFILE_DRAFT_NOT_PENDING` | api | 409 | no | warning | A profile draft was decided a second time; its one decision is already recorded. |
| `PROFILE_DRAFT_NOT_FOUND` | api | 404 | no | warning | No exit profile draft has that id. |
| `ARM_NOT_FOUND` | api | 404 | no | warning | No protection arm has that id. |
| `ARM_NOT_EDITABLE` | api | 409 | no | warning | The arm is not armed, so it cannot be edited. |
| `ARM_NOT_CANCELLABLE` | api | 409 | no | warning | The arm is not armed, so it cannot be cancelled. |
| `ARM_ALREADY_ARMED` | api | 409 | no | warning | An armed exit of that kind already exists for this position. |
| `ARM_BELOW_ARMED_STOP` | api | 409 | no | warning | A stop is already armed above the one being saved. |
| `CHAIN_NOT_FOUND` | api | 404 | no | warning | The chain is not in the registry. |
| `INVALID_CURSOR` | api | 400 | no | warning | The pagination cursor is not decodable. |
| `INVALID_FILTER` | api | 422 | no | warning | A query filter is not a valid value for its field. |
| `INVALID_PRECONDITION` | api | 400 | no | warning | The If-Match header is not an integer arm version. |
| `WATCHLIST_CHAIN_UNKNOWN` | api | 422 | no | warning | The chain named in a watchlist write is not in the registry. |
| `WATCHLIST_TOKEN_UNKNOWN` | api | 422 | no | warning | The token named in a watchlist write is not a valid address for its chain. |
| `ALERT_RULE_NOT_FOUND` | api | 404 | no | warning | The named alert rule does not exist. |
| `ALERT_RULE_INVALID` | api | 422 | no | warning | The alert rule definition is invalid or uses an unsupported metric, operator or window. |

### Risk gate and order refusals (48)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `INVALID_SIDE` | core | — | no | warning | The order side is neither buy nor sell. |
| `INVALID_AMOUNT` | core | — | no | warning | The order amount is zero or negative. |
| `ORDER_LIMIT` | core | — | no | warning | The order exceeds the per-order cap. |
| `PROFILE_LOOSENS_STRATEGY` | api | 409 | no | warning | An order asked for a risk profile looser than the one its strategy is pinned to, so the strategy's bound would not apply. |
| `SIZE_BELOW_MIN` | core | — | no | warning | The order is under the profile's minimum ticket. |
| `SIZE_ABOVE_MAX` | core | — | no | warning | The order is over the profile's maximum ticket. |
| `CONCENTRATION_LIMIT` | core | — | no | warning | The position plus this order would be more than the configured share of equity in one token. |
| `SINGLE_ASSET_SHARE` | core | — | no | warning | This one order would be more than the configured share of equity. |
| `PRIORITY_FEE_BOUND` | core | — | no | warning | The quoted fee is above the configured ceiling for one order. |
| `HONEYPOT_RUG_RISK` | core | — | no | warning | The safety feed flags the token as a honeypot, a rug or otherwise unsafe to buy. |
| `NEW_OR_ILLIQUID_TOKEN` | core | — | no | warning | The pair is younger or thinner than the configured new-token floor. |
| `HIGH_RISK_TAGS` | core | — | no | warning | The safety feed attaches high-risk tags to this token. |
| `MISSING_STOP` | core | — | no | warning | A new position would be opened without a stop. |
| `UNUSUAL_HOURS` | core | — | no | warning | The order is outside the person's configured trading hours. |
| `EQUITY_UNKNOWN` | core | — | no | warning | Equity could not be read, so percentage caps cannot be sized. |
| `PAPER_MARK_LIMIT` | core | — | no | warning | The order exceeds what a paper mark may price. |
| `PRICE_IMPACT_TOO_HIGH` | core | — | no | warning | The quote's price impact exceeds the ceiling. |
| `QUOTE_STALE` | core | — | no | warning | The quote is older than its freshness budget. |
| `MARK_TIMESTAMP_FUTURE` | core | — | no | warning | A market observation is dated ahead of the local clock beyond the tolerated skew. |
| `PRICE_UNKNOWN` | core | — | no | warning | No usable price exists for the token. |
| `PRICE_SOURCES_DISAGREE` | core | — | no | warning | The quote and the market price are more than twice apart, so the order is refused. |
| `LIQUIDITY_UNKNOWN` | core | — | no | warning | Pool liquidity could not be read. |
| `LIQUIDITY_TOO_LOW` | core | — | no | warning | Pool liquidity is under the configured floor. |
| `NO_PAIR` | core | — | no | warning | No market pair exists for the token. |
| `SNAPSHOT_STALE` | core | — | no | warning | The market snapshot is older than its freshness budget. |
| `PAIR_AGE_UNKNOWN` | core | — | no | warning | The pair's creation time could not be read, so its age cannot be gated. |
| `PAIR_TOO_YOUNG` | core | — | no | warning | The pair is younger than the configured minimum age. |
| `SAFETY_UNVERIFIED` | core | — | no | critical | The token has no positive verified safety evidence (missing, unknown or flagged); a person is warned and may proceed, automation is refused. |
| `EXIT_NO_ROUTE` | core | — | no | critical | An exit has no executable route, so the position cannot be reduced. |
| `NO_SELL_ROUTE` | core | — | no | warning | No sell route is executable for this token. |
| `NO_ROUTE` | core | — | no | warning | No executable route of any kind was found. |
| `POSITION_LIMIT` | core | — | no | warning | The order would breach the per-token position cap. |
| `MAX_OPEN_POSITIONS` | core | — | no | warning | The account already holds the maximum number of positions. |
| `DAILY_LOSS_LIMIT` | core | — | no | warning | Realized daily loss reached the configured limit. |
| `MISSING_RISK_INPUTS` | core | — | no | warning | A risk decision was requested with no market snapshot and no exit quote. |
| `RISK_DENIED` | executor | — | no | warning | A run was denied without a specific reason code. |
| `IDEMPOTENCY_CONFLICT` | api | 409 | no | warning | The idempotency key was already used for a different order. |
| `POSITION_CHANGED` | api | — | no | warning | The position moved between pricing and submission. |
| `ORDER_NOT_FOUND` | api | 404 | no | warning | A cancel or match names an order that does not exist. |
| `ORDER_NOT_CANCELLABLE` | api | 409 | no | warning | A cancel names an order whose status is already final. |
| `ORDER_LOST` | api | 500 | yes | warning | A pending order disappeared before it could be answered. |
| `INSUFFICIENT_POSITION` | api | — | no | warning | A sell asks for more than the position holds. |
| `INSUFFICIENT_CASH` | api | — | no | warning | The paper wallet cannot fund the buy. |
| `TOPUP_CAP_REACHED` | api | — | no | warning | The no-risk shortfall is larger than the configured top-up cap. |
| `PROFILE_UNKNOWN` | api | — | no | warning | The requested risk profile is not allowed for this account. |
| `WALLET_UNKNOWN` | api | — | no | warning | No paper wallet settles this chain. |
| `SETTLEMENT_ASSET_UNKNOWN` | api | — | no | warning | The paper wallet does not settle in the ledger asset. |
| `AGENT_BUCKET_EXCEEDED` | api | 409 | no | warning | The entry would take the agent's net cash deployment past its cap. |
| `AGENT_BUCKET_UNREADABLE` | api | 409 | no | critical | The cap or the journal could not be read, so the cap is unknown. |
| `AGENT_BUCKET_UNKNOWN` | api | 404 | no | info | The agent has no bucket cap row; no cap was ever set for it. |
| `AGENT_BUCKET_REQUIRES_PERSON` | api | 403 | no | warning | An agent principal tried to set a bucket cap. |
| `AGENT_BUCKET_CAP_INVALID` | api | 422 | no | warning | The cap is negative or larger than the absolute maximum. |
| `RISK_LIMIT_REQUIRES_PERSON` | api | 403 | no | warning | A non-person principal tried to set a person's own risk limit. |

### Market data, quotes and routes (8)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `MARKET_DATA_UNAVAILABLE` | engine | — | yes | warning | No fresh market data exists for the decision. |
| `ALERT_DATA_UNAVAILABLE` | api | — | no | warning | Alert evaluation could not read the required market data, so no alert was triggered. |
| `QUOTE_TIMEOUT` | executor | — | yes | warning | The quote stage exceeded its deadline. |
| `NO_QUOTE` | executor | — | yes | warning | The venue returned no quote. |
| `QUOTE_SIZE_MISMATCH` | executor | — | no | warning | The quoted size is not the requested size within tolerance. |
| `QUOTE_NOTIONAL_TOO_LARGE` | api | 422 | no | warning | The requested quote notional exceeds the route's cap. |
| `QUOTE_SLIPPAGE_TOO_HIGH` | api | 422 | no | warning | The requested or realised slippage exceeds the cap. |
| `QUOTE_EXPIRED` | adapters | — | yes | warning | The quote is older than its time-to-live, so a swap built from it could settle at a different price. |
| `QUOTE_ROUTE_DIVERGED` | adapters | — | no | critical | The quote payload no longer names the quoted pair, route or minimum, so a build would settle a different trade than the one priced. |

### Custody, vault and consent (13)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `VAULT_UNREACHABLE` | core | — | no | critical | The signer or device could not be contacted. |
| `VAULT_APPROVAL_DENIED` | core | — | no | warning | The user or device refused the signature. |
| `VAULT_UNKNOWN_HANDLE` | core | — | no | warning | The key handle does not exist, or belongs to another principal (deliberately alike). |
| `VAULT_LOCKED` | core | — | no | warning | The vault is locked; the key is unavailable. |
| `VAULT_WATCH_ONLY` | core | — | no | critical | A watch-only custody tier can never sign. |
| `VAULT_SIGN_FAILED` | core | — | no | critical | The signer failed to produce a signature. |
| `VAULT_BOUNDARY_REQUIRED` | core | — | no | critical | A non-paper pipeline was started without a signing boundary. |
| `VAULT_UNAVAILABLE` | api | 503 | no | warning | The signing vault is unavailable. |
| `HANDLE_INVALID` | api | 422 | no | warning | The key handle is invalid. |
| `CUSTODY_OWNER_MISMATCH` | core | — | no | critical | The order's principal is not the key handle's owner. |
| `AUTOMATION_CONSENT_REQUIRED` | core | — | no | critical | An unattended run has no consent record for that user and automation. |
| `CEX_WITHDRAWAL_PERMISSION_ENABLED` | executor | — | no | warning | A CEX API key was added with withdrawal permission enabled at the exchange. |
| `CEX_WITHDRAWAL_PERMISSION_UNKNOWN` | executor | — | no | warning | A CEX API key's withdrawal permission could not be read at setup. |

### Approvals and automation (12)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `AWAITING_APPROVAL` | api | — | no | info | An agent order under the manual automation tier is held for a person's decision. |
| `APPROVAL_NOT_FOUND` | api | 404 | no | warning | No approval has that id. |
| `APPROVAL_EXPIRED` | api | 409 | no | warning | The approval window closed before a decision; no order was placed. |
| `APPROVAL_NOT_PENDING` | api | 409 | no | warning | The approval was already decided or expired. |
| `APPROVAL_REQUIRES_PERSON` | api | 403 | no | warning | An agent principal tried to decide an approval or change the automation tier. |
| `APPROVAL_INTENT_INVALID` | api | 409 | no | warning | The stored intent behind an approval cannot be read. |
| `APPROVAL_STATE_UNREADABLE` | api | 409 | no | critical | The approval queue could not be read; the order refused closed. |
| `APPROVAL_SUPERSEDED` | api | — | no | info | A newer proposal for the same order replaced this approval. |
| `APPROVAL_REJECTED` | api | — | no | info | A person rejected the proposed order. |
| `APPROVAL_DECISION_NOTE_INVALID` | api | 409 | no | warning | A rejection without a person's written reason was refused. |
| `AUTOMATION_TIER_UNKNOWN` | api | 409 | no | warning | The requested automation tier is not manual or full_auto. |
| `EXECUTION_REFUSED` | api | — | no | warning | An approved execution ended without a more specific reason code. |

### Agent permission modes (15)

Ask, Auto, Bypass and Read only are one recorded lifecycle. Every gate decision is
appended, so a mode change that moved money is replayable from persisted inputs. The kill
switch is checked first and overrides every mode. Bypass removes the question but not the
hard risk rails or the automation consent; entering it is a held action and, when a person
has set one, needs their PIN. The PIN is stored only as a salted hash.

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `PERMISSION_READ` | api | — | no | info | A read passed the gate under every mode; reads never move money. |
| `PERMISSION_AUTO` | api | — | no | info | An auto-mode call was inside the order limit and ran. |
| `PERMISSION_ASK` | api | — | no | info | Ask mode holds a configure or trade call for a person's decision. |
| `PERMISSION_LIMIT_EXCEEDED` | api | — | no | info | An auto-mode trade was above the configured order limit, so it was queued. |
| `PERMISSION_READ_ONLY` | api | — | no | warning | Read-only mode refuses every configure and trade call. |
| `PERMISSION_REQUIRES_PERSON` | api | 403 | no | warning | An agent principal tried an action reserved for a person: changing the permission mode, deciding an exit-profile draft, or changing the exit-profile policy. |
| `PERMISSION_MODE_UNKNOWN` | api | 409 | no | warning | The requested mode is not ask, auto, bypass or read_only. |
| `PERMISSION_TRANSITION_INVALID` | api | 409 | no | warning | The requested mode is not reachable from the current one in one step. |
| `PERMISSION_BYPASS` | api | — | no | info | A Bypass-mode call ran without asking. The hard risk rails, the kill switch and the agent's bucket still applied. |
| `PERMISSION_PIN_REQUIRED` | api | 403 | no | warning | A person's PIN is set, and this action (approve, Bypass on, or a real-mode action) did not carry it. |
| `PERMISSION_PIN_INVALID` | api | 403 | no | warning | The supplied PIN did not match the stored hash, or the stored hash is unreadable. |
| `PERMISSION_PIN_LOCKED` | api | 429 | no | warning | A person spent their PIN-specific attempt budget with failed verifications. |
| `PERMISSION_PIN_FORMAT` | api | 422 | no | warning | A PIN was not four to six digits. |
| `PERMISSION_PIN_NOT_SET` | api | 409 | no | warning | A PIN was cleared, but this account has none set. |
| `PERMISSION_PIN_SET` | api | — | no | info | A person set or replaced the PIN that gates their approvals, Bypass and real-mode actions. |
| `PERMISSION_PIN_CLEARED` | api | — | no | info | A person cleared their PIN after proving it; holds alone gate their actions again. |

### Transaction binding and signing (25)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `SIGNING_BOUNDARY_REQUIRED` | core | — | no | critical | A submit was attempted with no signing boundary in a real-money mode. |
| `TRANSACTION_NOT_APPROVABLE` | core | — | no | critical | The order carries no approved intent to bind against. |
| `TRANSACTION_UNDECODABLE` | core | — | no | critical | The bytes are not a transaction this boundary can read. |
| `TRANSACTION_PROGRAM_MISMATCH` | core | — | no | critical | The program id changed after approval. |
| `TRANSACTION_CLUSTER_MISMATCH` | core | — | no | critical | The cluster changed after approval. |
| `TRANSACTION_MINT_MISMATCH` | core | — | no | critical | The mint changed after approval. |
| `TRANSACTION_SIDE_MISMATCH` | core | — | no | critical | The side changed after approval. |
| `TRANSACTION_AMOUNT_MISMATCH` | core | — | no | critical | The amount changed after approval. |
| `TRANSACTION_MIN_OUT_MISMATCH` | core | — | no | critical | The minimum-output floor changed after approval. |
| `TRANSACTION_RECIPIENT_MISMATCH` | core | — | no | critical | The recipient changed after approval. |
| `TRANSACTION_IDEMPOTENCY_MISMATCH` | core | — | no | critical | The idempotency key changed after approval. |
| `TRANSACTION_DIGEST_MISMATCH` | core | — | no | critical | The signed bytes do not match the approved digest. |
| `TRANSACTION_APPROVAL_MISMATCH` | core | — | no | critical | The signature belongs to another approval's digest. |
| `TRANSACTION_UNSIGNED` | core | — | no | critical | No signature is present on a payload that must be signed. |
| `TRANSACTION_BUILD_FAILED` | core | — | no | critical | The adapter failed to build the unsigned transaction. |
| `TRANSACTION_SIGN_FAILED` | core | — | no | critical | The signer failed. |
| `TRANSACTION_CHAIN_MISMATCH` | core | — | no | critical | The chain changed after approval. |
| `TRANSACTION_BLOCKHASH_STALE` | core | — | no | critical | The blockhash is stale or invalid, so the transaction cannot land. |
| `TRANSACTION_VERSION_UNSUPPORTED` | core | — | no | critical | The transaction version or size is outside policy. |
| `TRANSACTION_ACCOUNT_LIST_INVALID` | core | — | no | critical | The resolved account list is missing or over the policy cap. |
| `TRANSACTION_INSTRUCTION_LIMIT` | core | — | no | critical | The instruction count exceeds the approved policy cap. |
| `TRANSACTION_COMPUTE_BUDGET_EXCEEDED` | core | — | no | critical | A compute-unit limit or price exceeds the approved cap. |
| `TRANSACTION_ALLOWANCE_UNBOUNDED` | core | — | no | critical | An ERC-20 approval is unlimited or goes to an unexpected spender. |
| `SIMULATION_FAILED` | core | — | no | critical | The pre-broadcast simulation did not succeed. |
| `TRANSACTION_WALLET_IN_FLIGHT` | core | — | no | critical | Another transaction is already in flight for this wallet. |

### Kill switch and operational governance (5)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `KILL_SWITCH_ACTIVE` | executor | — | no | critical | The operator switch is on; no new risk may be taken. |
| `KILL_SWITCH_ARMED` | api | — | no | warning | The kill switch is armed; new risk-increasing orders are refused, exits settle. |
| `KILL_SWITCH_UNAVAILABLE` | executor | — | yes | critical | The switch state could not be read, so execution fails closed. |
| `GATE_NOT_MET` | api | — | no | critical | A live start has no verified gate record for this build, so execution is refused. |
| `LEDGER_SEAL_MISMATCH` | api | 500 | no | critical | The persisted ledger tape no longer matches the head recorded for it; the write is refused and the operator is paged. |
| `PAPER_MODE_MAINNET_ENDPOINT` | executor | — | no | critical | A paper-mode executor is configured with a mainnet RPC endpoint, so it refuses to start. |

### Strategy parameters (11)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `STRATEGY_PARAM_MISSING` | core | 422 | no | warning | A required strategy parameter is absent. |
| `STRATEGY_PARAM_TYPE` | core | 422 | no | warning | A strategy parameter has the wrong type or is not finite. |
| `STRATEGY_PARAM_RANGE` | core | 422 | no | warning | A strategy parameter is outside its range. |
| `STRATEGY_PARAM_UNKNOWN` | core | 422 | no | warning | The parameters carry a key the kind does not declare. |
| `STRATEGY_LOOKBACK_UNSUPPORTED` | core | 422 | no | warning | The lookback is not in the supported set. |
| `STRATEGY_GRAPH_INVALID` | core | 422 | no | warning | A graph strategy's document is missing or invalid. |
| `STRATEGY_KIND_UNSUPPORTED` | core | 422 | no | warning | The strategy kind is not one this build supports. |
| `ARMING_REQUIRED` | api | 409 | no | warning | The strategy has no current arming, so it may not schedule an order. |
| `ARMING_STALE` | api | 409 | no | warning | The strategy changed since the arming, so the approval names another version. |
| `BACKTEST_NOT_LINKED` | api | 422 | no | warning | The named backtest was not made from this strategy. |
| `PAPER_FORWARD_INCOMPLETE` | api | 422 | no | warning | The paper-forward window has not ended yet. |
| `PAPER_FORWARD_NO_FILLS` | api | 422 | no | warning | The paper-forward window holds no filled order for this strategy. |
| `APPROVAL_MODE_UNSUPPORTED` | api | 422 | no | warning | The arming asks for an approval mode whose hold no person can resolve. |
| `POLICY_FIELD_UNKNOWN` | core | 422 | no | warning | A caller asked for one field of a trade profile by a name the registry does not declare. |
| `POLICY_INVALID` | api | 422 | no | warning | A stored or requested policy contradicts itself: a bound sits below the size it is supposed to allow. |
| `RISK_ACK_REQUIRED` | api | 409 | no | warning | Changing a strategy to a profile that loosens a bound governing the owner's own funds needs an explicit acknowledgement. |
| `TRADE_POLICY_UPDATED` | api | — | no | info | A strategy's risk profile changed; the run log records the previous and the new value. |

### Strategy graph (21)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `GRAPH_SCHEMA` | core | 422 | no | warning | The document is not a valid graph document. |
| `NODE_TYPE_UNKNOWN` | core | 422 | no | warning | A node names a type the catalogue does not know. |
| `PARAM_INVALID` | core | 422 | no | warning | A node parameter is out of range or the wrong type. |
| `PORT_UNKNOWN` | core | 422 | no | warning | An edge references a port that does not exist. |
| `PIN_TYPE_MISMATCH` | core | 422 | no | warning | An edge connects incompatible pin types. |
| `INPUT_MULTIPLE` | core | 422 | no | warning | A data input is wired more than once. |
| `EXEC_FANOUT` | core | 422 | no | warning | An exec output feeds more than one target. |
| `INPUT_REQUIRED` | core | 422 | no | warning | A required input port is unconnected. |
| `CYCLE` | core | 422 | no | warning | The graph contains a cycle. |
| `NO_EVENT` | core | 422 | no | warning | The graph has no event tick node. |
| `NO_ACTION` | core | 422 | no | warning | The graph has no reachable order action. |
| `ACTION_UNREACHABLE` | core | 422 | no | warning | An action node is unreachable from any event. |
| `NODE_ORPHAN` | core | — | no | info | A node's output feeds nothing. |
| `WARMUP_LONG` | core | — | no | info | Warmup bars exceed the supported maximum. |
| `NO_EXIT` | core | — | no | info | Buys are reachable but no sell is. |
| `DUPLICATE_ORDER_PATH` | core | — | no | info | Two order nodes sit on one exec path. |
| `INVALID_GRAPH` | core | — | no | warning | The document could not be parsed or failed validation at run time. |
| `UNKNOWN_CONDITION` | core | — | no | warning | A branch condition was undecidable, so neither branch ran. |
| `SUPPRESSED_ONE_ORDER_PER_TICK` | core | — | no | warning | A second order on the same tick was dropped. |
| `GRAPH_RUNTIME_UNAVAILABLE` | engine | — | no | warning | No graph runtime is configured for this process. |
| `GRAPH_CONTEXT_UNAVAILABLE` | engine | — | no | warning | The graph context could not be built. |

### Strategy plugins (42)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `PLUGIN_MANIFEST_INVALID` | sdk | 422 | no | warning | The manifest is not a valid declaration. |
| `PLUGIN_MANIFEST_UNKNOWN_KEY` | sdk | 422 | no | warning | The manifest carries a key the schema does not declare. |
| `PLUGIN_MANIFEST_SCHEMA_UNSUPPORTED` | sdk | 422 | no | warning | The manifest names a schema this host does not read. |
| `PLUGIN_MANIFEST_MISSING_FIELD` | sdk | 422 | no | warning | A required manifest field is absent. |
| `PLUGIN_KIND_UNKNOWN` | sdk | 422 | no | warning | The manifest names a plugin kind the host does not recognise. |
| `PLUGIN_CAPABILITY_UNKNOWN` | sdk | 422 | no | warning | The manifest requests a capability the host does not recognise. |
| `PLUGIN_CAPABILITY_NOT_ALLOWED` | sdk | 422 | no | warning | The manifest requests a capability this plugin kind may not hold. |
| `PLUGIN_SCOPE_UNKNOWN` | sdk | 422 | no | warning | The manifest requests a scope the host does not recognise. |
| `PLUGIN_HOST_INCOMPATIBLE` | sdk | 422 | no | warning | The manifest requires a host version range this build does not satisfy. |
| `PLUGIN_SOURCE_HASH_INVALID` | sdk | 422 | no | warning | The manifest source hash is missing or not a valid sha256 digest. |
| `PLUGIN_MANIFEST_UNREADABLE` | sdk | 422 | no | warning | The manifest file could not be read. |
| `PLUGIN_MANIFEST_TOO_LARGE` | sdk | 422 | no | warning | The manifest exceeds the size cap. |
| `PLUGIN_MANIFEST_MISSING` | sdk | 422 | no | warning | No manifest exists where one is required. |
| `PLUGIN_SDK_INVALID` | sdk | 422 | no | warning | The declared SDK version is not parseable. |
| `PLUGIN_SDK_INCOMPATIBLE` | sdk | 422 | no | warning | The declared SDK version is outside the host's range. |
| `PLUGIN_PARAMS_INVALID` | sdk | 422 | no | warning | Plugin configuration does not satisfy its schema. |
| `PLUGIN_SCHEMA_UNSUPPORTED` | sdk | 422 | no | warning | The declared parameter schema uses an unsupported construct. |
| `PLUGIN_ERROR` | sdk | — | no | warning | A plugin failed without a more specific code. |
| `PLUGIN_LOAD_FAILED` | sdk | — | no | warning | The manifest is valid but the entrypoint could not be imported. |
| `PLUGIN_CONTRACT_VIOLATION` | sdk | — | no | warning | The plugin returned something the host refuses. |
| `PLUGIN_NOT_CONFIGURED` | api | 422 | no | warning | The strategy has no plugin id to run. |
| `PLUGIN_NOT_FOUND` | engine | 404 | no | warning | No available plugin has that id. |
| `PLUGIN_CHAIN_UNSUPPORTED` | api | 422 | no | warning | The plugin does not declare this chain. |
| `PLUGIN_VERSION_MISMATCH` | api | 422 | no | warning | The requested plugin version is not the installed one. |
| `PLUGIN_UNAVAILABLE` | engine | — | no | warning | The plugin exists in the catalogue but cannot run. |
| `PLUGIN_DUPLICATE_ID` | engine | — | no | info | Two discovery sources provide the same plugin id. |
| `PLUGIN_PATH_MISSING` | engine | — | no | warning | A configured plugin path does not exist. |
| `PLUGIN_PATH_UNREADABLE` | engine | — | no | warning | A configured plugin path could not be listed. |
| `PLUGIN_INTENT_NOT_PERMITTED` | engine | — | no | warning | The plugin submitted an intent without the permission. |
| `PLUGIN_MULTIPLE_INTENTS` | engine | — | no | warning | The plugin returned more than one intent for a tick. |
| `PLUGIN_INTENT_INVALID` | engine | — | no | warning | The intent payload could not be read or has a non-positive notional. |
| `PLUGIN_UNSUPPORTED_INTENT` | engine | — | no | warning | The intent uses a field the host does not support. |
| `PLUGIN_POSITION_UNKNOWN` | engine | — | no | warning | A buy needs the position's value and no price exists. |
| `PLUGIN_CONTEXT_UNAVAILABLE` | engine | — | no | warning | The context builder failed. |
| `PLUGIN_RUNTIME_UNAVAILABLE` | engine | — | no | warning | No plugin runtime is configured for this process. |
| `PLUGIN_QUARANTINED` | engine | — | no | warning | The host quarantined the plugin after a failure. |
| `PLUGIN_SPAWN_FAILED` | engine | — | no | warning | The worker process could not be started. |
| `PLUGIN_CRASHED` | engine | — | no | warning | The worker process died. |
| `PLUGIN_CONTEXT_INVALID` | engine | — | no | warning | The context payload sent to the worker is invalid. |
| `PLUGIN_TIMEOUT` | engine | — | yes | warning | The worker exceeded its deadline. |
| `PLUGIN_PROTOCOL_ERROR` | engine | — | no | warning | The worker sent a message the host cannot read. |
| `PLUGIN_START_FAILED` | engine | — | no | warning | The worker started but failed its handshake. |

### Backtests (7)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `BACKTEST_STRATEGY_NOT_GRAPH` | api | 422 | no | warning | Only graph strategies can be backtested. |
| `BACKTEST_STRATEGY_MISMATCH` | api | 422 | no | warning | The requested strategy and graph version disagree. |
| `BACKTEST_TARGET_REQUIRED` | api | 422 | no | warning | A backtest needs a target token. |
| `BACKTEST_NO_CANDLES` | api | 422 | no | warning | No candle data covers the requested window. |
| `BACKTEST_BARS_LIMIT` | api | 422 | no | warning | The requested window exceeds the bar limit. |
| `BACKTEST_INVALID` | api | 422 | no | warning | The backtest could not be built from its inputs. |
| `BACKTEST_NOT_FOUND` | api | 404 | no | warning | No backtest has that id. |

### Protection arms and profiles (16)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `PROTECTION_PARAM_TYPE` | core | 422 | no | warning | An arm parameter has the wrong type. |
| `PROTECTION_PARAM_MISSING` | core | 422 | no | warning | A required arm parameter is absent. |
| `PROTECTION_PARAM_RANGE` | core | 422 | no | warning | An arm parameter is out of range or the ladder is inconsistent. |
| `PROTECTION_PARAM_UNKNOWN` | core | 422 | no | warning | The arm carries a key the kind does not declare. |
| `PROTECTION_KIND_UNSUPPORTED` | core | 422 | no | warning | The arm kind is not stop-loss, trailing-stop or take-profit. |
| `PROTECTION_CONFLICT` | api | 409 | yes | warning | The arm, or the armed set on the position, changed under the caller. |
| `PROFILE_PARAM_TYPE` | core | 422 | no | warning | A profile parameter has the wrong type. |
| `PROFILE_PARAM_MISSING` | core | 422 | no | warning | A profile has no defaults. |
| `PROFILE_PARAM_RANGE` | core | 422 | no | warning | A profile name, chain or value is out of range. |
| `PROFILE_PRICE_INVALID` | core | 422 | no | warning | A supplied entry, peak or current price is not a positive exact decimal. |
| `PROFILE_KIND_UNSUPPORTED` | core | 422 | no | warning | The profile kind is neither manual nor smart. |
| `PROFILE_RULES_REQUIRED` | core | 422 | no | warning | A smart profile was saved with no rules. |
| `PROFILE_RULES_NOT_ALLOWED` | core | 422 | no | warning | A manual profile was saved with rules. |
| `PROFILE_TAKE_PROFIT_CONFLICT` | core | 422 | no | warning | A profile carries both a single take_profit_pct and a take-profit ladder. |
| `NOT_ARMED` | core | — | no | info | The arm's status is not armed. |
| `EXPIRED` | core | — | no | info | The arm's expiry has passed. |
| `INVALID_ARM` | core | — | no | warning | The arm's parameters cannot compute a threshold. |

### Engine run outcomes (14)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `INVALID_PARAMS` | engine | — | no | warning | The strategy's parameters failed validation at run time. |
| `ORDER_EXECUTOR_UNAVAILABLE` | engine | 503 | yes | warning | The order executor is not wired into this process. |
| `EXECUTION_FAILED` | engine | — | no | warning | The executor raised while running the order. |
| `ORDER_REJECTED` | engine | — | no | warning | The executor refused the order; the order row carries the specific code. |
| `ORDER_FAILED` | engine | — | no | warning | An arm's exit order failed. |
| `ARM_CHANGED` | engine | — | yes | warning | The arm row changed between read and write. |
| `EVALUATION_FAILED` | engine | — | no | warning | The arm evaluator raised. |
| `STRATEGY_RUN_NOT_LOGGED` | api | 500 | yes | critical | A run completed but its log row could not be written. |
| `TIMEOUT` | executor | — | yes | warning | Order confirmation exceeded its deadline. |
| `VENUE_ERROR` | executor | — | yes | warning | The venue raised while submitting. |
| `VENUE_REJECTED` | executor | — | no | warning | The venue refused the order. |
| `UNBOOKABLE_RECEIPT` | executor | — | no | critical | The receipt cannot be booked to the ledger. |
| `BROADCAST_EXPIRED` | executor | — | no | critical | The blockhash expired and the chain then had no status for the broadcast. |
| `MISSING_COST_BASIS` | api | — | no | critical | A live sell has no average cost and no explicit cost basis. |
| `RECEIPT_EXCEEDS_ORDER` | executor | — | no | critical | The receipt fills more than the order asked for. |
| `JOURNAL_FAILED` | executor | — | yes | critical | The ledger journal could not be written for a confirmed fill. |

### Upstream providers and adapters (14)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `ADAPTER_ERROR` | adapters | 502 | yes | warning | An adapter failed without a more specific code. |
| `NOT_FOUND` | adapters | 404 | no | warning | The adapter has no data for that entity. |
| `UPSTREAM_ERROR` | adapters | 502 | yes | warning | An upstream provider returned an error. |
| `UPSTREAM_UNREACHABLE` | adapters | 502 | yes | warning | The bars could not be obtained: transport failure or an exhausted rate limit. |
| `RATE_LIMITED` | adapters | 429 | yes | warning | The provider or the local limiter refused the request rate. |
| `PROVIDER_BUDGET_EXHAUSTED` | adapters | 429 | yes | warning | The provider's queue or wait budget is exhausted. |
| `PROVIDER_KEY_UNAVAILABLE` | adapters | 503 | no | warning | A stored provider credential could not be loaded. |
| `CANDLES_UNSUPPORTED_CHAIN` | adapters | 404 | no | warning | The chain has no candle provider; history is a capability, not a default. |
| `BROADCAST_UNSUPPORTED` | adapters | — | no | critical | No reviewed broadcast request shape exists for this chain; submission is refused. |
| `BROADCAST_PUBLIC_KEY_REQUIRED` | adapters | — | no | critical | A signed venue request needs the signer's public key, which the transport did not carry. |
| `CANDLES_NOT_FOUND` | adapters | 404 | no | warning | The provider has no series for this token and timeframe. |
| `CANDLES_EMPTY` | adapters | — | no | info | The provider returned no closed bars. |
| `NO_POOL` | adapters | — | no | info | No dex pool exists for this token, so there is no price history. |
| `SAFETY_NOT_IMPLEMENTED` | adapters | — | no | warning | Token safety screening is not implemented, so safety is unknown. |
| `SAFETY_VERIFIED` | adapters | — | no | info | Every named safety check passed, so the discovery row may be listed as tradeable. |
| `SAFETY_FLAGGED` | adapters | — | no | critical | A safety check found positive evidence the token is unsafe, such as a live mint authority, a honeypot or unlocked liquidity. |
| `SAFETY_UNKNOWN` | adapters | — | no | warning | A safety check could not answer: the source failed, the token is unknown to it, or a field was unreadable. Missing evidence is never a pass. |
| `SAFETY_CHECK_DEFERRED` | api | — | yes | warning | The discovery read's safety budget ended before this row was checked, so the row is listed with unknown safety. |

### Read model, ledger and alerts (17)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `PROVIDER_STALE` | api | — | no | warning | A price source stopped producing fresh observations. |
| `NO_MARKET_ROWS` | api | — | no | info | The screener returned no market rows. |
| `NO_QUALIFIED_MOVERS` | api | — | no | info | Rows existed but none passed the mover filters. |
| `NO_SERIES_DATA` | api | — | no | info | A performance series has no equity and no realised points. |
| `MARKS_UNKNOWN` | api | — | no | info | The series exists but its marks are unknown. |
| `POSITION_MARK_FUTURE` | api | — | no | info | A position mark is dated ahead of the clock. |
| `POSITION_MARK_STALE` | api | — | no | warning | A position mark is older than its budget. |
| `POSITION_MARK_UNKNOWN` | api | — | no | warning | A position has no usable mark. |
| `ORDERS_REJECTED` | api | — | no | info | Rejected orders accumulated in the alert window. |
| `PAPER_TOPUP_CAP_REACHED` | api | — | no | warning | A no-risk demand exceeded the manual top-up cap, so the person is told. |
| `RECONCILIATION_FAILED` | api | — | no | critical | At least one ledger reconciliation check failed. |
| `RECONCILE_DRIFT` | api | — | no | critical | A tracked position disagrees with its on-chain balance; the account is quarantined until explained. |
| `RECONCILE_UNVERIFIED` | api | — | no | warning | A tracked balance could not be read from the chain; it is reported, not quarantined, because nothing was compared and no number is assumed. |
| `PERIOD_LOCKED` | api | — | no | critical | A journal leg is dated inside a locked accounting period, so the write is refused. |
| `NEGATIVE_CASH` | api | — | no | critical | A cash account sums below zero. |
| `NEGATIVE_POSITION` | api | — | no | critical | A position account holds a negative quantity. |
| `UNKNOWN` | api | — | no | warning | A rejected order carries no reason code. |

### Token metadata safety and provenance (12)

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `DEV_ABOVE_LIMIT` | api | — | no | warning | The dev wallet holds at or above the configured concentration limit. |
| `FREEZE_AUTHORITY_PRESENT` | api | — | no | warning | The token's freeze authority is still active. |
| `LP_BURNED_OR_LOCKED` | api | — | no | warning | Liquidity is neither fully burned nor locked for a known positive duration. |
| `MINT_AUTHORITY_PRESENT` | api | — | no | warning | The token's mint authority is still active. |
| `NO_EVIDENCE` | api | — | no | warning | A safety check was asked for without the evidence needed to decide it. |
| `SELLS_BLOCKED` | api | — | no | warning | A simulated sell cannot execute for this token. |
| `TAXES_ABOVE_LIMIT` | api | — | no | warning | The buy or sell tax is above the configured limit. |
| `TOP_10_ABOVE_LIMIT` | api | — | no | warning | The top ten holders own at or above the configured concentration limit. |
| `UNAVAILABLE` | api | — | no | warning | A metadata fetch failed, so the response carries nulls and a reason instead of a verdict. |
| `WINDOW_EXCEEDS_PAIR_AGE` | api | — | no | info | The requested activity window is longer than the pair has existed. |
| `METADATA_ALERT_INVALID_RULE` | api | 422 | no | warning | The alert rule cannot be evaluated. |
| `METADATA_ALERT_TRIGGERED` | api | — | no | warning | A metadata alert fired. |
| `METADATA_ALERT_AGENT_WRITE_REFUSED` | api | 403 | no | warning | A scoped agent key tried to create an exit rule, which arms a position it does not sell. |

### Session streaming (7)

These codes guard the resumable session stream. `STREAM_CURSOR_EXPIRED` and `STREAM_LAGGED`
are advisory: a client receives them and reconnects from its last event id. The cursor code
crosses the SSE edge as 410 Gone, but the taxonomy's HTTP vocabulary has no 410, so the
registry records no canonical status for it.

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `STREAM_ERROR` | api | 400 | no | warning | A session stream could not be opened or continued. |
| `STREAM_SESSION_NOT_FOUND` | api | 404 | no | warning | No streaming channel exists for that session id. |
| `STREAM_SCOPE_DENIED` | api | 403 | no | warning | The key's scopes do not cover the scope of that session's stream. |
| `STREAM_PRINCIPAL_MISMATCH` | api | 403 | no | warning | The stream's owner and the requesting principal are different subjects. |
| `STREAM_INVALID_LAST_EVENT_ID` | api | 400 | no | warning | The Last-Event-ID is not a non-negative trace sequence number. |
| `STREAM_CURSOR_EXPIRED` | api | — | yes | warning | The requested cursor fell before the channel's retained tail (SSE returns 410 Gone). |
| `STREAM_LAGGED` | api | — | yes | info | A subscriber fell behind and was sent a reconnect control frame. |

### MCP surface (13)

These codes are emitted by the MCP server in `apps/mcp`. They cross to the agent as tool
result data, not as HTTP errors, so the registry records no canonical HTTP status.

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `MCP_TOOL_ERROR` | api | — | no | warning | A tool handler raised an unexpected exception; the MCP server returned it as tool data instead of crashing. |
| `VALIDATION_ERROR` | api | — | no | warning | The upstream API returned a validation error list the MCP client could not map to a single reason code. |
| `INSUFFICIENT_CANDLES` | api | — | no | warning | A trend or indicator tool does not have enough closed bars to compute the requested series. |
| `API_ERROR` | api | — | no | warning | The upstream API returned an error the MCP client could not classify more specifically. |
| `CANDLES_MALFORMED` | api | — | no | warning | A candle payload is missing fields or has values the MCP tool cannot read. |
| `INVALID_NAME` | api | — | no | warning | A requested name is empty or not in the allowed set for that MCP tool. |
| `INVALID_OVERLAY` | api | — | no | warning | A requested chart overlay is not one the MCP tool supports. |
| `INVALID_PERCENTAGE` | api | — | no | warning | A percentage argument is missing, out of range, or not a number. |
| `INVALID_SERIES` | api | — | no | warning | A requested series kind is not one the MCP tool supports. |
| `INVALID_WINDOW` | api | — | no | warning | A requested time window is not one the MCP tool supports. |
| `UNKNOWN_TOKEN` | api | — | no | warning | The requested token is not known to the MCP tool's market context. |
| `ACCOUNT_MALFORMED` | api | — | no | warning | The account payload is not an object, so the allocation tool cannot read its fields. |
| `WRITES_DISABLED` | api | — | no | warning | A write tool was called while the MCP server is running in read-only mode. |

### Decision and informational outcomes (33)

These are not refusals. They record what a strategy or arm decided, so a run log explains
itself. `ReasonSpec.is_denial` is `False` for this category.

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `GRAPH_BUY` | core | — | no | info | The graph produced a buy intent. |
| `GRAPH_SELL` | core | — | no | info | The graph produced a sell intent. |
| `GRAPH_NO_ACTION` | core | — | no | info | The graph produced no order this tick. |
| `PAUSED` | core | — | no | info | The strategy is not active, so nothing ran. |
| `GRAPH_NEEDS_CONTEXT` | core | — | no | info | A graph strategy was evaluated through an entry point that lacks candles or position state. |
| `PLUGIN_NEEDS_CONTEXT` | core | — | no | info | A plugin strategy was evaluated through the snapshot-only entry point. |
| `MARK_STALE` | core | — | no | info | The mark is stale, so no decision is trusted. |
| `CHANGE_UNKNOWN` | core | — | no | info | The lookback price change is unavailable. |
| `MAX_POSITION` | core | — | no | info | The position cap leaves no headroom to buy. |
| `NO_POSITION` | core | — | no | info | A sell was evaluated with no position held. |
| `UNKNOWN_KIND` | core | — | no | info | The strategy kind has no evaluator. |
| `DCA_BUY` | core | — | no | info | The DCA interval elapsed and a buy fired. |
| `DCA_INTERVAL` | core | — | no | info | The DCA interval has not elapsed. |
| `THRESHOLD_BUY` | core | — | no | info | Price is below the buy threshold. |
| `THRESHOLD_SELL` | core | — | no | info | Price is above the sell threshold. |
| `THRESHOLD_WAIT` | core | — | no | info | Price is inside the threshold band. |
| `MOMENTUM_ENTRY` | core | — | no | info | Lookback change crossed the momentum entry band. |
| `MOMENTUM_EXIT` | core | — | no | info | Lookback change crossed the momentum exit band. |
| `MOMENTUM_WAIT` | core | — | no | info | Lookback change is between the momentum bands. |
| `DIP_ENTRY` | core | — | no | info | Lookback change crossed the dip entry band. |
| `DIP_WAIT` | core | — | no | info | Lookback change has not reached the dip band. |
| `ARMED` | core | — | no | info | The arm is live and holding; no threshold was crossed. |
| `ACTIVATION_NOT_REACHED` | core | — | no | info | The trailing stop's recorded peak has not reached its activation price. |
| `TAKE_PROFIT` | core | — | no | info | Unrealized gain crossed the take-profit band. |
| `EXIT_SETTLED_LATE` | engine | — | no | info | An exit's order was found filled after its caller stopped waiting. |
| `TAKE_PROFIT_LEVEL` | core | — | no | info | A take-profit ladder level was reached. |
| `STOP_LOSS` | core | — | no | info | Unrealized loss crossed the stop band. |
| `TRAILING_STOP` | core | — | no | info | Price fell from the peak by the trailing amount. |
| `STOP_MOVED_TO_ENTRY` | engine | — | no | info | An armed stop moved up to the entry price after the first take-profit target. |
| `PLUGIN_NO_ACTION` | engine | — | no | info | The plugin returned no intents. |
| `INTERVAL_NOT_ELAPSED` | engine | — | no | info | The scheduled interval has not elapsed. |
| `SHORTFALL_FUNDED` | api | — | no | info | A cash shortfall was funded rather than refused. |
| `LIMIT_NOT_CROSSED` | api | — | no | info | A limit order's price has not been reached, so the order stays open and unfilled. |
| `PAPER_PRICE_CAPPED` | core | — | no | info | A paper quote was more than 1% better than the market, so the market price was booked. |

### Live spend and enable gates (7)

Operator-set hard limits on real money. They refuse; none of them is a person's choice
that a 650 ms hold can pass. Paper and testnet never read them.

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `LIVE_SPEND_NOT_CONFIGURED` | core | — | no | critical | No live budget is configured, or only part of one, so no live order is accepted. |
| `LIVE_SPEND_UNKNOWN` | core | — | no | critical | Today's live spend or loss could not be read, so no cap can be compared. |
| `LIVE_CHAIN_NOT_ENABLED` | core | — | no | critical | The order names a chain the operator did not enable for live execution. |
| `LIVE_ORDER_ABOVE_CAP` | core | — | no | critical | The order's notional is above the live per-order cap. |
| `LIVE_DAILY_NOTIONAL_ABOVE_CAP` | core | — | no | critical | A live buy would take today's notional above the daily cap. |
| `LIVE_DAILY_LOSS_ABOVE_CAP` | core | — | no | critical | Today's realized live loss has reached the daily cap, so new risk is refused. |
| `LIVE_STRATEGY_NOT_GATED` | core | — | no | critical | The intent names a strategy with no passing paper-to-live gate record. |

### Unproven broadcasts (2)

A transaction that reached the venue and never resolved may have filled. These codes
quarantine the wallet; neither ever leads to a resend.

| Code | Layer | HTTP | Retry | Severity | Meaning |
|---|---|---|---|---|---|
| `BROADCAST_UNRESOLVED` | core | — | no | critical | An earlier order on this wallet has no resolution yet, so a new order is refused. |
| `BROADCAST_UNKNOWN` | core | — | no | critical | A broadcast passed its age bound without proof; the wallet is paused until it is resolved. |
| `LIVE_VENUE_UNRECONCILABLE` | core | — | no | critical | A live pipeline was built on a venue that cannot report what happened to a broadcast. |

---

## 4. Code → `Intent` / `Order` state

The state machines are normative in [DOMAIN-MODEL.md](DOMAIN-MODEL.md#4-state-machines).
A code never invents a state; it explains the transition that occurred.

| Where the code lands | Codes | Effect on the record |
|---|---|---|
| `Intent` → `denied` (risk) | every `risk` category code, `MISSING_RISK_INPUTS`, `RISK_DENIED` | The order row is still persisted with `status: "rejected"`; the attempt is replayable. |
| `Intent` → `expired` (quote) | `QUOTE_STALE`, `NO_QUOTE`, `QUOTE_TIMEOUT`, `SNAPSHOT_STALE`, `MARKET_DATA_UNAVAILABLE` | No order was submitted; nothing is booked. |
| `Intent` → `rejected` (identity/divergence) | `SIGNING_BOUNDARY_REQUIRED`, every `TRANSACTION_*`, `CUSTODY_OWNER_MISMATCH`, `VAULT_*`, `AUTOMATION_CONSENT_REQUIRED` | No signature, no submission. Real money fails closed. |
| `Order` → `rejected` (bucket) | `AGENT_BUCKET_EXCEEDED`, `AGENT_BUCKET_UNREADABLE` | Entry refused before a quote; an exit is never refused by a cap. |
| `quoting` → `expired` (no route) | `NO_ROUTE`, `NO_SELL_ROUTE`, `EXIT_NO_ROUTE` | A `Position` with a held token and no route is `unsellable`, never `closed`. |
| `submitting` → `failed` (broadcast) | `VENUE_ERROR`, `VENUE_REJECTED`, `TIMEOUT`, `QUOTE_SIZE_MISMATCH` | No fill. The journal writes nothing. |
| `submitted` → `filled` / `partially_filled` | `UNBOOKABLE_RECEIPT`, `RECEIPT_EXCEEDS_ORDER` on failure; no code on success | A receipt that cannot be booked is a failure, never a zero fill. |
| `journal_error` | `JOURNAL_FAILED` | The fill happened; the journal did not. This is a critical operator page, not a refusal. |
| Any refusal, before submission | `KILL_SWITCH_*`, `IDEMPOTENCY_CONFLICT`, `POSITION_CHANGED`, `INSUFFICIENT_POSITION`, `INSUFFICIENT_CASH` | Refused before the venue; the row records why. |

`ExecutionStatus` (`filled`, `partially_filled`, `rejected`, `timeout`, `denied`,
`journal_error`) is the **stage** the pipeline reached. `ExecutionResult.reason` is the
**code** that explains it. They are separate axes: `denied` almost always carries a
`risk`-category reason, while `rejected` carries a signing or venue reason. Do not infer
one from the other.

---

## 5. Dual surface: what the UI shows

The web app renders the API code and the API message unchanged — that is a deliberate
product rule (`apps/web/components/ops.tsx`). The taxonomy is what makes that rule safe:
the message the UI prints is the registry's `message`, not a locally invented string.

| Surface | What it renders | Where |
|---|---|---|
| Generic error block | `code` badge + `message` verbatim | `apps/web/components/ops.tsx` `Unavailable` |
| Markets / launches read failure | `code` badge, retry hint for `RATE_LIMITED` | `apps/web/app/markets/page.tsx`, `launches/page.tsx` |
| Candle chart failure | friendly title/body keyed by code | `apps/web/lib/candle-view.ts` `candleErrorCopy` |
| Candle empty reason | friendly title/body keyed by `NO_POOL` / `CANDLES_EMPTY` | `apps/web/lib/candle-view.ts` `candleReasonCopy` |
| Token quote failure | friendly copy for `NO_SELL_ROUTE`, `QUOTE_STALE`, `RATE_LIMITED`; otherwise `message` | `apps/web/app/tokens/[chain]/[id]/page.tsx` `reasonMessage` |
| Risk rejection summary | raw `order.reason` counts, `UNKNOWN_REASON` when absent | `apps/web/app/risk/page.tsx` |
| Order row | raw `order.reason` | `apps/web/app/ledger/page.tsx` |
| Route-level error | `RENDER_FAILED` + `error.digest` | `apps/web/app/error.tsx` and the per-segment clones |
| Route not found | no code; a "Not found" page | `apps/web/app/not-found.tsx` |

**The UI mapping rule:** a code with a friendly title/body in `candle-view.ts` renders that
copy *and* keeps the code visible; every other code renders the API `message` untouched.
An unknown code renders itself, never a blank and never a fabricated message. The web does
not keep its own code list: it keys off the code string and falls through to the API text.

Three UI-only labels are **not** API codes and are deliberately absent from the registry:
`RENDER_FAILED` (a React render crashed), `UNKNOWN_REASON` (a null `order.reason`), and
`WEB_MODE_INVALID` (the web build's own mode guard). They are display states of the web
process, not refusals the platform emits.

---

## 6. Audit: what this pass found

The audit that produced this taxonomy compared every emitted code against the modules that
define them. It found the following, all resolved in the same change.

| Finding | Detail | Resolution |
|---|---|---|
| A code with no message | `MISSING_RISK_INPUTS` was emitted by `execution.py` but absent from `RISK_REASON_MESSAGES`, so `RiskReason.message` fell back to the code string. | Added to the taxonomy with a real message. |
| Two registries of the same risk codes | `RISK_REASON_MESSAGES` keys were the only list; the API re-typed ~20 of them as literals. | One registry; the messages dict is derived from it. |
| Three homes for one spelling | `SNAPSHOT_STALE` in `freshness.py` (private constant), `risk.py` (literal) and `types.py` (dict key). | All three now resolve to one spec. |
| A code in two meanings | `KILL_SWITCH_ACTIVE` (engine hold + account alert) and `KILL_SWITCH_ARMED` (order refusal) looked like duplicates. | Kept distinct and documented: the held code is what run logs and stress readers key on; collapsing them would break those readers (ADR-0034). |
| Near-synonyms, kept on purpose | `NO_ROUTE` / `NO_SELL_ROUTE` / `EXIT_NO_ROUTE`; `UPSTREAM_ERROR` / `UPSTREAM_UNREACHABLE`; `PROVIDER_KEY_UNAVAILABLE` / `PROVIDER_KEY_ERROR`. | Each names a different surface and a different operator action; all four rows state the difference. |
| `KILL_SWITCH_UNAVAILABLE` with no home | Defined twice (executor class attr, pipeline literal) and never in `RISK_REASON_MESSAGES`. | One registry row, `governance` category. |
| An unmatchable code | `JOURNAL_FAILED: {exc}` interpolated a free-form suffix, so no reader could match the string exactly. | The taxonomy records `JOURNAL_FAILED` as the stable prefix; the suffix stays operator detail. |
| One code, two contracts | `PROFILE_UNKNOWN` is both a `ValueError` argument and a persisted order reason. | Documented as one code with one meaning; the raise site is unchanged (no behaviour change). |
| Codes that never cross HTTP | 157 of 254 never appear as an HTTP error (executor custody codes, engine holds, read-model reasons). | The registry's `http_status` is `None` for each, so nobody invents a status for them. |
| An undocumented UI expectation | `apps/web/e2e/kill-switch-topbar.spec.ts` asserts `KILL_SWITCH_REASON_REQUIRED`, which no Python code emits. | Recorded as an open follow-up (§8); the taxonomy does not invent the code. |
| A message with no emitter | `APPROVAL_REQUIRED` was a key in `RISK_REASON_MESSAGES` that no code emits; the queue emits `AWAITING_APPROVAL`. | The derived dict keeps only codes the code base emits, so the phantom key is dropped rather than given a row. |

**What was deliberately not unified:** `RiskReason` (a `str` subclass returned from a
decision) and `ExecutionResult.reason` (a free-form field) still carry plain strings. They
now carry *taxonomy* strings, but changing their types would change the refusal contract,
which is out of scope for this item.

---

## 7. Adding a code

1. Add one `_S(...)` row to `_SPECS` in
   [`reason_codes.py`](../packages/core-py/src/ezchain_core/reason_codes.py).
2. Emit it from the module named in `source`. Do not add a second literal.
3. Add the row to the matching table in §3 of this document.
4. Run the suite. The drift guard fails if the code is emitted but not registered, or
   registered but not documented.

Never renumber, never rename, never reuse. If a failure disappeared, keep the row and note
it; a persisted row may still carry the code.

---

## 8. Open, tracked elsewhere

- `KILL_SWITCH_REASON_REQUIRED` is expected by the web kill-switch e2e test but is not
  emitted by the API (the release-reason guard raises a bare `ValueError`). Either the
  route gains the code or the test is corrected; the taxonomy will not list a code that
  nothing emits, because the drift guard checks both directions.
- `SIGNING_BOUNDARY_REQUIRED` and `VAULT_BOUNDARY_REQUIRED` remain distinct: the first
  refuses a pipeline with no boundary at all, the second refuses a boundary that cannot
  sign the caller's handle. Merging them would lose which condition an operator must fix.
- A future shared TypeScript package could import the generated table instead of the web
  keying off strings; today the web deliberately renders the API text unchanged.
