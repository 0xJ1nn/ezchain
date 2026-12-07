# SPDX-License-Identifier: AGPL-3.0-or-later
"""One-time pairing codes and revocable per-device credentials.

Revision ID: 0045_device_pairing
Revises: 0041_alert_rules

A device is not an account and not a deployment token: it receives one narrow scope and
optional resource bindings from the code the owner minted, and it can be revoked alone.
Only hashes are stored for both the code and the credential, so a database read yields no
usable secret. Nothing is backfilled and no existing row is rewritten.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0045_device_pairing"
down_revision: str | None = "0044_discovery_filter_presets"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

CODES = "device_pairing_codes"
DEVICES = "paired_devices"

JSON_TYPE = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")


def upgrade() -> None:
    from sqlalchemy import inspect

    tables = set(inspect(op.get_bind()).get_table_names())
    if CODES not in tables:
        op.create_table(
            CODES,
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("code_hash", sa.String(64), nullable=False),
            sa.Column("owner", sa.String(120), nullable=False),
            sa.Column("gateway_origin", sa.String(240), nullable=False),
            sa.Column("scope", sa.String(20), nullable=False),
            sa.Column("label", sa.String(120), nullable=True),
            sa.Column("allowed_strategy_ids", JSON_TYPE, nullable=False),
            sa.Column("allowed_order_ids", JSON_TYPE, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("redeemed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("device_id", sa.String(36), nullable=True),
            sa.CheckConstraint(
                "scope IN ('read', 'trade-paper', 'approve')", name="device_pairing_scope"
            ),
        )
        op.create_index("ix_device_pairing_codes_code_hash", CODES, ["code_hash"], unique=True)
        op.create_index("ix_device_pairing_codes_owner", CODES, ["owner"])
    if DEVICES not in tables:
        op.create_table(
            DEVICES,
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("owner", sa.String(120), nullable=False),
            sa.Column("label", sa.String(120), nullable=True),
            sa.Column("token_hash", sa.String(64), nullable=False),
            sa.Column("scope", sa.String(20), nullable=False),
            sa.Column("allowed_strategy_ids", JSON_TYPE, nullable=False),
            sa.Column("allowed_order_ids", JSON_TYPE, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
            sa.CheckConstraint(
                "scope IN ('read', 'trade-paper', 'approve')", name="paired_device_scope"
            ),
        )
        op.create_index("ix_paired_devices_token_hash", DEVICES, ["token_hash"], unique=True)
        op.create_index("ix_paired_devices_owner", DEVICES, ["owner"])


def downgrade() -> None:
    from sqlalchemy import inspect

    tables = set(inspect(op.get_bind()).get_table_names())
    if DEVICES in tables:
        op.drop_table(DEVICES)
    if CODES in tables:
        op.drop_table(CODES)
