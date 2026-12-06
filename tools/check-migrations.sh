#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Fresh-DB migration gate. Requires a disposable Postgres database URL whose name
# clearly marks it as a test database. Never point this at production.
set -euo pipefail
cd "$(dirname "$0")/.."

url="${EZCHAIN_TEST_DATABASE_URL:-}"
if [ -z "$url" ]; then
  echo "migrations: skipped (set EZCHAIN_TEST_DATABASE_URL to a disposable database)" >&2
  exit 0
fi
case "$url" in
  *test*|*scratch*|*_ci*) ;;
  *)
    echo "migrations: refusing $url (database name must contain test, scratch or _ci)" >&2
    exit 2
    ;;
esac
if [ ! -x .venv/bin/alembic ]; then
  echo "migrations: missing .venv/bin/alembic; run tools/setup-python.sh" >&2
  exit 1
fi

EZCHAIN_DATABASE_URL="$url" .venv/bin/alembic -c apps/api/alembic.ini upgrade head
EZCHAIN_DATABASE_URL="$url" .venv/bin/alembic -c apps/api/alembic.ini check
# ``alembic check`` proves the model and the revision chain agree; this also proves the
# constraint actually exists after the upgrade, so a future revision that re-nullables a
# defaulted column cannot pass because autogenerate was quiet (#329).
EZCHAIN_DATABASE_URL="$url" .venv/bin/python - "$url" <<'PY'
import sys

from sqlalchemy import create_engine, inspect

# Columns the models declare NOT NULL because each carries a default.
required = {
    "order_approvals": ("intent", "risk_decision", "created_at"),
    "automation_settings": ("updated_at",),
    "automation_consents": ("acknowledged_at",),
}
engine = create_engine(sys.argv[1])
try:
    inspector = inspect(engine)
    for table, columns in required.items():
        actual = {column["name"]: column["nullable"] for column in inspector.get_columns(table)}
        for column in columns:
            if actual.get(column) is not False:
                raise SystemExit(f"migrations: {table}.{column} is nullable after upgrade")
finally:
    engine.dispose()
print("migrations: defaulted columns are NOT NULL")
PY
echo "migrations: ok (head + no pending autogenerate diff)"
