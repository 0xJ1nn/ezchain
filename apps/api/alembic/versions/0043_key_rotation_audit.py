# SPDX-License-Identifier: AGPL-3.0-or-later
"""A durable, append-only audit line for each signing-key rotation or revocation.

Revision ID: 0043_key_rotation_audit
Revises: 0042_api_key_resources
Create Date: 2026-12-07

The executor's rotation registry keeps the state machine in memory. A Red action that
moves a signing key needs a record that survives the process, so this table stores one
public line per change: owner, actor, reason, and the two handle ids with their SHA-256
fingerprints. There is no column for a key, seed or passphrase.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0043_key_rotation_audit"
down_revision: str | None = "0042_api_key_resources"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "key_rotation_audit",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("owner", sa.String(length=120), nullable=False),
        sa.Column("actor", sa.String(length=120), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("old_handle_id", sa.String(length=80), nullable=True),
        sa.Column("old_fingerprint", sa.String(length=64), nullable=True),
        sa.Column("new_handle_id", sa.String(length=80), nullable=True),
        sa.Column("new_fingerprint", sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_key_rotation_audit_action", "key_rotation_audit", ["action"], unique=False)
    op.create_index("ix_key_rotation_audit_owner", "key_rotation_audit", ["owner"], unique=False)
    op.create_index(
        "ix_key_rotation_audit_recorded_at",
        "key_rotation_audit",
        ["recorded_at"],
        unique=False,
    )
    op.create_index(
        "ix_key_rotation_audit_old_handle_id",
        "key_rotation_audit",
        ["old_handle_id"],
        unique=False,
    )
    op.create_index(
        "ix_key_rotation_audit_owner_recorded",
        "key_rotation_audit",
        ["owner", "recorded_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_key_rotation_audit_owner_recorded", table_name="key_rotation_audit")
    op.drop_index("ix_key_rotation_audit_old_handle_id", table_name="key_rotation_audit")
    op.drop_index("ix_key_rotation_audit_recorded_at", table_name="key_rotation_audit")
    op.drop_index("ix_key_rotation_audit_owner", table_name="key_rotation_audit")
    op.drop_index("ix_key_rotation_audit_action", table_name="key_rotation_audit")
    op.drop_table("key_rotation_audit")
