#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Run the real paper-trade browser flow against a disposable PAPER stack.
#
#   bash tools/paper-trade-check.sh
#
# The stack is an embedded SQLite database in a temp directory, the API, and the web
# app in live mode started by playwright.live.config.ts. The paper order path is the
# real one (quote, risk, fill, ledger, positions, reconciliation); market reads use the
# API's fixture source so the check is deterministic and needs no network or hosted
# automation. The script tears the stack down whatever the spec's exit status and
# never prints the deployment token.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -x .venv/bin/uvicorn ]; then
  echo "paper-trade-check: missing .venv/bin/uvicorn; run tools/setup-python.sh" >&2
  exit 2
fi
if [ ! -d apps/web/node_modules ]; then
  echo "paper-trade-check: missing apps/web/node_modules; run pnpm install" >&2
  exit 2
fi

work="$(mktemp -d "${TMPDIR:-/tmp}/ezchain-paper-trade.XXXXXX")"
api_pid=""
cleanup() {
  if [ -n "$api_pid" ] && kill -0 "$api_pid" 2>/dev/null; then
    kill "$api_pid" 2>/dev/null || true
    wait "$api_pid" 2>/dev/null || true
  fi
  rm -rf "$work"
}
trap cleanup EXIT

free_port() {
  python3 - <<'PY'
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])
s.close()
PY
}

api_port="$(free_port)"
web_port="$(free_port)"
token="$(openssl rand -hex 32)" # generated here, never printed

# The worktree's own sources come first: the shared .venv is editable against the
# main checkout and would otherwise test code this branch does not contain.
P="$(pwd):$(pwd)/packages/adapters/src:$(pwd)/packages/core-py/src:$(pwd)/packages/sdk-py/src:$(pwd)/apps/api/src:$(pwd)/apps/mcp/src:$(pwd)/services/engine/src:$(pwd)/services/executor/src:$(pwd)/services/ingest/src:$(pwd)/services/agent-runtime/src:$(pwd)/services/harness/src"

echo "paper-trade-check: starting a disposable PAPER API on 127.0.0.1:$api_port (SQLite in $work)"
env -u PYTHONPATH PYTHONPATH="$P" \
  EZCHAIN_ENVIRONMENT=desktop \
  EZCHAIN_DATABASE_URL="sqlite:///$work/paper.db" \
  EZCHAIN_AUTO_CREATE_SCHEMA=true \
  EZCHAIN_AUTH_ENABLED=true \
  EZCHAIN_API_TOKEN="$token" \
  EZCHAIN_EXECUTION_MODE=paper \
  EZCHAIN_DATA_MODE=fixture \
  EZCHAIN_ENGINE_INLINE=false \
  EZCHAIN_MARKET_SCAN_INLINE=false \
  EZCHAIN_READ_RATE_LIMIT_PER_MINUTE=0 \
  EZCHAIN_WRITE_RATE_LIMIT_PER_MINUTE=0 \
  EZCHAIN_LOG_LEVEL=WARNING \
  .venv/bin/uvicorn ezchain_api.main:app --host 127.0.0.1 --port "$api_port" \
  >"$work/api.log" 2>&1 &
api_pid=$!

for _ in $(seq 1 120); do
  if curl -sf "http://127.0.0.1:$api_port/readyz" >/dev/null 2>&1; then
    break
  fi
  if ! kill -0 "$api_pid" 2>/dev/null; then
    echo "paper-trade-check: the API exited during startup:" >&2
    tail -20 "$work/api.log" >&2
    exit 2
  fi
  sleep 1
done
if ! curl -sf "http://127.0.0.1:$api_port/readyz" >/dev/null 2>&1; then
  echo "paper-trade-check: the API did not answer /readyz in 120 s" >&2
  tail -20 "$work/api.log" >&2
  exit 2
fi

# The browser check serves the production build (playwright.live.config.ts), so
# build it here from a clean .next. This script already holds the heavy queue slot.
rm -rf apps/web/.next
echo "paper-trade-check: building the web app"
pnpm --filter @ezchain/web build

echo "paper-trade-check: running the live-paper spec (web on 127.0.0.1:$web_port)"
# `|| status=$?` keeps a failing spec from exiting under `set -e` before the
# PASS/FAIL line below can report its exit code.
status=0
EZCHAIN_API_URL="http://127.0.0.1:$api_port" \
EZCHAIN_API_TOKEN="$token" \
EZCHAIN_PW_LIVE_PORT="$web_port" \
  pnpm --filter @ezchain/web test:live || status=$?
if [ "$status" -eq 0 ]; then
  echo "paper-trade-check: PASS"
else
  echo "paper-trade-check: FAIL (exit $status)" >&2
fi
exit "$status"
