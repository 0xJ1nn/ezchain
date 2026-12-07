#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# One rehearsal command: boot local chains, run the suites, leave no process behind.
# It never starts live execution. The API stays in paper mode; live surfaces are tested
# only where a refused gate can be observed with test vectors.
set -euo pipefail
cd "$(dirname "$0")/../.."

VENV=""
for candidate in .venv ../../../.venv; do
  if [ -x "$candidate/bin/pytest" ]; then VENV="$candidate"; break; fi
done
if [ -z "$VENV" ]; then
  echo "e2e-live: no project venv found; run bash tools/setup-python.sh" >&2
  exit 1
fi

cleanup() {
  if [ -n "${API_PID:-}" ]; then kill "$API_PID" 2>/dev/null || true; fi
  bash tools/testbench/run.sh down >/dev/null 2>&1 || true
}
trap cleanup EXIT

bash tools/testbench/run.sh down >/dev/null 2>&1 || true
bash tools/testbench/run.sh up
eval "$(bash tools/testbench/run.sh env)"

P="$(pwd):$(pwd)/packages/adapters/src:$(pwd)/packages/core-py/src:$(pwd)/packages/sdk-py/src:$(pwd)/apps/api/src:$(pwd)/apps/mcp/src:$(pwd)/services/engine/src:$(pwd)/services/executor/src:$(pwd)/services/ingest/src:$(pwd)/services/agent-runtime/src:$(pwd)/services/harness/src"

if command -v pg_isready >/dev/null 2>&1 && pg_isready >/dev/null 2>&1 && [ -x "$VENV/bin/uvicorn" ]; then
  EZCHAIN_EXECUTION_MODE=paper "$VENV/bin/uvicorn" \
    ezchain_api.main:app --host 127.0.0.1 --port 8000 >/dev/null 2>&1 &
  API_PID=$!
  export EZCHAIN_TESTBENCH_API_URL=http://127.0.0.1:8000
  for _ in $(seq 1 60); do
    if curl -fsS "$EZCHAIN_TESTBENCH_API_URL/healthz" >/dev/null 2>&1; then break; fi
    sleep 0.5
  done
else
  echo "e2e-live: API skipped (Postgres or the project venv is absent)" >&2
fi

echo "e2e-live: Python suites"
env -u PYTHONPATH PYTHONPATH="$P" "$VENV/bin/pytest" tests/e2e_live -q

if [ -x apps/web/node_modules/.bin/playwright ]; then
  echo "e2e-live: browser wallet suite"
  pnpm --filter @ezchain/web exec playwright test --config e2e/live/playwright.config.ts
else
  echo "e2e-live: browser suite skipped (node_modules missing — run bash tools/setup-web.sh)" >&2
fi
