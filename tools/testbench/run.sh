#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Pick the project venv when there is one; the bench needs its pinned dependencies.
set -euo pipefail
cd "$(dirname "$0")/../.."

python=""
for candidate in \
  "${EZCHAIN_PYTHON:-}" \
  ".venv/bin/python" \
  "../../../.venv/bin/python" \
  "python3"; do
  if [ -n "$candidate" ] && command -v "$candidate" >/dev/null 2>&1; then
    python="$candidate"
    break
  fi
done
if [ -z "$python" ]; then
  echo "no Python interpreter found for the test bench" >&2
  exit 1
fi
exec "$python" -m tools.testbench "$@"
