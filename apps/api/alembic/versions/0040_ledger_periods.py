# SPDX-License-Identifier: AGPL-3.0-or-later
"""Lock an accounting period and keep its seal (GH-155).

Revision ID: 0040_ledger_periods
Revises: 0039_onchain_quarantine

A locked period records the entry count and chained head of every ledger row in a date
range. Re-verifying the period re-derives the same digest, and a journal leg dated inside
a locked range is refused. The row is the operator's close record, not a balance.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0040_ledger_periods"
down_revision: str | None = "0039_onchain_quarantine"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    from sqlalchemy import inspect

    if "ledger_periods" in inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        "ledger_periods",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("book", sa.String(8), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("entry_count", sa.Integer(), nullable=False),
        sa.Column("seal_head", sa.String(64), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("locked_by_kind", sa.String(16), nullable=False),
        sa.Column("locked_by_id", sa.String(120), nullable=False),
        sa.UniqueConstraint("book", "starts_at", "ends_at", name="uq_ledger_period_range"),
    )
    op.create_index("ix_ledger_periods_book", "ledger_periods", ["book"])
    op.create_index("ix_ledger_periods_starts_at", "ledger_periods", ["starts_at"])
    op.create_index("ix_ledger_periods_ends_at", "ledger_periods", ["ends_at"])


def downgrade() -> None:
    op.drop_table("ledger_periods")
