# Development and local setup details

The short version is in the [README](../README.md#quick-start). This page holds the detail:
ports, tokens, fixtures, the Docker stack, agent keys and the desktop build. For contribution
rules, read [CONTRIBUTING.md](../CONTRIBUTING.md).

## Native stack

Want bare `http://localhost` (port 80)? Start the dev server as the README shows,
then in a second terminal:

```bash
sudo node tools/serve-80.mjs      # http://localhost → 127.0.0.1:3000
```

It is a raw TCP forwarder with no dependencies, so it also carries the HMR WebSocket. The
port below 1024 needs root; the app itself keeps running unprivileged. `--listen`/`--target`
change the ports.

Both setup scripts install from the committed locks, not from the ranges: Python via
`requirements.lock` with `--require-hashes`, Node via `pnpm-lock.yaml --frozen-lockfile`.
`python3 tools/check_pins.py --fast` verifies the pins without a network; the pin, audit
and update ritual is [docs/DEPENDENCIES.md](DEPENDENCIES.md).

The API and executor call a compiled PyO3 bridge for money conversion and scope
normalisation (ADR-0052). There is **no Python fallback**: without the extension every
wrapper raises `NativeBridgeUnavailable`, so the app and the gate fail closed. Build it
once per venv with `bash tools/build-native.sh` — idempotent, host-native on macOS and
Linux, using the committed Cargo lock and the linker flags in `rust/.cargo/config.toml`.
Windows is not supported or verified. The gate (`bash tools/ci.sh`) has the same
prerequisite; see [docs/SELF-HOSTING.md](SELF-HOSTING.md#3-server-sizing-and-prerequisites)
and [rust/ezchain-bridge/README.md](../rust/ezchain-bridge/README.md).

- API docs: <http://127.0.0.1:8000/docs> · contract: [docs/API.md](API.md)
- Reason codes (every refusal and its meaning): [docs/REASON-CODES.md](REASON-CODES.md)
- Plugin catalogue: <http://127.0.0.1:8000/api/v1/plugins>
- Agent state: <http://127.0.0.1:8000/api/v1/agent/state> (needs a `read` principal)
- Agent keys: `/api/v1/agent/keys` (admin only; tokens shown once)
- Liveness/readiness: `/healthz` and `/readyz` (the latter includes the migration head)
- Live markets: `/markets` · token/ticket: `/tokens/{chain}/{address}`
- Portfolio: `/portfolio` · strategies: `/automate` (the old `/positions` and
  `/strategies` addresses redirect)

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
`alembic -c apps/api/alembic.ini upgrade head` to apply every forward-only migration after
it. Never stamp a production database.

For deterministic UI work and Playwright, set `EZCHAIN_WEB_MODE=fixture` and build with
`EZCHAIN_WEB_FIXTURES=1`: fixture mode is compiled in at build time, so a live build has no
runtime switch that can select it. Every fixture is labelled `FIXTURE` and never presented
as live.

## Docker stack

The first `up` builds `ezchain/api:local` and `ezchain/web:local`, waits for Postgres,
runs `alembic upgrade head`, then starts the API, web and Caddy. The API does **not**
create tables itself (`EZCHAIN_AUTO_CREATE_SCHEMA=false`); a failed migration stops the
rollout before the API starts.

**Verification status (2026-10-22):** the Dockerfiles, Compose file, Caddyfile and YAML were
built and run on Docker 29.9.2 / Compose v5.6.1. `docker compose -p ezchain-verify -f infra/compose.yaml up --build -d`
succeeded; all five services healthy; migration exited 0 at head `0003_paper_fill_order`;
`/healthz` and `/readyz` 200; paper BUY filled through the edge; restart and backup drills passed.
See [docs/evidence/p0-production/docker-up.md](evidence/p0-production/docker-up.md).
The migration head has moved since that record, so a fresh drill at the current head is
still open ([docs/PRODUCTION-READINESS.md](PRODUCTION-READINESS.md)).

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
[docs/INFRA.md](INFRA.md) and [docs/RUNBOOK.md](RUNBOOK.md). To run it on a
server you own, use the one-command installer described in
[docs/SELF-HOSTING.md](SELF-HOSTING.md). Services that do not exist yet (Redis, NATS,
executor, ingest, a standalone engine) are recorded in `infra/compose.blueprint.yaml` and
are not part of this stack.

## Strategy plugins and agents

A plugin returns intents; the host owns risk, sizing, quotes, execution and the ledger.
It runs in a supervised worker with a timeout, memory cap, scrubbed environment and crash
quarantine. This is containment, not a sandbox: install only code you trust.

Agents connect through MCP:

```bash
.venv/bin/pip install -e apps/mcp
EZCHAIN_API_URL=http://127.0.0.1:8000 .venv/bin/ezchain-mcp              # read-only
EZCHAIN_MCP_ALLOW_WRITES=1 EZCHAIN_API_TOKEN=ezk_… .venv/bin/ezchain-mcp # scoped key, paper mutations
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

Read [docs/STRATEGY-SDK.md](STRATEGY-SDK.md),
[docs/AGENT-INTEGRATION.md](AGENT-INTEGRATION.md) and
[integrations/README.md](../integrations/README.md). There is no live order tool.

### Agent session traces

- **The agent runtime's session trace is tamper-evident only when it is keyed.** Each
  session writes an append-only, hash-chained trace
  ([services/agent-runtime/README.md](../services/agent-runtime/README.md), ADR-0042). With
  `EZCHAIN_TRACE_KEY` set outside the trace directory, every event's digest is an HMAC, so a
  forged tail or a rewritten chain is refused; with no key, which is the default, the digest
  is a bare checksum that detects corruption and proves nothing about who wrote the file —
  anyone who can write it can recompute the chain. In either mode a truncation is caught only
  by an anchor persisted elsewhere, and neither mode notarises time. The docs state this
  exactly and nowhere claim more.

## Desktop app

ezCHAIN also ships as a native Linux desktop app: a real window with a bundled Next
server and a frozen FastAPI sidecar on an embedded SQLite database. It needs no Docker,
Postgres or separately started API, never exposes a public listener, and stays alive in
the tray with sidecar supervision.

```bash
pnpm install --frozen-lockfile
EZCHAIN_PYINSTALLER=.venv/bin/pyinstaller bash tools/package-desktop.sh --target linux   # AppImage and .deb in apps/desktop/dist/
```

See [docs/DESKTOP.md](DESKTOP.md) for install, data/log paths, recovery and
cross-platform status. The Linux AppImage and `.deb` build on Linux, and the app
launches there; the `.deb` install flow is only read with `bsdtar` on a host without
`dpkg`; Unsigned macOS
arm64 packages were built on 2026-12-07, but macOS blocks them until they are signed and their
connection screen was never reached. macOS x64 and Windows are not built.

## Wireframe

```bash
npx serve design/wireframe      # or any static file server
```
