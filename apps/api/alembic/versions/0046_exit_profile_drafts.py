# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exit profile drafts: an agent's proposal and the person's decision.

Revision ID: 0046_exit_profile_drafts
Revises: 0045_device_pairing

A draft is not a profile: it stores the validated request and one decision, and the
profile row is created only by the approve path or an allowed auto save. No existing row
is touched and nothing is backfilled.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0046_exit_profile_drafts"
down_revision: str | None = "0045_device_pairing"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

DRAFTS = "exit_profile_drafts"

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    from sqlalchemy import inspect

    if DRAFTS in set(inspect(op.get_bind()).get_table_names()):
        return
    op.create_table(
        DRAFTS,
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("request", sa.String(500), nullable=False),
        sa.Column("payload", JSON_TYPE, nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("profile_id", sa.String(36), nullable=True),
        sa.Column("decided_by_kind", sa.String(16), nullable=True),
        sa.Column("decided_by_id", sa.String(120), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reason", sa.String(200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'saved', 'approved', 'rejected')",
            name="exit_profile_draft_status",
        ),
    )
    op.create_index("ix_exit_profile_drafts_status", DRAFTS, ["status"])


def downgrade() -> None:
    from sqlalchemy import inspect

    if DRAFTS in set(inspect(op.get_bind()).get_table_names()):
        op.drop_table(DRAFTS)
