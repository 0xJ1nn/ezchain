# SPDX-License-Identifier: AGPL-3.0-or-later
"""Track on-chain accounts and quarantine a drifted book (GH-460).

Revision ID: 0039_onchain_quarantine
Revises: 0038_ledger_book

Reconciliation now has somewhere to record what it verified and what it refused:
``tracked_accounts`` names the chain-side account for a book, and ``ledger_quarantine``
holds an unresolved drift until an operator clears it. Neither table is an accountant; the
ledger still derives every balance, and quarantine never rewrites a row.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0039_onchain_quarantine"
down_revision: str | None = "0038_ledger_book"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None


def upgrade() -> None:
    from sqlalchemy import inspect

    tables = set(inspect(op.get_bind()).get_table_names())
    if "tracked_accounts" not in tables:
        op.create_table(
            "tracked_accounts",
            sa.Column("id", sa.String(80), primary_key=True),
            sa.Column("book", sa.String(8), nullable=False),
            sa.Column("chain", sa.String(40), nullable=False),
            sa.Column("address", sa.String(160), nullable=False),
            sa.Column("label", sa.String(120), nullable=False, server_default=""),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("book", "chain", "address", name="uq_tracked_account_book_address"),
        )
        op.create_index("ix_tracked_accounts_book", "tracked_accounts", ["book"])
        op.create_index("ix_tracked_accounts_chain", "tracked_accounts", ["chain"])
        op.create_index("ix_tracked_accounts_created_at", "tracked_accounts", ["created_at"])
    if "ledger_quarantine" not in tables:
        op.create_table(
            "ledger_quarantine",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("book", sa.String(8), nullable=False),
            sa.Column("chain", sa.String(40), nullable=False),
            sa.Column("account", sa.String(160), nullable=False),
            sa.Column("reason", sa.String(64), nullable=False),
            sa.Column(
                "detail",
                sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql"),
                nullable=False,
            ),
            sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("cleared_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("cleared_by_kind", sa.String(16), nullable=True),
            sa.Column("cleared_by_id", sa.String(120), nullable=True),
            sa.Column("note", sa.Text(), nullable=True),
        )
        op.create_index("ix_ledger_quarantine_book", "ledger_quarantine", ["book"])
        op.create_index("ix_ledger_quarantine_chain", "ledger_quarantine", ["chain"])
        op.create_index("ix_ledger_quarantine_account", "ledger_quarantine", ["account"])
        op.create_index("ix_ledger_quarantine_opened_at", "ledger_quarantine", ["opened_at"])
        op.create_index(
            "uq_quarantine_active",
            "ledger_quarantine",
            ["book", "chain", "account"],
            unique=True,
            postgresql_where=sa.text("cleared_at IS NULL"),
            sqlite_where=sa.text("cleared_at IS NULL"),
        )


def downgrade() -> None:
    op.drop_table("ledger_quarantine")
    op.drop_table("tracked_accounts")
