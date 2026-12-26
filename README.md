<div align="center">

<img src="apps/desktop/resources/icon.png" alt="ezCHAIN logo" width="96" height="96">

# ezCHAIN

**One open-source, multi-chain crypto trading app.<br>Your machine. Your keys. Your strategies.**

[![License: AGPL-3.0-or-later](https://img.shields.io/badge/license-AGPL--3.0--or--later-2fe6a0?style=flat-square)](LICENSE)
[![Plugin SDK: Apache-2.0](https://img.shields.io/badge/plugin%20SDK-Apache--2.0-2fe6a0?style=flat-square)](packages/sdk-py/README.md)
[![Status: alpha](https://img.shields.io/badge/status-alpha-orange?style=flat-square)](docs/PRODUCTION-READINESS.md)
[![Mode: paper](https://img.shields.io/badge/mode-paper-5cc8ff?style=flat-square)](#safety-first)

[Quick start](#quick-start) · [Features](#what-you-get) · [How it works](#how-it-works) · [Plugins and agents](#plugins-and-agents) · [Roadmap](ROADMAP.md) · [Contributing](#contributing)

<br>

<img src="docs/screenshots/home.webp" alt="The ezCHAIN home page in paper mode: portfolio value, allocation, risk and two holdings" width="100%">

</div>

<br>

ezCHAIN is a trading workstation you run yourself. Browse live markets across chains, practise
trades against real prices, and check every number in an append-only ledger. It ships with
**no strategies**: the platform is the product, and you bring the ideas.

> [!WARNING]
> **ALPHA — NOT READY FOR REAL-MONEY TRADING.** Paper is the only mode that can execute in
> this release. Use it to research, paper-trade and build integrations; do not point it at
> funds. [Production readiness](docs/PRODUCTION-READINESS.md) records what is measured and
> what is still missing.

## What you get

| Feature | What it does |
|---|---|
| 🌐 **Live markets** | A registry of 25 chains in one screener; 22 returned data in the [last recorded scan](docs/evidence/p0-production/README.md). Every value shows its source and age, and missing data stays unknown, never zero. |
| 🧾 **A real ledger** | Paper fills at live market prices, written to an append-only journal. A separate check reconciles cash against fills. |
| 🛡️ **Risk controls** | Position limits, a daily loss stop, exits and a kill switch that survives a restart. If risk or a quote is unknown, no order is placed. |
| 🧩 **Strategy plugins** | Bring your own Python strategies through an Apache-2.0 SDK, or build rules in the visual graph editor. |
| ⏪ **Backtests** | Test an idea on past data, then in paper mode, before trusting it. |
| 🤖 **Agent access** | An MCP server with a scoped key for each agent. It starts read-only, and there is no live order tool. |
| 🔑 **Self-custody** | Keys stay on your machine. The paper stack ships with no keys and no signing. |

<br>

<div align="center">

<img src="docs/screenshots/markets.webp" alt="The markets page: tokens across 25 chains with price, volume, liquidity and the age of each value" width="100%">

<sub>Paper mode with live market prices, captured on 26 December 2026. The balance is practice money and no order reached a venue.</sub>

</div>

## Quick start

You need Docker Engine 24+ with Compose v2.

```bash
git clone https://github.com/0xJ1nn/ezchain.git
cd ezchain
cp infra/.env.example infra/.env
openssl rand -hex 32   # run twice: once for the password, once for the token
```

Put the two values in `infra/.env` as `POSTGRES_PASSWORD` and `EZCHAIN_API_TOKEN`, then:

```bash
docker compose -f infra/compose.yaml up --build -d
```

Open <http://localhost:8080>. The first build takes a while.

This stack was last verified on 22 October 2026. The database migrations have moved since, so a
fresh check is [still open](docs/PRODUCTION-READINESS.md).

<details>
<summary><b>Run it without Docker</b></summary>

<br>

You need Node 22, pnpm 9, Python 3.11, Postgres 16 and [Rust](https://rustup.rs).

```bash
createdb ezchain                 # once
cp .env.example .env             # DB URL, API URL, paper limits
bash tools/setup-web.sh
PYTHON=python3.11 bash tools/setup-python.sh
bash tools/build-native.sh       # build/install the abi3 ezchain-bridge extension into .venv
.venv/bin/alembic -c apps/api/alembic.ini upgrade head   # once, forward-only
bash tools/dev.sh                # API on :8000, web on :3000
```

Open <http://localhost:3000>.

</details>

<details>
<summary><b>Other ways to run it</b></summary>

<br>

- **On your own server:** the one-command installer is in [docs/SELF-HOSTING.md](docs/SELF-HOSTING.md).
- **As a Linux desktop app:** build the AppImage or `.deb` with [docs/DESKTOP.md](docs/DESKTOP.md).
  The current AppImage passed [ten launches out of ten](docs/evidence/desktop/linux-package.md) on one machine.
- **On macOS or Windows:** no download yet. Unsigned Apple-silicon builds were made, but macOS blocks them
  until they are signed. Windows is not built.

</details>

Ports, tokens, fixtures and troubleshooting are in [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## How it works

Paper, testnet and live share one path. Only the venue at the end changes.

```mermaid
flowchart LR
  S[Your click,<br/>strategy or agent] --> I[Intent]
  I --> R{Risk check}
  R -->|refused| N[No order,<br/>with a reason]
  R -->|allowed| Q[Quote]
  Q --> O[Order]
  O --> F[Fill]
  F --> J[(Append-only<br/>ledger)]
  J --> P[Positions<br/>and P&L]
```

1. **The ledger is the only accountant.** A fill and its journal entries are saved together or not at all.
2. **Unknown means no.** A missing quote, a stale price or an unreachable risk check stops the order.
3. **Strategies are plugins.** None live in this repository.
4. **Chains are adapters.** The core never branches on a chain's name.
5. **Measured, not vibes.** Claims link to the [evidence](docs/evidence/) behind them.

Python runs the product and API, Rust runs the money checks and ledger proofs, and TypeScript runs
the interface. The full rules are in [docs/CONTRACT.md](docs/CONTRACT.md), and the reasons are in the
[decision log](docs/DECISIONS.md).

<details>
<summary><b>What is in this repo</b></summary>

<br>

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
| `site/` | The public landing page: static files, no build step |
| `tools/` | Local gates, setup and the combined dev runner |

</details>

## Plugins and agents

**Add a strategy.** A plugin returns intents; ezCHAIN keeps control of risk, sizing, quotes and
accounting. These commands are for ezCHAIN [running without Docker](docs/DEVELOPMENT.md): the Docker
stack does not see packages installed on your machine, and does not publish port 8000.

```bash
.venv/bin/pip install ./my-strategy
curl -X POST -H "Authorization: Bearer $EZCHAIN_API_TOKEN" \
  http://127.0.0.1:8000/api/v1/plugins/reload
```

Plugins run in a supervised worker. That is containment, not a sandbox: install only code you trust.
Start with the [strategy SDK guide](docs/STRATEGY-SDK.md).

**Connect an agent.** The MCP server is read-only by default. This also needs the API on port 8000,
so run ezCHAIN without Docker.

```bash
.venv/bin/pip install -e apps/mcp
EZCHAIN_API_URL=http://127.0.0.1:8000 .venv/bin/ezchain-mcp
```

Ready-made packs exist for [Hermes and OpenClaw](integrations/README.md). Scoped keys and paper
orders are covered in [docs/AGENT-INTEGRATION.md](docs/AGENT-INTEGRATION.md).

## Safety first

- **Live trading is off in every build.** `LIVE_EXECUTOR_SHIPPED` is `False` in
  `apps/api/src/ezchain_api/mode.py`, so a deployment configured for live refuses to
  start, and zero live caps refuse every live order.
- **No bundled strategy and no measured live edge.** Test your own ideas in paper mode first.
- **No fiat rail, lending or copy-trading funnel.** See [docs/PRODUCT.md](docs/PRODUCT.md).
- **No key custody.** Keys never appear in the web app, API responses, logs or plugins.

Live is a first-class mode, off by default, and enabled only by a signed gate record for this build.
The live executor is shipped inert in this release, so live trading is not enabled. ezCHAIN is not
financial advice, and trading digital assets can result in loss.

Read the full [DISCLAIMER.md](DISCLAIMER.md) before using ezCHAIN. It comes with no warranty, it can
have bugs, and your decisions and losses are your own. The wording awaits the maintainer's reading and
a lawyer's check before real-money mode. To report a vulnerability, follow [SECURITY.md](SECURITY.md).

## Documentation

| Start here | Build on it | Run it |
|---|---|---|
| [Product](docs/PRODUCT.md) | [Strategy SDK](docs/STRATEGY-SDK.md) | [Self-hosting](docs/SELF-HOSTING.md) |
| [Architecture](docs/ARCHITECTURE.md) | [API](docs/API.md) | [Runbook](docs/RUNBOOK.md) |
| [Chains](docs/CHAINS.md) | [Agents](docs/AGENT-INTEGRATION.md) | [Infrastructure](docs/INFRA.md) |
| [Readiness](docs/PRODUCTION-READINESS.md) | [Development](docs/DEVELOPMENT.md) | [Reason codes](docs/REASON-CODES.md) |

0.1.0 will be the first public release; it is unreleased. Follow the [changelog](CHANGELOG.md),
[release notes](docs/release-notes/) and [roadmap](ROADMAP.md). No dates are promised. No build
enables real-money trading, and none will until the [readiness gate](docs/LIVE-EXECUTION.md) passes
and the maintainer enables it.

## Contributing

**Contributors are most welcome.** The most useful help right now:

- **Strategy plugins** in your own repository, built on `packages/sdk-py`.
- **Chain and venue adapters**, one package with one contract suite.
- **Agent testing** with Hermes or OpenClaw, reported with versions.
- **Docs and reproducible bug reports.**

Start with [CONTRIBUTING.md](CONTRIBUTING.md), the [code of conduct](CODE_OF_CONDUCT.md) and the
[issue templates](.github/ISSUE_TEMPLATE/).

## License

ezCHAIN is free and open source under [AGPL-3.0-or-later](LICENSE), for personal and commercial use:
you may run, change, sell or host it under those terms. The plugin SDK is Apache-2.0, so your
strategies stay yours under any licence.

The name and logo are trademarks and do not come with the code. A distributed or hosted fork must use
its own name and logo unless it has written permission, and must keep the [NOTICE](NOTICE) file
([TRADEMARKS.md](TRADEMARKS.md)).

The only official home is `github.com/0xJ1nn/ezchain`. No other domain, download site, social account,
token or hosted service is an official ezCHAIN channel. Check a download with
[docs/RELEASES.md](docs/RELEASES.md) before running it.

How the project is funded, and what it will never charge for, is in [docs/FUNDING.md](docs/FUNDING.md).
Official donation addresses come from one file, [config/funding.json](config/funding.json); no entry is
set yet.
