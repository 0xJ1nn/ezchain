# SPDX-License-Identifier: AGPL-3.0-or-later
"""Make room for a live order's id wherever one is stored.

Revision ID: 0051_live_order_id_length
Revises: 0050_protection_arm_book

A paper order's id is a 36-character UUID. A live order's id is ``order:`` and its
idempotency key, and its ledger group puts ``fill:`` in front, so neither fits. PostgreSQL
refuses the longer value: the trade would settle on the chain and the ledger would not book
it. SQLite does not enforce a declared length, so nothing changes there.

Widening keeps every stored value. On PostgreSQL it rewrites no row.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0051_live_order_id_length"
down_revision: str | None = "0050_protection_arm_book"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

COLUMNS = (
    ("ledger_entries", "group_id", False),
    ("protection_arms", "order_id", True),
    ("protection_events", "order_id", True),
    ("strategy_runs", "order_id", True),
)
OLD, NEW = 36, 200


def _resize(before: int, after: int) -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        return
    tables = set(sa.inspect(bind).get_table_names())
    for table, column, nullable in COLUMNS:
        if table in tables:
            op.alter_column(
                table,
                column,
                existing_type=sa.String(before),
                type_=sa.String(after),
                existing_nullable=nullable,
            )


def upgrade() -> None:
    _resize(OLD, NEW)


def downgrade() -> None:
    # PostgreSQL refuses this while a longer id is stored: a ledger row is never cut short.
    _resize(NEW, OLD)
