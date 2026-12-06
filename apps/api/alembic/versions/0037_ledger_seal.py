# SPDX-License-Identifier: AGPL-3.0-or-later
"""Record the persisted ledger's tamper-evidence head (LEDGER.md §4).

Revision ID: 0037_ledger_seal
Revises: 0036_api_key_write_limit

The seal is a chained SHA-256 over the ordered ``ledger_entries`` tape. Computing it proves
nothing unless a head recorded earlier is compared against the tape: a table that can be
rewritten with its head is self-consistent and tamper-evident in name only. This table holds
the one head, written in the same transaction as the journal it covers.

Additive and forward-only (CONTRACT I8). An existing database has no head; the first journal
commit after the upgrade records one over the tape as it stands (the write path documents the
one-time trust-on-first-use), and every commit after it is checked.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0037_ledger_seal"
down_revision: str | None = "0036_api_key_write_limit"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

TABLE = "ledger_seal"


def upgrade() -> None:
    from sqlalchemy import inspect

    bind = op.get_bind()
    if TABLE in inspect(bind).get_table_names():
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("count", sa.BigInteger(), nullable=False),
        sa.Column("head", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    from sqlalchemy import inspect

    if TABLE not in inspect(op.get_bind()).get_table_names():
        return
    op.drop_table(TABLE)
