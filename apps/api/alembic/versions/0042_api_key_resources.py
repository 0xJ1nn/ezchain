# SPDX-License-Identifier: AGPL-3.0-or-later
"""Give an API key its resources, its own notional ceiling and an owner (#465).

Revision ID: 0042_api_key_resources
Revises: 0041_alert_rules

Three global scopes let any trade key act on every strategy and token. ``allowed_resources``
names what a key may act on, ``max_notional_usd`` is a ceiling the key can never exceed even
when the deployment's caps are higher, and ``owner`` names the person it acts for. Empty
resources and a NULL ceiling are unrestricted: that is exactly what a key minted before
this migration keeps, so nothing is backfilled and the change is additive.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0042_api_key_resources"
down_revision: str | None = "0041_alert_rules"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

# The model's exact money type: NUMERIC on Postgres, TEXT on SQLite.
MONEY = sa.Numeric(38, 8).with_variant(sa.Text(), "sqlite")


def _columns() -> set[str]:
    from sqlalchemy import inspect

    bind = op.get_bind()
    if "api_keys" not in inspect(bind).get_table_names():
        return set()
    return {column["name"] for column in inspect(bind).get_columns("api_keys")}


def upgrade() -> None:
    present = _columns()
    if not present:
        return
    if "allowed_resources" not in present:
        op.add_column(
            "api_keys",
            sa.Column(
                "allowed_resources",
                sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
                nullable=False,
                server_default=sa.text("'[]'"),
            ),
        )
    if "max_notional_usd" not in present:
        op.add_column("api_keys", sa.Column("max_notional_usd", MONEY, nullable=True))
    if "owner" not in present:
        op.add_column("api_keys", sa.Column("owner", sa.String(length=120), nullable=True))
        op.create_index("ix_api_keys_owner", "api_keys", ["owner"])


def downgrade() -> None:
    present = _columns()
    if "owner" in present:
        op.drop_index("ix_api_keys_owner", table_name="api_keys")
        op.drop_column("api_keys", "owner")
    if "max_notional_usd" in present:
        op.drop_column("api_keys", "max_notional_usd")
    if "allowed_resources" in present:
        op.drop_column("api_keys", "allowed_resources")
