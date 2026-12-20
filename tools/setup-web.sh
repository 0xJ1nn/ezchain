#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Install the JavaScript workspace from the lockfile.
#
# pnpm omits devDependencies when NODE_ENV=production is inherited from the
# caller, which leaves the gate without eslint, tsc or Playwright. The
# environment is normalised here so the install does not depend on the shell
# that started it.
set -euo pipefail
cd "$(dirname "$0")/.."

unset NODE_ENV
pnpm install --frozen-lockfile

# pnpm links tsc and Playwright into the package that declares them; only eslint is hoisted.
for tool in node_modules/.bin/eslint apps/web/node_modules/.bin/tsc apps/web/node_modules/.bin/playwright; do
  [ -x "$tool" ] || { echo "web: missing $tool — rerun this script with NODE_ENV unset" >&2; exit 1; }
done
echo "web: ok — eslint, tsc and Playwright installed"
