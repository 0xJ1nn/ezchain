# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record which screen armed each protection exit.

Revision ID: 0049_protection_arm_origin
Revises: 0048_exit_profile_drafts

The Trade exits save replaces the sets that screen armed before, in one
transaction (issue #870). Provenance is the proof of ownership: an exit armed
by an agent, a strategy or another screen must never be cancelled by that
save. Existing rows keep a null origin, which reads as "not this screen".
Nothing is backfilled and no existing row is rewritten.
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


def upgrade() -> None:
    from sqlalchemy import inspect

    bind = op.get_bind()
    inspector = inspect(bind)
    if TABLE not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns(TABLE)}
    if COLUMN not in columns:
        op.add_column(TABLE, sa.Column(COLUMN, sa.String(40), nullable=True))
    indexes = {index["name"] for index in inspector.get_indexes(TABLE)}
    if INDEX not in indexes:
        op.create_index(INDEX, TABLE, [COLUMN], unique=False)


def downgrade() -> None:
    from sqlalchemy import inspect

    bind = op.get_bind()
    inspector = inspect(bind)
    if TABLE not in inspector.get_table_names():
        return
    indexes = {index["name"] for index in inspector.get_indexes(TABLE)}
    if INDEX in indexes:
        op.drop_index(INDEX, table_name=TABLE)
    columns = {column["name"] for column in inspector.get_columns(TABLE)}
    if COLUMN in columns:
        op.drop_column(TABLE, COLUMN)
