# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record which screen armed each protection exit, and keep one stop per position.

Revision ID: 0049_protection_arm_origin
Revises: 0048_exit_profile_drafts

The Trade exits save replaces the sets that screen armed before, in one
transaction (issue #870). Provenance is the proof of ownership: an exit armed
by an agent, a strategy or another screen must never be cancelled by that
save. Pre-``0049`` rows have no origin, so they are backfilled to ``legacy``
and no legacy arm is invisible to a save's before/after read.

A partial unique index then makes a second armed exit of one kind on the same
position impossible (#877 review): one stop, one target ladder and one
trailing stop per position, whoever wrote them. A database that already holds
such a pair fails this upgrade loudly rather than silently cancelling one;
which stop to drop is the owner's call, not a migration's.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0049_protection_arm_origin"
down_revision: str | None = "0048_exit_profile_drafts"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

TABLE = "protection_arms"
COLUMN = "origin"
INDEX = "ix_protection_arms_origin"
ONE_ARMED_KIND = "uq_protection_arms_one_armed_kind"
ARMED = sa.text("status = 'armed'")


def upgrade() -> None:
    from sqlalchemy import inspect

    bind = op.get_bind()
    inspector = inspect(bind)
    if TABLE not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns(TABLE)}
    if COLUMN not in columns:
        op.add_column(TABLE, sa.Column(COLUMN, sa.String(40), nullable=True))
    # Every arm that predates provenance belongs to a known writer, not to an
    # invisible null: a save must be able to prove it is not touching it.
    op.execute(sa.text(f"UPDATE {TABLE} SET {COLUMN} = 'legacy' WHERE {COLUMN} IS NULL"))
    indexes = {index["name"] for index in inspector.get_indexes(TABLE)}
    if INDEX not in indexes:
        op.create_index(INDEX, TABLE, [COLUMN], unique=False)
    if ONE_ARMED_KIND not in indexes:
        op.create_index(
            ONE_ARMED_KIND,
            TABLE,
            ["chain", "token_address", "kind"],
            unique=True,
            sqlite_where=ARMED,
            postgresql_where=ARMED,
        )


def downgrade() -> None:
    from sqlalchemy import inspect

    bind = op.get_bind()
    inspector = inspect(bind)
    if TABLE not in inspector.get_table_names():
        return
    indexes = {index["name"] for index in inspector.get_indexes(TABLE)}
    if ONE_ARMED_KIND in indexes:
        op.drop_index(ONE_ARMED_KIND, table_name=TABLE)
    if INDEX in indexes:
        op.drop_index(INDEX, table_name=TABLE)
    columns = {column["name"] for column in inspector.get_columns(TABLE)}
    if COLUMN in columns:
        op.drop_column(TABLE, COLUMN)
