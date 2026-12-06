# SPDX-License-Identifier: AGPL-3.0-or-later
"""Make the defaulted approval and automation columns NOT NULL (GH-329).

Revision ID: 0035_approvals_not_null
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

revision: str = "0035_approvals_not_null"
down_revision: str | None = "0034_metadata_alerts"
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


def _nullability(table: str) -> dict[str, bool]:
    """Each existing column's nullable flag; an absent table is an empty map.

    A database stamped past the revision that creates the table has no such columns at
    all. Treating "absent" as "nullable" made the downgrade try to alter a table that does
    not exist; this map keeps absent and nullable distinct.
    """
    from sqlalchemy import inspect

    inspector = inspect(op.get_bind())
    if table not in inspector.get_table_names():
        return {}
    return {column["name"]: bool(column.get("nullable")) for column in inspector.get_columns(table)}


def _batchable(inspector: object, table: str) -> bool:
    """A SQLite table can be rebuilt only when its foreign-key targets exist.

    A partial test schema can hold ``order_approvals`` without ``paper_orders``; batch
    mode would reflect the missing parent and raise ``NoSuchTableError``. Skipping is
    correct there: there is no parent table whose constraint this revision would change.
    """
    tables = set(inspector.get_table_names())  # type: ignore[attr-defined]
    refs = {fk["referred_table"] for fk in inspector.get_foreign_keys(table)}  # type: ignore[attr-defined]
    return refs <= tables


def _apply(table: str, pending: list[str], *, nullable: bool) -> None:
    if not pending:
        return
    from sqlalchemy import inspect

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        for column in pending:
            op.alter_column(table, column, nullable=nullable)
        return
    inspector = inspect(bind)
    if not _batchable(inspector, table):
        return
    with op.batch_alter_table(table) as batch:
        for column in pending:
            batch.alter_column(column, nullable=nullable)


def upgrade() -> None:
    for table, columns in COLUMNS.items():
        nullable = _nullability(table)
        pending = [(column, default) for column, default in columns if nullable.get(column) is True]
        if not pending:
            continue
        for column, default in pending:
            op.execute(sa.text(f"UPDATE {table} SET {column} = {default} WHERE {column} IS NULL"))
        _apply(table, [column for column, _ in pending], nullable=False)


def downgrade() -> None:
    for table, columns in COLUMNS.items():
        nullable = _nullability(table)
        pending = [column for column, _ in columns if nullable.get(column) is False]
        _apply(table, pending, nullable=True)
