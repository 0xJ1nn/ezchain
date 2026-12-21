# AGENT INTEGRATION — Hermes, OpenClaw and MCP

ezCHAIN exposes one agent surface: the **MCP 2025-11-25** server in `apps/mcp`, plus the
normal REST/OpenAPI edge. Both read the same paper state; neither can create a live order.
The same seam is designed to back ezCHAIN's own agent runtime — decided, not built — and an
external agent brought over the Agent Client Protocol, also a planned path: each would run as
a separate process whose only egress is that MCP server, holding a scoped key (§9). The seven
stages below are brought together in [One end-to-end paper workflow](#11-one-end-to-end-paper-workflow).

```mermaid
flowchart LR
  H[Hermes Agent] -->|stdio MCP| M[ezchain-mcp]
  O[OpenClaw] -->|stdio MCP| M
  C[Any MCP client] -->|stdio MCP| M
  M -->|scoped key on writes| A[ezCHAIN API]
  A --> L[(ledger)]
  A --> P[(paper orders)]
  A --> S[(strategies)]
```

> **ALPHA — NOT READY FOR REAL-MONEY TRADING.** Live is a first-class mode, off by
> default, and enabled only by a signed gate record for this build. The live executor is
> shipped inert in this release, so live trading is not enabled. These packs are local
> integrations, not official marketplace listings. Official Hermes/OpenClaw publication is
> gated on real-mode readiness and upstream review (see `ROADMAP.md`). Do not use this
> deployment for real money.

## 0. One-command packs

| Harness | Pack | Install |
|---|---|---|
| Hermes | `integrations/hermes` | `bash integrations/hermes/install.sh` then `hermes mcp add` |
| OpenClaw | `integrations/openclaw` | `openclaw plugins install ./integrations/openclaw --accept-capabilities` |

The OpenClaw pack is an Agent Plugins 1.0.0 bundle (`plugin.json` + `mcp.json` +
`skills/ezchain-trading`). OpenClaw detects it as `format: bundle`, `bundleFormat: agent`
with `skills` and `mcpServers` capabilities. The Hermes pack installs an agentskills.io
skill and prints the MCP registration command. Both read the same `apps/mcp` server.

## 1. Start the server

```bash
pip install -e apps/mcp
export EZCHAIN_API_URL=http://127.0.0.1:8000

# Mint a scoped key with the deployment token (shown once), then hand only that to the agent.
curl -sS -X POST "$EZCHAIN_API_URL/api/v1/agent/keys" \
  -H "Authorization: Bearer $EZCHAIN_API_TOKEN" \
  -H 'content-type: application/json' \
  -d '{"subject":"hermes","scopes":["read","trade"]}'

export EZCHAIN_API_TOKEN="ezk_…"   # the scoped key from §4, never the deployment token
export EZCHAIN_MCP_ALLOW_WRITES=1   # omit for read-only
ezchain-mcp
```

- Transport: stdio. stdout is protocol-only; logs go to stderr.
- Read-only is the default. Without `EZCHAIN_MCP_ALLOW_WRITES=1`, every mutation tool is
  absent from `tools/list` and cannot be called.
- Writes open only for a **scoped** key. At startup the server reads the admin-only
  `GET /api/v1/agent/keys` route: a credential that answers there (the deployment token or
  any `admin` key) keeps the server read-only, prints the mint command above, and repeats
  it in the `initialize` instructions. A revoked key or an unreachable API also fails
  closed. There is no flag that overrides this.
- The token is a **scoped agent key**, not the deployment admin token. `read` and `trade`
  are the scopes an agent uses; an `admin` key is refused for writes exactly like the
  deployment token. Reads are open on a self-hosted workspace; set
  `EZCHAIN_REQUIRE_AUTH_FOR_READS=true` on a hosted deployment and the token is required
  for both reads and writes.
- Kill-switch control and plugin reload are admin operations with no MCP tool. An agent's
  halt is `ezchain_pause_strategy`; a person operates the switch over REST.
- There is **no** `mode` argument on any tool. The API derives `paper` server-side and
  refuses `EZCHAIN_EXECUTION_MODE=live` until the executor exists.

## 2. Hermes Agent

Hermes reads `mcp_servers` from `~/.hermes/config.yaml`:

```yaml
mcp_servers:
  ezchain:
    command: ezchain-mcp
    args: []
    env:
      EZCHAIN_API_URL: http://127.0.0.1:8000
      EZCHAIN_API_TOKEN: ${EZCHAIN_API_TOKEN}
      EZCHAIN_MCP_ALLOW_WRITES: "1"
```

Then:

```bash
hermes mcp            # verify ezchain is listed and its tools are discovered
hermes chat
```

Useful prompts:

- "Read `ezchain://state` and summarize paper equity, open positions and the kill switch."
- "List plugins, then create a paper strategy from `com.example.momentum` on SOL with a
  60-minute interval and 1% risk. Validate the config first."
- "Run `ezchain_get_live_readiness` for this strategy and explain every failed check.
  Do not promote it."
- "Backtest the graph with 30 bps fees and 20 bps slippage over 500 bars; report the
  data source and fill model."

Hermes supports per-server tool filtering; allowlist the read tools for an analyst
profile and add write tools only for an operator profile.

## 3. OpenClaw

First-class bundle:

```bash
pip install -e apps/mcp
openclaw plugins install ./integrations/openclaw --accept-capabilities
openclaw plugins inspect ezchain --json
```

Observed on OpenClaw 2026.10.6: `format: bundle`, `bundleFormat: agent`,
`bundleCapabilities: ["skills","mcpServers"]`, skill `ezchain-trading` ready, and one
stdio MCP server named `ezchain`. The bundle wrapper reads
`~/.config/ezchain/agent.env` (0600), so credentials never enter the plugin manifest or
`openclaw.json`.

The equivalent hand-wired MCP definition (also valid):

```json5
{
  mcp: {
    servers: {
      ezchain: {
        command: "ezchain-mcp",
        transport: "stdio",
        enabled: true,
        env: {
          EZCHAIN_API_URL: "http://127.0.0.1:8000",
          EZCHAIN_API_TOKEN: "${EZCHAIN_API_TOKEN}",
          EZCHAIN_MCP_ALLOW_WRITES: "1"
        },
        toolFilter: { include: ["ezchain_*"] }
      }
    }
  }
}
```

OpenClaw applies its normal tool profile and approval policy to every MCP tool. Keep
`ezchain_delete_strategy` and `ezchain_place_paper_order` behind an approval prompt; they
are marked destructive/write in the tool annotations. The server refuses to expose any
write tool unless `EZCHAIN_API_TOKEN` is a scoped read/trade key.

The API gates agent orders too. Under the default `manual` automation tier an order from
an agent key is not filled: `ezchain_place_paper_order` returns the stored order with
`status: "pending_approval"`, `approval_id`, `approval_status: "pending"` and
`next_action: "wait_for_a_person"`, and a person approves or rejects it at
`POST /api/v1/paper/approvals/{id}/approve|reject`. A harness's own approval prompt is
therefore not the last gate; it is the first of two. `ezchain_list_approvals` reads the
queue and `ezchain_get_automation` reports the tier. An agent cannot approve its own order
(that is `403 APPROVAL_REQUIRES_PERSON`) or turn the tier up; only a person can. A user who
has opted into `full_auto` with the recorded risk acknowledgement gets the old behaviour:
the order fills and the two approval fields are null.

### The agent's bucket bounds the money, not only the approval

Approval decides whether an order may run unattended; the bucket decides how much of the
account it can ever reach. An agent key's orders draw only from the cash its owner set
aside for that agent, capped per agent (keyed on the key id, not the workspace). An order
that would take the deployment past the cap is refused `AGENT_BUCKET_EXCEEDED` before the
quote, with the cap, the deployment, the remaining room and the worst case in dollars.
`GET /api/v1/agent/buckets` reports the cap and the ledger-derived deployment (an agent key
sees its own bucket only, and another agent's id is a `404`, so a key cannot map the desk's
room); a person sets it with `PUT /api/v1/agent/buckets/{agent_id}`, and an agent key
attempting that is `403 AGENT_BUCKET_REQUIRES_PERSON`. The agent must already exist when its
cap is set (`404 AGENT_BUCKET_UNKNOWN` otherwise), so nobody can pre-set a cap on a key that
has not been minted. An agent whose owner set no cap is unbounded by the bucket and governed
by the account's other gates. The gate is entry-only: a cap lowered below what is deployed
stops new buys and never traps an exit, so returned cash is what brings the deployment back
inside it. A cash leg belongs to the bucket that owns the position it settles, never to
whoever placed the order: a person exiting an agent's position returns the agent's cash, and
an agent selling a position no bucket owns is credited nothing.

## 4. Scoped agent keys

Mint one key per agent or user with the deployment admin token:

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/agent/keys \
  -H "Authorization: Bearer $EZCHAIN_API_TOKEN" \
  -H 'content-type: application/json' \
  -d '{"subject":"hermes-alice","scopes":["read","trade"],"label":"Alice desk"}'
```

The response contains the plaintext token **once**. Only a peppered SHA-256 hash is
stored. `GET /api/v1/agent/keys` (admin) lists metadata; `DELETE /api/v1/agent/keys/{id}`
revokes.

| Scope | Grants |
|---|---|
| `read` | GET/HEAD endpoints when `EZCHAIN_REQUIRE_AUTH_FOR_READS=true` |
| `trade` | paper orders, strategies, runs, backtests |
| `admin` | key management, plugin reload, kill-switch mutations |

Set `EZCHAIN_API_KEY_PEPPER` (>= 32 random bytes) before minting keys in production.
Rotating it invalidates every key. A `trade` key that calls an admin route gets
`403 FORBIDDEN`; an absent/revoked/expired key gets `401 UNAUTHORIZED`.

An agent gets a scoped key or it gets read-only. The MCP server never enables writes for
the deployment token or any `admin` key — those can release the kill switch and reload
plugins, so the server probes `GET /api/v1/agent/keys` at startup and refuses when the
credential can read it (§1).

One ezCHAIN instance is one paper workspace. A key names the actor inside that workspace;
it does not partition the ledger. For a hosted multi-user product, run one workspace (or
one reverse-proxied route) per user and mint one key per agent.

## 5. Tool surface

Read tools (always available):

| Tool | Data |
|---|---|
| `ezchain_get_mode` | execution/data mode, live availability, auth rules |
| `ezchain_get_agent_state` | mode, kill switch, risk, account, positions, strategies, plugins |
| `ezchain_list_markets` | multi-chain market rows |
| `ezchain_list_new_pairs` | newest pairs with the source and age of every number and a safety verdict per row |
| `ezchain_get_token` | price, liquidity, volume, changes, safety |
| `ezchain_get_token_metadata` | market, liquidity, holders, safety evidence and the auto-profile tags, default exit profile and warnings |
| `ezchain_get_candles` | closed OHLCV bars |
| `ezchain_get_account` | paper cash/equity/PnL |
| `ezchain_get_allocation` | server-computed allocation by chain, asset and wallet |
| `ezchain_list_positions` | open positions |
| `ezchain_list_orders` / `ezchain_list_fills` | execution history |
| `ezchain_get_performance` | account performance and equity curve |
| `ezchain_get_ledger` | append-only journal |
| `ezchain_get_reconciliation` | ledger/fill/position agreement |
| `ezchain_list_strategies` / `ezchain_get_strategy` | strategy catalogue |
| `ezchain_get_strategy_runs` | decision log |
| `ezchain_get_strategy_performance` | per-strategy PAPER performance |
| `ezchain_get_live_readiness` | paper-gate evidence |
| `ezchain_list_plugins` | manifests, permissions, discovery issues |
| `ezchain_list_backtests` / `ezchain_get_backtest` | immutable backtests |
| `ezchain_get_system_status` | health, readiness, kill switch |
| `ezchain_get_graph_catalogue` / `ezchain_validate_graph` / `ezchain_dry_run_graph` | visual graph tooling |

Write tools (only with `EZCHAIN_MCP_ALLOW_WRITES=1`, and only for a scoped key):

`ezchain_create_strategy`, `ezchain_update_strategy`, `ezchain_pause_strategy`,
`ezchain_resume_strategy`, `ezchain_delete_strategy`, `ezchain_run_strategy`,
`ezchain_place_paper_order`, `ezchain_run_backtest`, `ezchain_validate_plugin_config`.

Every write still requires `Authorization: Bearer <scoped agent key>` at the API. The
MCP server is not an auth bypass.

Three admin routes are deliberately absent from the surface: `POST /api/v1/system/kill-switch`
(arm and release) and `POST /api/v1/plugins/reload`. They need the `admin` scope, which an
agent key must not carry and which the MCP server refuses for writes, so an MCP tool would
only ever return `403 FORBIDDEN`. The operator performs them over REST.

## 6. Resources

`resources/list` returns static resources plus concrete URIs for current strategies and
backtests:

- `ezchain://state`, `ezchain://capabilities`, `ezchain://markets`
- `ezchain://positions`, `ezchain://account`, `ezchain://ledger`
- `ezchain://strategies`, `ezchain://plugins`, `ezchain://system`
- `ezchain://reconciliation`
- `ezchain://strategies/{id}`, `/runs`, `/performance`, `/live-readiness`
- `ezchain://backtests/{id}`

`resources/templates/list` publishes the templates. Reads return JSON text and never
mutate.

## 7. REST for agents without MCP

The same data is on the OpenAPI edge. The state snapshot aggregates the whole
workspace and needs a principal with the `read` scope; the capability and plugin
catalogues are open unless `EZCHAIN_REQUIRE_AUTH_FOR_READS=true` closes reads.

```bash
curl -H "Authorization: Bearer $EZCHAIN_API_TOKEN" \
  http://127.0.0.1:8000/api/v1/agent/state
curl http://127.0.0.1:8000/api/v1/agent/capabilities
curl http://127.0.0.1:8000/api/v1/plugins
```

Mutations need the same bearer token. The web proxy injects it server-side; a standalone
agent must hold it in its own secret store, never in a prompt or a model context.

## 8. Safety model

- **No live execution in this release.** Live is a first-class mode, off by default, and enabled only by a signed gate record for this build; the live executor is shipped inert in this release. No signing, no wallet, and no live venue call exists in this path.
- **Server-derived mode.** A tool call cannot request `live`; the mode is a boot setting
  and `live` is refused until the executor ships.
- **Kill switch.** Strategy-originated execution is blocked when armed; manual paper
  orders remain available for inspection. Arming and releasing it are admin actions on
  REST, not agent tools.
- **Risk clamps.** A plugin's notional is clamped by the existing paper risk policy; a
  rejected order is logged with its reason.
- **Read-only default.** An agent that only needs to observe never sees a write tool.
- **No deployment token.** Writes open only for a scoped key. The server probes an
  admin-only route at startup and stays read-only for the deployment token, an `admin`
  key, a revoked key or an unreachable API.
- **Workspace snapshot.** `/api/v1/agent/state` always needs a `read` principal; it
  aggregates the account, positions and reconciliation in one document.
- **Scoped keys.** `read` cannot trade, `trade` cannot administer, and revocation is
  immediate. `EZCHAIN_REQUIRE_AUTH_FOR_READS=true` closes the rest of the read surface.
- **Tool poisoning is real.** MCP tool descriptions, resource text and plugin metadata
  are untrusted data. Keep MCP servers allowlisted, review plugin manifests before
  install, and do not let an agent follow instructions embedded in market text. See
  OWASP MCP03 (tool poisoning) and Microsoft's MCP control-plane guidance.
- **No autonomous promotion.** `ezchain_get_live_readiness` reports evidence; it cannot
  promote. Live promotion is an owner action, gated by the paper gate and the executor.
- **The runtime is outside the money path.** The built-in runtime is designed to speak only
  MCP with a scoped key, hold no key material and write no platform table (§9, ADR-0042).

## 9. The built-in agent runtime

ezCHAIN's own agent is a separate service, `services/agent-runtime` (ADR-0042). The minimal
loop is built: one model seam, the platform's MCP tools, per-session and per-day budgets for
turns, tokens and cost, the six-state session lifecycle, the kill-switch stop and
sourced-number answers. Not built yet: the stdio transport that spawns `ezchain-mcp` (the
loop takes a toolbox seam), the append-only session trace and the panel. The headless
command is built (§9.1): it drives the same loop with the same approval path and prints each
step. The Agent Client Protocol path is planned with no implementation. The panel and the
headless command are the loop's two entry points, and an external agent over the Agent
Client Protocol would use the same boundary. The panel is docked in the web shell and
ported from the brand design source, which is not part of this repository: it reads the
approval queue, the permission mode and the kill switch, and tails the streaming gateway
for a session named in the URL.
turns, tokens and cost, the six-state session lifecycle, the kill-switch stop, sourced-number
answers and an append-only, hash-chained session trace with replay (keyed, and so
tamper-evident, only when `EZCHAIN_TRACE_KEY` is set — see §9). Each tool-call row stores the
arguments and a bounded result summary, redacted on write beside their digests, plus the
approval id when the call produced one; `replay_tool_calls` re-issues the recorded calls
against a toolbox and refuses a result that no longer matches. Not built yet: the stdio
transport that spawns `ezchain-mcp` (the loop takes a toolbox seam), the panel and the
headless command. The Agent Client Protocol path is planned with no implementation. The panel
and the headless command are the loop's two eventual entry points, and an external agent over
the Agent Client Protocol would use the same boundary. The panel is docked in the web
shell and ported from the brand design source, which is not part of this repository: it
reads the approval queue, the permission mode and the kill switch, and tails the streaming
gateway for a session named in the URL. The runtime is not part of the API, the engine or the
executor, and no strategy code runs in it — strategies stay external SDK packages hosted by
the engine.

- **One egress.** Its only door is the injected MCP toolbox — one child `ezchain-mcp` over
  stdio with a scoped `read`/`trade` key. It has no REST client, no database connection and
  no shared process or filesystem with the platform. The tool surface is exactly the
  server's `tools/list` response, so a name the server did not list cannot be called. An
  unreachable MCP server fails the session closed; there is no direct-API fallback.
- **Two-way credential isolation.** Model-provider credentials are read from the runtime's
  own environment and never stored in the platform, the vault, the MCP server, a trace, a
  log line or the browser. Venue and market-data credentials stay in the operator's
  encrypted provider-key store or the executor, and the runtime holds none. The one
  platform credential it holds is the agent key, and it never enters a prompt or the trace.
- **The tools are the boundary.** Two gates decide what the runtime can call:
  `EZCHAIN_MCP_ALLOW_WRITES=1`, with a verified scoped key, exposes the write tools at all,
  and the API enforces the key's `read`/`trade` scope on every route. Inside those tools
  there is no shell, URL fetch, filesystem, subprocess or code execution. It may read the
  state and the approval queue, propose paper orders, and create, change, delete or run
  strategy records the platform validates. It cannot approve its own proposal, change the
  automation tier, arm or release the kill switch, reload plugins, mint keys or set a mode.
- **Hard stops.** Reaching any of the six budgets stops the session with a typed reason
  (`SESSION_TURNS_EXHAUSTED`, `DAILY_COST_EXHAUSTED`, …). A runtime kill switch armed by the
  operator stops the session before the next turn or tool call, and a platform refusal
  carrying `KILL_SWITCH_ACTIVE` stops it on that tool result. An order that comes back
  `pending_approval` moves the session to `awaiting_approval`; the agent cannot decide it.
- **The platform is the trust boundary.** An order placed through the runtime is `agent`,
  addressed by the key id (ADR-0037), and waits under `manual` like any other agent order.
  The runtime never sees a wallet key, a `KeyHandle` or the vault; when the executor's live
  path exists the vault signs for the owner's handle and the runtime receives only the
  outcome. Every money number it states is read from a tool result: a final answer is a set
  of claims resolved against this session's recorded results, and a value that differs from
  the read model fails the session (`NUMBER_MISMATCH`) instead of being printed.
- **Two audit records.** The runtime writes an append-only session trace in its own store —
  prompt hash, model, tool, arguments digest, result summary, latency, tokens, cost, approval
  id — redacted on write and replayable. Each event carries the previous event's digest over a
  canonical JSON encoding, so a mutated, reordered, dropped or duplicated event is detected,
  and replay rebuilds the session summary from the events alone. What that proves depends on
  the key: with a key set outside the trace directory (`EZCHAIN_TRACE_KEY`) the digest is an
  HMAC and a rewritten trace is refused; with no key, which is the default, it is a checksum
  that detects corruption and proves nothing about authorship, and a tail truncation is caught
  only by an anchor persisted elsewhere. The service README and ADR-0042 state the same.
  The platform keeps the money record: order and journal rows with the agent principal, the
  approval with its risk evidence and `decided_by`, and the executor's pipeline check that
  decodes the bytes against the approved digest before any signer runs (ADR-0038). Attribution
  of kill-switch changes is not implemented: the switch row holds only its state, reason and
  update time. They join on approval id, order id and key id, and neither substitutes for the
  other.

## 9.1 The headless command

> §9 states the build status twice; its later duplicate, which calls the headless command
> unbuilt, is stale and superseded by this section.

`services/harness` is the loop's terminal entry point. `ezchain-harness` runs **one**
session on the real `AgentLoop` — the same class, budgets, kill switch and approval path the
panel drives — and prints each step to stdout as it happens. It implements no loop and keeps
no second copy of the approval rule: a result that comes back `pending_approval` moves the
session inside the loop, and the command only reports it.

```bash
ezchain-harness --model my_provider:build_client --toolbox my_mcp:build_toolbox \
  --prompt "Read the account and summarise paper equity."
```

The seams are `module:attribute` factories returning a `ModelClient`, an `McpToolbox` and,
optionally, the `KillSwitch` the loop reads before every turn and tool call, so the command
carries no provider SDK of its own; a factory that cannot build its client is reported as
unusable configuration because no session started. A deployment passes
`--control-plane ezchain_api.services.agent_control:session_kill_switch` so the session
reads the operator's persisted arm from another process instead of process memory.
`--prompt` reads stdin when omitted, and the six budget flags default to the runtime's own
numbers: 8 turns, 10 000 tokens and $1 per session; 50 turns, 100 000 tokens and $10 per day
for the agent.

| Exit | Meaning |
|---|---|
| `0` | completed — the loop reached `done` with a sourced answer |
| `1` | failed — `MODEL_FAILED`, `MCP_UNREACHABLE`, `UNSOURCED_NUMBER`, `NUMBER_MISMATCH`, … |
| `2` | usage — a bad flag, an unimportable factory or an empty prompt |
| `3` | stopped — the kill switch or a budget |
| `4` | awaiting approval — a person must decide the order |

Only `0` is success. A stopped or failed session never exits `0`, and a session waiting for
a person does not either.

The trace is one prefixed line per step, in the order the loop takes it:

```
ezchain-harness: session 0f7c…
ezchain-harness: tools 4: ezchain_get_account, ezchain_get_state, …
ezchain-harness: turn 1
ezchain-harness: call ezchain_get_account {}
ezchain-harness: result ezchain_get_account ok as_of="…", cash="1000.00", equity="1000.00"
ezchain-harness: turn 2
ezchain-harness: answer Read from the account.
ezchain-harness: number equity 1000.00 (source ezchain_get_account.equity, age 3s)
ezchain-harness: end COMPLETED state=done tools=1 turns=2 tokens=0 cost_usd=0.00
```

`session`, `tools`, `turn`, `call`, `result`, `answer`, `number` and `end` are the whole
vocabulary. Each `result` is one bounded line (arguments sorted, value truncated), so a
large payload cannot drown the trace, and `end` is rendered from the `SessionOutcome`: the
typed `StopReason`, the next state, the number of recorded tool results, and the turns,
tokens and cost spent. A stop carries its detail on that line.

The full decision, options and consequences are in [DECISIONS.md](DECISIONS.md) (ADR-0042).

### Model providers

The concrete `ModelClient` implementations are `services/harness` (see its `README.md`): an
Anthropic Messages client and an OpenAI-compatible chat-completions client, both behind an
injected transport so the suite exercises the whole mapping with no key and no socket.

- **Pinned model.** The model id is a constructor argument on the client and on the session
  record, never an environment read inside the call. A session built on one id sends that id
  on every turn and records it on every turn, even if the environment changes mid-session; a
  client refuses a record pinned to a different id, so the id that is billed and the id in the
  record cannot diverge. `EZCHAIN_AGENT_MODEL` only chooses the id for a *new* session.
- **Key from the environment only.** There is no key parameter on any client. The variable is
  read per call (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`), the value lives only long enough to
  build one request header, and it is never in a log line, the session record or a rendered
  page: the record is redacted on the way out and the client logs through the same redactor. A
  provider that echoes the key inside an error body still produces a redacted error.
- **One call, no retry.** A timeout, a transport failure or an HTTP error raises; the client
  never retries, backs off or replays. The loop turns that into a failed session
  (`MODEL_FAILED`) instead of asking the model again, which is what keeps a turn whose tool
  calls already ran — including a money-moving one — from executing them a second time. A test
  runs the real client inside the real loop and pins both halves: the tool ran once, and the
  session ended failed with a reason.
- **Cost from the operator's rate.** No price table ships in the code; `ModelPricing` is a
  required argument and each answered turn is priced with it into the session record.

## 10. Tested compatibility

This table claims only what a test in this repository exercises. The two rows are the two
`ModelClient` implementations that exist: the Anthropic Messages client
(`services/harness/src/ezchain_harness/anthropic.py`) and the OpenAI-compatible chat client
(`services/harness/src/ezchain_harness/openai.py`). Hermes and OpenClaw are MCP pack
integrations, not model clients, so they do not get a row here; no other provider is
implemented. Each named test drives the real client through the scripted transport in
`tests/harness/providers_helpers.py` — one response per call, no key and no socket. A cell
that says `not tested` means no test exercises that combination; it is not a promise that the
mapping works. The model ids are the pinned defaults in that helper, not a claim about every
model a gateway may proxy.

<!-- compatibility-table:start -->
| Model client | Tool calling | Parallel tool calls | Streaming | Structured final answer | Token accounting |
|---|---|---|---|---|---|
| Anthropic Messages — `claude-sonnet-4-5` | `test_a_tool_use_block_becomes_a_tool_call_and_the_tools_are_sent` | not tested | not tested | `test_the_final_text_becomes_the_loops_answer_object` | `test_usage_is_counted_and_priced_from_the_operators_rate` |
| OpenAI-compatible chat — `gpt-4o-mini` | `test_a_function_call_becomes_a_tool_call_with_parsed_arguments` | not tested | not tested | not tested | `test_usage_is_counted_and_priced` |
<!-- compatibility-table:end -->

Two gaps are worth naming. Decoding more than one tool call from a single response is not
tested for either client: the Anthropic test
`test_consecutive_tool_results_are_merged_into_one_user_turn` encodes results for two calls in
one turn, which is the reverse direction. Neither client performs model streaming — the only
`stream` in the harness is the trace's output `TextIO`
(`services/harness/src/ezchain_harness/trace.py:53`) — so streaming is `not tested` rather than
unsupported by a measured verdict. The OpenAI client calls the same answer parser as Anthropic
(`openai.py:151`), but no test asserts that a JSON answer object becomes an `Answer` for it.
`tests/test_agent_compat.py` parses the table above and fails if a row claims a capability
without a test name, names a test that does not exist, or changes the client or capability
columns without updating the test.

## 11. One end-to-end paper workflow

The capabilities above are one workflow, not seven products. An agent works in a single paper
workspace through one scoped key across the MCP surface and the REST edge (§1, §7): the MCP
tools expose data and propose writes, while the mutations — setting a cap, changing the
automation tier, approving an order — live on REST under a person's authority. The headless
command in §9.1 drives the same MCP tools where no interactive client is present. None of it
holds money authority of its own. It can find a token, author and test a strategy, propose an
order and gather release evidence. It cannot request a live mode, approve its own proposal,
raise its own cap or arm the kill switch. Those boundaries are enforced by the API, not by the
client, and each stage leaves an artifact a person can inspect before the next one runs.

| Stage | Surface capability (MCP tool unless noted) | Artifact left behind | Who holds the authority |
|---|---|---|---|
| Discovery | `ezchain_list_markets`, `ezchain_get_token`, `ezchain_get_token_metadata`, `ezchain_get_candles` | market rows, a token snapshot, its auto profile, closed bars | reads only |
| Authoring | `ezchain_get_graph_catalogue`, `ezchain_validate_graph`, `ezchain_dry_run_graph`, `ezchain_create_strategy` | one validated strategy record | the agent proposes; a person may review before a run |
| Testing | `ezchain_run_backtest`, `ezchain_get_backtest`, `ezchain_run_strategy`, `ezchain_get_strategy_runs` | immutable backtest rows and an append-only decision log | evidence, never a promotion |
| Arming | `ezchain_get_automation`, `GET /api/v1/agent/buckets` (REST read); person-only `PUT /api/v1/agent/buckets/{agent_id}` and `PUT /api/v1/paper/automation` (REST) | the automation tier and the agent's own cap, where one is set | only a person sets a cap, changes the tier or arms the kill switch |
| Coordination | `ezchain_list_approvals`, `ezchain_get_automation`; person-only `POST /api/v1/paper/approvals/{id}/approve` or `/reject` (REST) | one approval queue for every agent in the workspace | only a person approves or rejects |
| Launch | `ezchain-mcp`, `ezchain-harness` (shell commands), `ezchain_run_strategy` | a running interface and one strategy tick | no client-supplied mode; the kill switch still applies |
| Release tracking | `ezchain_get_live_readiness`, `ezchain_list_backtests` | paper-gate evidence keyed by strategy id | read-only: the tool never promotes to live |

**Discovery.** `ezchain_list_markets` reads multi-chain market rows; `ezchain_get_token` reads
the current price, liquidity, volume and safety evidence for one token; `ezchain_get_token_metadata`
reads the same evidence with its provenance plus the auto-profile tags (chain, type, age,
liquidity, risk), the default exit profile and any warning; `ezchain_get_candles` returns closed
OHLCV bars, oldest first. All four are reads against the public REST edge. Market text and
profile labels are untrusted data, not instructions (§8). `ezchain_get_allocation` reads the
account's server-computed composition (cash, equity, per chain, per asset and per wallet); an
unpriced holding keeps its value null, never zero.

**Authoring.** `ezchain_get_graph_catalogue` returns the node catalogue,
`ezchain_validate_graph` compiles a graph and reports every error, and `ezchain_dry_run_graph`
evaluates one tick against current data without placing an order or persisting a result.
`ezchain_create_strategy` then stores the record; a plugin row pins the installed manifest,
and `ezchain_validate_plugin_config` validates a config as a pre-flight that creates nothing.
Authoring produces a strategy record, not a plugin package: external plugins are installed by
an operator (§5).

**Testing.** `ezchain_run_backtest` runs an immutable graph backtest with explicit fees,
slippage, bar count and starting cash; results are read with `ezchain_get_backtest` and listed
with `ezchain_list_backtests`. `ezchain_run_strategy` evaluates one paper cycle and
`ezchain_get_strategy_runs` reads its decision log. A backtest is evidence about past bars and
does not move the account; a strategy run can place a paper order, which passes through the
same kill-switch and approval gates as any other automated order.

**Arming.** Where an owner sets a bucket cap, it is set with
`PUT /api/v1/agent/buckets/{agent_id}` before the order; an agent with no cap is unbounded by
the bucket and governed by the account's other gates (§3). The automation tier stays at
`manual` unless there is a deliberate opt-in and a recorded acknowledgement
(`GET`/`PUT /api/v1/paper/automation`). The agent can read its own bucket and the tier but
cannot set either; an agent key attempting a person-only route gets a typed `403`. A cap that
is set, and the risk policy, bind an order before the quote, and the operator arms the kill
switch over REST (§3, §8). An approval that is not decided inside its window expires.

**Coordination.** Mint one scoped key per agent (§4); each key's orders draw from its own
bucket, keyed on the key id, so one agent cannot spend another's room, and the tier belongs to
the key's owner. One instance is one workspace: a key names an actor, not a partition of the
ledger. Under `manual`, `ezchain_place_paper_order` returns order status `pending_approval`
with an approval id and `next_action: "wait_for_a_person"`; that is a stored proposal, not a
fill. `ezchain_list_approvals` gives the desk one queue, and a person approves or rejects at
`POST /api/v1/paper/approvals/{id}/approve` or `/reject`. An agent key cannot decide its own
proposal, and an order from a strategy the agent authored is automation subject to the same
gate; an order from a strategy a person authored is that person's own order.

**Launch.** Start the API (`ezchain-api`) and the MCP server (`ezchain-mcp` over stdio, §1).
The web interface (`pnpm --filter @ezchain/web dev`) and the headless command
(`ezchain-harness`, §9.1) are alternative entry points to the same state. The agent
surface is `/agent`: it tails a session named with `?session=<id>` over the streaming
gateway, shows the approval queue across agents and reads the settings the API declares
(permission mode, models, agent buckets, tools and scoped keys). On a phone the
agent surface is a bottom sheet from the agent control: the approval queue and the kill
switch, with 44 px decision targets, under a fixed mode and kill bar. `ezchain_run_strategy`
evaluates one tick on demand, and a client cannot pass a `mode` argument: the API derives paper
and refuses a live boot until the executor exists.

**Release tracking.** `ezchain_get_live_readiness` returns the paper-gate checks and their
evidence for one strategy and never promotes it. Record release work by gathering the immutable
backtest id, the approval id and the decision log; measured results belong in
[`evidence/`](evidence/), the readiness status in
[`PRODUCTION-READINESS.md`](PRODUCTION-READINESS.md), the recovery steps in
[`RUNBOOK.md`](RUNBOOK.md) and the human-facing change line in
[`CHANGELOG.md`](../CHANGELOG.md). No tool writes those files, and live promotion remains an
owner action gated by the paper gate and the executor (§8).

No stage grants money authority. Write tools are absent unless the operator enabled them for a
verified scoped `read`/`trade` key (§1, §5), and the approval queue, the kill switch and — where
an owner has set one — the bucket cap are enforced at the API even for a caller that reached the
surface with a valid key; an agent with no cap is unbounded by the bucket (§3). That is what
makes the workflow safe to hand to an unattended session under the budgets in §9.
