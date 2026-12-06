# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persist each person's warn | stop choice for a risk limit.

Revision ID: 0032_risk_limit_settings
Revises: 0031_pair_address_width

Decision 3 makes choice limits the user's own, so the settings page needs a durable write.
One row per (user, reason code) holds that person's mode; no row means ``warn``, and an
agent, strategy or plugin is never read from this table because every choice finding
refuses automation. The operator is recorded on the row so a change that governs money is
attributable. Nothing is backfilled and no existing row is rewritten.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0032_risk_limit_settings"
down_revision: str | None = "0031_pair_address_width"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

TABLE = "risk_limit_settings"


def upgrade() -> None:
    from sqlalchemy import inspect

    if TABLE in inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        TABLE,
        sa.Column("user_id", sa.String(120), primary_key=True),
        sa.Column("code", sa.String(64), primary_key=True),
        sa.Column("mode", sa.String(4), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by_kind", sa.String(16), nullable=True),
        sa.Column("updated_by_id", sa.String(120), nullable=True),
        sa.CheckConstraint("mode IN ('warn', 'stop')", name="risk_limit_mode"),
    )


def downgrade() -> None:
    from sqlalchemy import inspect

    if TABLE not in inspect(op.get_bind()).get_table_names():
        return
    op.drop_table(TABLE)
