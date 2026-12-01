"""Make the defaulted approval and automation columns NOT NULL (GH-329).

Revision ID: 0032_approvals_not_null
Revises: 0031_pair_address_width

The models declare five columns non-nullable because each carries a default: the two JSON
evidence columns on ``order_approvals`` default to ``{}``, and ``order_approvals.created_at``,
``automation_settings.updated_at`` and ``automation_consents.acknowledged_at`` default to
``now``. ``0021_approvals`` created all five nullable, so autogenerate reports a pending
``modify_nullable`` change that no revision carries — visible only against a real Postgres,
because the SQLite suite never autogenerates.

The constraint is the point: an approval row with no stored intent, or a consent with no
acknowledgement time, is not a row this schema should accept. Existing rows are backfilled
with the same defaults before the constraint is set; no other column and no data value is
touched. The JSON columns get no server default on purpose, so an insert that omits
``intent`` fails instead of silently authorising an empty order.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032_approvals_not_null"
down_revision: str | None = "0031_pair_address_width"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

# table -> (column, backfill expression) for every column the models declare NOT NULL.
COLUMNS: dict[str, tuple[tuple[str, str], ...]] = {
    "order_approvals": (
        ("intent", "'{}'"),
        ("risk_decision", "'{}'"),
        ("created_at", "CURRENT_TIMESTAMP"),
    ),
    "automation_settings": (("updated_at", "CURRENT_TIMESTAMP"),),
    "automation_consents": (("acknowledged_at", "CURRENT_TIMESTAMP"),),
}


def _nullable_columns(table: str) -> set[str]:
    from sqlalchemy import inspect

    inspector = inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return set()
    return {column["name"] for column in inspector.get_columns(table) if column.get("nullable")}


def upgrade() -> None:
    for table, columns in COLUMNS.items():
        nullable = _nullable_columns(table)
        pending = [(column, default) for column, default in columns if column in nullable]
        if not pending:
            continue
        for column, default in pending:
            op.execute(sa.text(f"UPDATE {table} SET {column} = {default} WHERE {column} IS NULL"))
        with op.batch_alter_table(table) as batch:
            for column, _ in pending:
                batch.alter_column(column, nullable=False)


def downgrade() -> None:
    for table, columns in COLUMNS.items():
        nullable = _nullable_columns(table)
        pending = [column for column, _ in columns if column not in nullable]
        if not pending:
            continue
        with op.batch_alter_table(table) as batch:
            for column in pending:
                batch.alter_column(column, nullable=True)
