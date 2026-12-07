# SPDX-License-Identifier: AGPL-3.0-or-later
"""Persist a person's arming decision for a strategy.

Revision ID: 0045_strategy_arming
Revises: 0044_discovery_filter_presets

A strategy created through the agent surface used to be active as soon as it was saved.
One row per strategy now records the exact strategy a person approved (parameter hash and
template version), the backtest and completed paper-forward window behind the decision,
and the limits the scheduler enforces before an order. No existing strategy is backfilled:
a row written before this table has no arming and its orders are refused, never guessed.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0045_strategy_arming"
down_revision: str | None = "0044_discovery_filter_presets"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

TABLE = "strategy_armings"
# The same exact-money type ``ezchain_api.models.MONEY`` declares. SQLite keeps the decimal
# as text so a limit round-trips every digit; Postgres keeps its native numeric.
EXACT_MONEY = sa.Numeric(precision=38, scale=8).with_variant(sa.Text(), "sqlite")


def upgrade() -> None:
    from sqlalchemy import inspect

    if TABLE in inspect(op.get_bind()).get_table_names():
        return
    op.create_table(
        TABLE,
        sa.Column("strategy_id", sa.String(36), sa.ForeignKey("strategies.id"), primary_key=True),
        sa.Column("notional_cap_usd", EXACT_MONEY, nullable=False),
        sa.Column("max_positions", sa.Integer(), nullable=False),
        sa.Column("daily_loss_limit_usd", EXACT_MONEY, nullable=False),
        sa.Column("approval_mode", sa.String(16), nullable=False),
        sa.Column("backtest_id", sa.String(36), nullable=False),
        sa.Column("paper_forward_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paper_forward_ended_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("graph_hash", sa.String(64), nullable=False),
        sa.Column("template_version", sa.String(64), nullable=False),
        sa.Column("approved_by_kind", sa.String(16), nullable=False),
        sa.Column("approved_by_id", sa.String(120), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("approval_mode IN ('auto', 'confirm')", name="strategy_arming_mode"),
        sa.CheckConstraint("max_positions >= 0", name="strategy_arming_positions"),
    )


def downgrade() -> None:
    from sqlalchemy import inspect

    if TABLE not in inspect(op.get_bind()).get_table_names():
        return
    op.drop_table(TABLE)
