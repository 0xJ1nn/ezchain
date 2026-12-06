# SPDX-License-Identifier: AGPL-3.0-or-later
"""Give an API key its own state-changing request budget (#466).

Revision ID: 0036_api_key_write_limit
Revises: 0035_approvals_not_null

The write limiter was keyed by principal but every key shared the deployment's one
threshold. ``write_rate_limit_per_minute`` lets one key carry a tighter (or wider) budget.
NULL means "follow the deployment setting", which is exactly what a key minted before this
column keeps, so the migration is additive and nothing is backfilled.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0036_api_key_write_limit"
down_revision: str | None = "0035_approvals_not_null"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    from sqlalchemy import inspect

    bind = op.get_bind()
    if "api_keys" not in inspect(bind).get_table_names():
        return
    columns = {column["name"] for column in inspect(bind).get_columns("api_keys")}
    if "write_rate_limit_per_minute" in columns:
        return
    op.add_column(
        "api_keys",
        sa.Column("write_rate_limit_per_minute", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    from sqlalchemy import inspect

    bind = op.get_bind()
    if "api_keys" not in inspect(bind).get_table_names():
        return
    columns = {column["name"] for column in inspect(bind).get_columns("api_keys")}
    if "write_rate_limit_per_minute" not in columns:
        return
    op.drop_column("api_keys", "write_rate_limit_per_minute")
