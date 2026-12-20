# ezCHAIN

[![License: AGPL-3.0-or-later](https://img.shields.io/badge/license-AGPL--3.0--or--later-blue)](LICENSE)
[![Status: alpha](https://img.shields.io/badge/status-alpha-orange)](docs/PRODUCTION-READINESS.md)
[![Security policy](https://img.shields.io/badge/security-policy-informational)](SECURITY.md)

**One open-source, multi-chain crypto trading app. Paper and live modes. Your strategies.**

> **Language policy (ADR-0054):** Python owns the product process, the API and the live
> execution path. Rust owns the signer boundary, the parity-proven money kernels, the
> independently verifiable ledger seal and replay, and the shipped operator CLI. P2P and
> consensus stay frozen until a second machine must agree on the same tape; unreachable and
> duplicate crates are not migration progress. Custody is a separate decision (ADR-0055).
> **TypeScript** owns the UI. Live is a first-class mode, off by default, and enabled only
> by a signed gate record for this build. The live executor is shipped inert in this
> release, so live trading is not enabled.

ezCHAIN is a self-hostable trading workstation: multi-chain market browsing, a real ledger,
live-market positions on PAPER fills, automations, signals, backtests and a strategy plugin
SDK. It ships with **no strategies** — the platform, not the alpha, is the product.

> **ALPHA — NOT READY FOR REAL-MONEY TRADING.**
> Live is a first-class mode, off by default, and enabled only by a signed gate record
> for this build. The live executor is shipped inert in this release, so no live order is
> executed. The plugin SDK, agent packs and HTTP surface may change between minor
> releases. Use it to research, paper-trade and build integrations; do not point it at
> funds. See [docs/PRODUCTION-READINESS.md](docs/PRODUCTION-READINESS.md) for what is
> measured and what is still missing.

> Status: **Alpha — production operations + strategy SDK v1**. Continuous
> all-chain market observation, per-chain quote ladders, an append-only paper ledger with
> positions/PnL, user-defined declarative and visual graph strategies, **external Python
> strategy plugins** in a supervised worker, a backtester, persisted kill switch,
> reconciliation, bearer-authenticated mutations, Alembic migrations, structured
> logs/metrics, a complete operator surface, **first-class Hermes/OpenClaw packs**, scoped
> agent keys, an **MCP server**, and a stress harness. Live is a first-class mode, off by
> default, and enabled only by a signed gate record for this build; the live executor is
> shipped inert in this release, so no live order is executed and there is no fiat rail.
> Verified vs unverified is recorded in
> [docs/PRODUCTION-READINESS.md](docs/PRODUCTION-READINESS.md).

## Releases and roadmap

0.1.0 is the first public release; it is unreleased. The [changelog](CHANGELOG.md) records
each change with its issue or pull request, the [release notes](docs/release-notes/) record
each version, and the [public roadmap](ROADMAP.md) sets out what is planned. No dates
are promised and no `0.x` release enables real-money trading.

## Six structural edges, each with its evidence

**Self-custody and local keys.** Keys stay on the operator's machine. The
contract in [docs/CONTRACT.md](docs/CONTRACT.md) restricts key material to the
executor service, excludes it from the web bundle, API responses, logs and
strategy plugins, and records that ezCHAIN holds no key custody; the PAPER
stack ships with no keys and no signing
([docs/PRODUCTION-READINESS.md](docs/PRODUCTION-READINESS.md)).

**Real ledger, both modes.** Cash, size and realized PnL exist only as
append-only `ledger_entries`, and every fill writes its journal entries in the
same transaction as the position update
([docs/CONTRACT.md](docs/CONTRACT.md)). Verified PAPER buy and sell fills,
balanced ledger groups, idempotent order submission and an independent
cash-versus-fills reconciliation check are recorded with their commands and
results in [docs/PRODUCTION-READINESS.md](docs/PRODUCTION-READINESS.md), so
paper numbers can be re-checked instead of trusted.

**Strategies as plugins, with no bundled alpha.** ezCHAIN ships no strategies
([docs/PRODUCT.md](docs/PRODUCT.md)). A strategy is an external, versioned
plugin package implementing the Apache-2.0 SDK manifest and intent interface;
platform code never imports a hardcoded strategy
([docs/CONTRACT.md](docs/CONTRACT.md),
[packages/sdk-py/README.md](packages/sdk-py/README.md),
[docs/STRATEGY-SDK.md](docs/STRATEGY-SDK.md)). The host owns market data, risk,
sizing, quoting, execution and accounting; a plugin returns intents.

**An MCP and agent surface with scoped keys.** Agents connect through an
MCP server with read tools and resources open and paper-order mutation tools
hidden unless explicitly enabled and still bearer-authenticated, with
least-privilege scoped keys for each agent
([docs/PRODUCTION-READINESS.md](docs/PRODUCTION-READINESS.md),
[apps/mcp/](apps/mcp/), [docs/AGENT-INTEGRATION.md](docs/AGENT-INTEGRATION.md)).
The agent host applies its own approval policy to those tools. There is no
live order tool; the API refuses live execution mode until the executor ships
(see the status note at the top of this file).

**One open codebase.** The trading application is AGPL-3.0-or-later
([LICENSE](LICENSE)); the strategy plugin SDK is Apache-2.0 so that strategies
can be distributed under any license
([packages/sdk-py/README.md](packages/sdk-py/README.md)). The full repository
is one local checkout: web app, API, engine, adapters, strategy SDK and the
MCP server, with one Docker compose stack for the PAPER deployment
([infra/compose.yaml](infra/compose.yaml)).

**Multi-chain observation.** Market observation runs through capability-based
chain adapters and a 25-chain registry ([packages/adapters/](packages/adapters/)),
not chain-name branches. Verification on 2026-10-23 recorded 22 of 25 chains
returning market snapshots, 3 returning no data, and 0 errors, with source and
age carried on every row
([docs/PRODUCTION-READINESS.md](docs/PRODUCTION-READINESS.md)). Chains without
data stay unknown, never zero.

## Disclaimer

Read [DISCLAIMER.md](DISCLAIMER.md) before using ezCHAIN. Use it at your own risk: it
comes with no warranty (AGPL-3.0, sections 15 and 16), it can have bugs, and your
decisions and losses are your own. Nothing here is financial advice. Test on paper first.

Live is a first-class mode, off by default, and enabled only by a signed gate record for this build. The live executor is shipped inert in this release, so live trading is not enabled. ezCHAIN is not financial advice, and trading digital assets can result in loss.

The wording awaits the maintainer's reading and a lawyer's check before real-money mode.

## Honest limits — what ezCHAIN does not do

- **Alpha — not ready for real-money trading.** Live is a first-class mode, off by
  default, and enabled only by a signed gate record for this build. The live executor is
  shipped inert in this release, so no live order is executed. Use the app to research,
  paper-trade and build integrations; do not point it at funds (see the status note at the
  top of this file).
- **Live execution is gated and inert.** There is no live order in this release. Live mode
  requires a signed gate record bound to the build, and the live executor remains shipped
  inert (`LIVE_EXECUTOR_SHIPPED = False`) until the owner enables it
  ([docs/PRODUCTION-READINESS.md](docs/PRODUCTION-READINESS.md)).
- **No fiat rail.** There is no fiat on-ramp, no lending and no copy-trading
  funnel ([docs/PRODUCT.md](docs/PRODUCT.md),
  [docs/PRODUCTION-READINESS.md](docs/PRODUCTION-READINESS.md)).
- **No user-supplied keys stored.** The platform stores no keys for the
  operator: key material never appears in the web bundle, API responses,
  logs, traces or strategy plugins
  ([docs/CONTRACT.md](docs/CONTRACT.md)).
- **The agent runtime's session trace is tamper-evident only when it is keyed.** Each
  session writes an append-only, hash-chained trace
  ([services/agent-runtime/README.md](services/agent-runtime/README.md), ADR-0042). With
  `EZCHAIN_TRACE_KEY` set outside the trace directory, every event's digest is an HMAC, so a
  forged tail or a rewritten chain is refused; with no key, which is the default, the digest
  is a bare checksum that detects corruption and proves nothing about who wrote the file —
  anyone who can write it can recompute the chain. In either mode a truncation is caught only
  by an anchor persisted elsewhere, and neither mode notarises time. The docs state this
  exactly and nowhere claim more.
- **No bundled strategy and no measured live edge.** The platform is the
  product; any edge lives in a plugin the operator installs and validates in
  PAPER mode first.

## Why this exists

Four earlier trading bots proved the pieces but never the product:
monoliths that grew to hundreds of thousands of lines, three position-tile
implementations, ledgers that disagreed with themselves, strategies hard-wired
into the engine, and one chain only.
ezCHAIN inverts that: a small, boring, modular platform with hard invariants, where a
strategy is a removable rule set and a chain is an adapter.

Read the [ADR log](docs/DECISIONS.md) for the decisions behind the platform and
[ROADMAP.md](ROADMAP.md) for what is current and what is next.

## What is in this repo

| Path | What |
|---|---|
| `apps/web/` | Next.js UI: dashboard, positions, markets, token page, strategies, visual graph builder, performance, activity/ledger, reports, risk, alerts, chains, operations |
| `apps/api/` | FastAPI edge: live markets, quotes, paper orders, strategy CRUD/run |
| `services/engine/` | Declarative strategy evaluator and scheduler |
| `packages/core-py/` | Domain, append-only ledger, paper accounting, risk, strategy rules |
| `packages/sdk-py/` | Apache-2.0 strategy plugin SDK (manifest, context, intents) |
| `packages/adapters/` | DexScreener market data, Jupiter quotes, 25-chain registry |
| `apps/mcp/` | MCP 2025-11-25 server for Hermes, OpenClaw and other agents |
| `integrations/` | Hermes skill/installer and OpenClaw Agent Plugins bundle |
| `packages/ui/` | Generated design tokens shared by the web app |
| `docs/` | API contract, product, architecture, domain, chains, infra, security and production readiness |
| `design/wireframe/` | 32-page clickable low-fi wireframe (open `index.html`) |
| `infra/` | Docker Compose PAPER stack, Caddy edge, Prometheus, future-service blueprint |
| `tools/` | Local gates, setup and the combined dev runner |

## Principles

1. **The ledger is the only accountant.** Cash is `SUM(ledger_entries.usd_value)`; every
   fill writes its journal entries in the same transaction as the position update.
2. **One execution path.** Paper, testnet and live share the same pipeline; only the venue
   adapter and custodian differ. Live is a first-class mode, off by default, and enabled only
   by a signed gate record for this build; the live executor is shipped inert in this release.
3. **Strategies are user-defined packages, never platform code.** The platform
   ships declarative momentum/dip/DCA/threshold rules and loads external Python
   plugins in a supervised worker; no strategy lives in this repository.
4. **Every number has one home.** Config is schema-validated; the UI reads it; nothing
   re-declares a default.
5. **Chains are adapters.** A capability matrix, not `if chain == "solana"` branches.
6. **Measured, not vibes.** Backtests and paper gates are mandatory before live; claims
   name their data population and harness.

## Native desktop app

ezCHAIN also ships as a native Linux desktop app: a real window with a bundled Next
server and a frozen FastAPI sidecar on an embedded SQLite database. It needs no Docker,
Postgres or separately started API, never exposes a public listener, and stays alive in
the tray with sidecar supervision.

```bash
bash tools/build-desktop.sh --package
# AppImage and .deb land in apps/desktop/dist/
```

See [docs/DESKTOP.md](docs/DESKTOP.md) for install, data/log paths, recovery and
cross-platform status. The AppImage launch, trader flow, persistence and sidecar recovery
are verified on Linux. The `.deb` is built but its install flow was not exercised; macOS
and Windows are not built or verified.

## Quick start — live paper slice

Requires Node 22 + pnpm 9, Python 3.11, Postgres 16 and the **Rust toolchain** (install
it with [rustup](https://rustup.rs); the native build needs no Docker).

```bash
createdb ezchain                 # once
cp .env.example .env             # DB URL, API URL, paper limits
bash tools/setup-web.sh
PYTHON=python3.11 bash tools/setup-python.sh
bash tools/build-native.sh       # build/install the abi3 ezchain-bridge extension into .venv
.venv/bin/alembic -c apps/api/alembic.ini upgrade head   # once, forward-only
bash tools/dev.sh                # API on :8000, web on :3000
open http://localhost:3000
```

Want bare `http://localhost` (port 80)? Run the dev server as above, then in a second
terminal:

```bash
sudo node tools/serve-80.mjs      # http://localhost → 127.0.0.1:3000
```

It is a raw TCP forwarder with no dependencies, so it also carries the HMR WebSocket. The
port below 1024 needs root; the app itself keeps running unprivileged. `--listen`/`--target`
change the ports.

Both setup scripts install from the committed locks, not from the ranges: Python via
`requirements.lock` with `--require-hashes`, Node via `pnpm-lock.yaml --frozen-lockfile`.
`python3 tools/check_pins.py --fast` verifies the pins without a network; the pin, audit
and update ritual is [docs/DEPENDENCIES.md](docs/DEPENDENCIES.md).

The API and executor call a compiled PyO3 bridge for money conversion and scope
normalisation (ADR-0052). There is **no Python fallback**: without the extension every
wrapper raises `NativeBridgeUnavailable`, so the app and the gate fail closed. Build it
once per venv with `bash tools/build-native.sh` — idempotent, host-native on macOS and
Linux, using the committed Cargo lock and the linker flags in `rust/.cargo/config.toml`.
Windows is not supported or verified. The gate (`bash tools/ci.sh`) has the same
prerequisite; see [docs/SELF-HOSTING.md](docs/SELF-HOSTING.md#3-server-sizing-and-prerequisites)
and [rust/ezchain-bridge/README.md](rust/ezchain-bridge/README.md).

- API docs: <http://127.0.0.1:8000/docs> · contract: [docs/API.md](docs/API.md)
- Reason codes (every refusal and its meaning): [docs/REASON-CODES.md](docs/REASON-CODES.md)
- Plugin catalogue: <http://127.0.0.1:8000/api/v1/plugins>
- Agent state: <http://127.0.0.1:8000/api/v1/agent/state> (needs a `read` principal)
- Agent keys: `/api/v1/agent/keys` (admin only; tokens shown once)
- Liveness/readiness: `/healthz` and `/readyz` (the latter includes the migration head)
- Live markets: `/markets` · token/ticket: `/tokens/{chain}/{address}`
- Paper positions: `/positions` · user strategies: `/strategies`

### Mutations need a bearer token

Reads (`GET`/`HEAD`/`OPTIONS`) are open. Every other request under `/api/` requires
`Authorization: Bearer <EZCHAIN_API_TOKEN>`. The web server injects the token in its
`/api/[...path]` proxy; the browser never receives it. In local dev an unset token still
allows mutations and logs one warning. Production **refuses to start** without a token of
at least 32 characters, `EZCHAIN_AUTO_CREATE_SCHEMA=false`, a non-default database URL
with a password, `EZCHAIN_DATA_MODE=live`, and no `*` CORS origin.

```bash
openssl rand -hex 32             # put this in EZCHAIN_API_TOKEN for the API and web
```

Existing local databases created by `create_all()` before Alembic are unstamped:
`/readyz` reports `migration: missing`. Verify the schema matches the models, then run
`alembic -c apps/api/alembic.ini stamp 0001_baseline` once, then run
`alembic -c apps/api/alembic.ini upgrade head` so the forward-only 0002 index is
applied. Never stamp a production database.

For deterministic UI work and Playwright, set `EZCHAIN_WEB_MODE=fixture` and build with
`EZCHAIN_WEB_FIXTURES=1`: fixture mode is compiled in at build time, so a live build has no
runtime switch that can select it. Every fixture is labelled `FIXTURE` and never presented
as live.

## Strategy plugins and agents

Strategies are external packages, not code in this repository. Install a plugin into the
API/engine environment (or point `EZCHAIN_PLUGIN_PATHS` at a directory), then reload:

```bash
pip install ./my-strategy
curl -X POST -H "Authorization: Bearer $EZCHAIN_API_TOKEN" \
  http://127.0.0.1:8000/api/v1/plugins/reload
```

A plugin returns intents; the host owns risk, sizing, quotes, execution and the ledger.
It runs in a supervised worker with a timeout, memory cap, scrubbed environment and crash
quarantine. This is containment, not a sandbox: install only code you trust.

Agents connect through MCP:

```bash
pip install -e apps/mcp
EZCHAIN_API_URL=http://127.0.0.1:8000 ezchain-mcp              # read-only
EZCHAIN_MCP_ALLOW_WRITES=1 EZCHAIN_API_TOKEN=ezk_… ezchain-mcp # scoped key, paper mutations
```

`EZCHAIN_API_TOKEN` in that second line is the scoped agent key below, never the
deployment token. The server probes the admin-only key route at startup: a credential
that answers there keeps the server read-only, and the agent is told how to mint a
scoped key. Kill-switch release and plugin reload are not on the agent surface at all.

One-command harness packs:

```bash
bash integrations/hermes/install.sh        # skill + printed hermes mcp add command
openclaw plugins install ./integrations/openclaw --accept-capabilities
```

Mint a scoped key for each agent (admin token, shown once):

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/agent/keys \
  -H "Authorization: Bearer $EZCHAIN_API_TOKEN" \
  -H 'content-type: application/json' \
  -d '{"subject":"hermes","scopes":["read","trade"]}'
```

Read [docs/STRATEGY-SDK.md](docs/STRATEGY-SDK.md),
[docs/AGENT-INTEGRATION.md](docs/AGENT-INTEGRATION.md) and
[integrations/README.md](integrations/README.md). There is no live order tool. Live is a
first-class mode, off by default, and enabled only by a signed gate record for this build;
the live executor is shipped inert in this release.

## Wireframe

```bash
npx serve design/wireframe      # or any static file server
```

## Docker quick start — PAPER stack

Docker Engine 24+ with Compose v2. The stack builds the API and web images from this
repository, runs Postgres 16 and an Alembic migration job, and publishes only Caddy.

```bash
cp infra/.env.example infra/.env

# Edit infra/.env and set both required secrets:
#   POSTGRES_PASSWORD=<long random value>
#   EZCHAIN_API_TOKEN=<at least 32 random characters>
# If the edge runs on a different origin, set EZCHAIN_PUBLIC_URL to that exact origin.
openssl rand -hex 32   # run twice: once for the password, once for the token

docker compose -f infra/compose.yaml up --build -d
docker compose -f infra/compose.yaml ps
open http://localhost:8080
```

The first `up` builds `ezchain/api:local` and `ezchain/web:local`, waits for Postgres,
runs `alembic upgrade head`, then starts the API, web and Caddy. The API does **not**
create tables itself (`EZCHAIN_AUTO_CREATE_SCHEMA=false`); a failed migration stops the
rollout before the API starts.

**Verification status (2026-10-22):** the Dockerfiles, Compose file, Caddyfile and YAML were
built and run on Docker 29.9.2 / Compose v5.6.1. `docker compose -p ezchain-verify -f infra/compose.yaml up --build -d`
succeeded; all five services healthy; migration exited 0 at head `0003_paper_fill_order`;
`/healthz` and `/readyz` 200; paper BUY filled through the edge; restart and backup drills passed.
See [docs/evidence/p0-production/docker-up.md](docs/evidence/p0-production/docker-up.md).

| URL | What |
|---|---|
| <http://localhost:8080> | Web app (markets, positions, strategies) |
| <http://localhost:8080/healthz> | API liveness |
| <http://localhost:8080/readyz> | API readiness, including the database |
| `/metrics` (API only) | Prometheus metrics; not published by the edge; requires the operator token off loopback |
| `http://localhost:8080/api/v1/...` | API through the edge; the Next.js route handler adds the bearer token server-side |

The interactive OpenAPI UI is **not** published by the edge. On a trusted machine,
uncomment the `/docs*` and `/openapi.json` handlers in `infra/Caddyfile`, or run the API
and web locally with `tools/dev.sh`.

Operational detail — services, networks, backups, migration and rollback — is in
[docs/INFRA.md](docs/INFRA.md) and [docs/RUNBOOK.md](docs/RUNBOOK.md). To run it on a
server you own, use the one-command installer described in
[docs/SELF-HOSTING.md](docs/SELF-HOSTING.md). Services that do not exist yet (Redis, NATS,
executor, ingest, a standalone engine) are recorded in `infra/compose.blueprint.yaml` and
are not part of this stack.

## Trademark and official channels

The ezCHAIN name and logo are trademarks, separate from the AGPL and Apache code licences
([TRADEMARKS.md](TRADEMARKS.md)). The canonical domain and repository are
`github.com/0xJ1nn/ezchain`, and the tagged releases in that repository are the only official
builds. No other domain, download site, social account, token or hosted service is an
official ezCHAIN channel, and the project does not endorse third-party products.

Official releases sign the archive checksum, the funding configuration and each build's
attestation with the maintainer's release key. The public half of that key, its fingerprint and
the signed assets are published by the maintainer with the first signed tag; a source checkout
carries none of them. The steps for checking a download are in
[docs/RELEASES.md](docs/RELEASES.md). Verify a release before running it. Settings → General
shows a positive build badge only when the running build's attestation verifies against a key
whose fingerprint matches the published one; when it does not, the page says why.

Forking is welcome under the code licences, but a fork that is distributed or hosted must use
its own name and logo, keep the [NOTICE](NOTICE) file and remove the ezCHAIN marks from its
interface and listings. Describing a project as based on ezCHAIN is permitted; presenting it
as ezCHAIN is not.

## Contributing

**Contributors are most welcome.** The project is alpha and deliberately small; the most
useful contributions are:

- **Strategy plugin authors** — build against `packages/sdk-py`, add tests, and send the
  manifest plus evidence. No strategy code is merged into this repository.
- **Agent integration testers** — run `integrations/hermes` and `integrations/openclaw`
  against Hermes/OpenClaw releases and report breakage with the version and probe output.
- **Chain and venue adapters** — one adapter package, one contract suite, no cross-chain
  conditionals.
- **Docs and reproducibility** — a measured README, a failing-then-passing test, or a
  clearer runbook is a real contribution.

Start with [CONTRIBUTING.md](CONTRIBUTING.md), [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
and the [issue templates](.github/ISSUE_TEMPLATE/). Good first issues are labelled
`good first issue`; design and architecture changes need a recorded decision before code.
Read [docs/STRATEGY-SDK.md](docs/STRATEGY-SDK.md) for plugins and
[integrations/README.md](integrations/README.md) for the agent packs.

## License

ezCHAIN is free and open source under AGPL-3.0-or-later, for personal and commercial use.
Strategies authored by users are their own; the plugin SDK is Apache-2.0 so strategies can be
distributed under any license.

You may run, change, sell or host ezCHAIN under the AGPL. The ezCHAIN name and logo are
trademarks and do not come with the code: a fork, build or hosted service must use its own name
unless it has written permission ([TRADEMARKS.md](TRADEMARKS.md)). The project holds no user
keys or funds; how it is funded, and what it will never charge for, is in
[docs/FUNDING.md](docs/FUNDING.md). Official donation addresses and the sponsorship account
come from one file, [config/funding.json](config/funding.json); no entry is set yet, so the
Donate popover shows "Not set yet" and disables copy and QR.
