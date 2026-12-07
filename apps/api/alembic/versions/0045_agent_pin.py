# SPDX-License-Identifier: AGPL-3.0-or-later
"""The optional agent PIN, stored only as a salted hash.

Revision ID: 0045_agent_pin
Revises: 0044_discovery_filter_presets

One additive table: one row per owner who has set a PIN. A missing row means no PIN, so
no existing behaviour changes until a person sets one. No existing row is changed.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0045_agent_pin"
down_revision: str | None = "0044_discovery_filter_presets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "agent_pins" in set(sa.inspect(bind).get_table_names()):
        return
    op.create_table(
        "agent_pins",
        sa.Column("user_id", sa.String(120), primary_key=True),
        sa.Column("pin_hash", sa.String(255), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by_kind", sa.String(16), nullable=True),
        sa.Column("updated_by_id", sa.String(120), nullable=True),
    )


def downgrade() -> None:
    bind = op.get_bind()
    if "agent_pins" in set(sa.inspect(bind).get_table_names()):
        op.drop_table("agent_pins")
