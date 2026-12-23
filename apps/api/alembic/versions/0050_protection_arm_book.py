# SPDX-License-Identifier: AGPL-3.0-or-later
"""Give each protection exit the book it protects.

Revision ID: 0050_protection_arm_book
Revises: 0049_protection_arm_origin

An exit belongs to one account. Without the book on the row, an exit armed on a paper
position would be evaluated against the live position of the same token once live
execution is on, and would sell it. Every existing exit was armed against the paper
book, the only one that could arm, so ``paper`` is a fact about those rows and not a
guess.

One armed exit of each kind per position still holds; a position is now a token in a
book, so a paper stop no longer blocks a live one.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0050_protection_arm_book"
down_revision: str | None = "0049_protection_arm_origin"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

TABLE = "protection_arms"
COLUMN = "book"
ONE_ARMED_KIND = "uq_protection_arms_one_armed_kind"
ARMED = sa.text("status = 'armed'")


def _one_armed_kind(columns: list[str]) -> None:
    op.create_index(
        ONE_ARMED_KIND,
        TABLE,
        columns,
        unique=True,
        sqlite_where=ARMED,
        postgresql_where=ARMED,
    )


def upgrade() -> None:
    from sqlalchemy import inspect

    inspector = inspect(op.get_bind())
    if TABLE not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns(TABLE)}
    if COLUMN not in columns:
        op.add_column(
            TABLE, sa.Column(COLUMN, sa.String(8), nullable=False, server_default="paper")
        )
    indexes = {index["name"]: index["column_names"] for index in inspector.get_indexes(TABLE)}
    if COLUMN not in (indexes.get(ONE_ARMED_KIND) or []):
        if ONE_ARMED_KIND in indexes:
            op.drop_index(ONE_ARMED_KIND, table_name=TABLE)
        _one_armed_kind([COLUMN, "chain", "token_address", "kind"])


def downgrade() -> None:
    from sqlalchemy import inspect

    inspector = inspect(op.get_bind())
    if TABLE not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns(TABLE)}
    if COLUMN not in columns:
        return
    # Fails loudly when both books hold an armed exit of one kind on a token: which one to
    # drop is the owner's call.
    op.drop_index(ONE_ARMED_KIND, table_name=TABLE)
    _one_armed_kind(["chain", "token_address", "kind"])
    op.drop_column(TABLE, COLUMN)
