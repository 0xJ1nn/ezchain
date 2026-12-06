# SPDX-License-Identifier: AGPL-3.0-or-later
"""Discovery filter presets.

Revision ID: 0033_discovery_filter_presets
Revises: 0032_risk_limit_settings
Create Date: 2026-12-06
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0033_discovery_filter_presets"
down_revision: str | None = "0032_risk_limit_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "discovery_filter_presets",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("chain", sa.String(length=40), nullable=False, server_default="all"),
        sa.Column("min_age_seconds", sa.Integer(), nullable=True),
        sa.Column("max_age_seconds", sa.Integer(), nullable=True),
        sa.Column("min_liquidity_usd", sa.Numeric(precision=38, scale=18), nullable=True),
        sa.Column("min_volume_usd", sa.Numeric(precision=38, scale=18), nullable=True),
        sa.Column("min_change_pct", sa.Numeric(precision=38, scale=18), nullable=True),
        sa.Column("max_change_pct", sa.Numeric(precision=38, scale=18), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=True),
        sa.Column("safety_status", sa.String(length=16), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("discovery_filter_presets")
