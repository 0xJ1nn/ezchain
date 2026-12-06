# SPDX-License-Identifier: AGPL-3.0-or-later
"""Give every ledger entry a book so paper and live never share a number (GH-461).

Revision ID: 0038_ledger_book
Revises: 0037_ledger_seal

There is one accountant and one projection, partitioned by ``book``. The column is NOT
NULL with a ``paper`` server default, so every existing row stays in the paper book and
no read has to treat a null as paper or as live. The genesis single-writer index gains the
book as its first key: the live book will have its own genesis journal on the same account
names, and the index must stop one book's second genesis without blocking the other's
first.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0038_ledger_book"
down_revision: str | None = "0037_ledger_seal"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

TABLE = "ledger_entries"
COLUMN = "book"
INDEX = "ix_ledger_entries_book"
GENESIS_INDEX = "uq_ledger_genesis_account"


def upgrade() -> None:
    from sqlalchemy import inspect

    bind = op.get_bind()
    inspector = inspect(bind)
    if TABLE not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns(TABLE)}
    if COLUMN not in columns:
        op.add_column(
            TABLE,
            sa.Column(COLUMN, sa.String(8), nullable=False, server_default="paper"),
        )
    indexes = {index["name"] for index in inspector.get_indexes(TABLE)}
    if INDEX not in indexes:
        op.create_index(INDEX, TABLE, [COLUMN])
    if GENESIS_INDEX in indexes:
        op.drop_index(GENESIS_INDEX, table_name=TABLE)
    op.execute(
        f"CREATE UNIQUE INDEX IF NOT EXISTS {GENESIS_INDEX} "
        f"ON {TABLE} ({COLUMN}, group_id, account) WHERE group_id = 'genesis'"
    )


def downgrade() -> None:
    from sqlalchemy import inspect

    bind = op.get_bind()
    inspector = inspect(bind)
    if TABLE not in inspector.get_table_names():
        return
    indexes = {index["name"] for index in inspector.get_indexes(TABLE)}
    if GENESIS_INDEX in indexes:
        op.drop_index(GENESIS_INDEX, table_name=TABLE)
    op.execute(
        f"CREATE UNIQUE INDEX IF NOT EXISTS {GENESIS_INDEX} "
        f"ON {TABLE} (group_id, account) WHERE group_id = 'genesis'"
    )
    if INDEX in indexes:
        op.drop_index(INDEX, table_name=TABLE)
    columns = {column["name"] for column in inspector.get_columns(TABLE)}
    if COLUMN in columns:
        with op.batch_alter_table(TABLE) as batch:
            batch.drop_column(COLUMN)
