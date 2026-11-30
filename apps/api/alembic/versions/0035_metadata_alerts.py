"""Store metadata alert rules, observations and triggered alerts.

Revision ID: 0035_metadata_alerts
Revises: 0031_pair_address_width

A rule names one served metadata field, a direction, a percentage threshold and a window.
Observations are kept per rule so a change is measured from two real samples, and a source
outage records nothing. An exit rule only arms the existing protection path; it never
writes an order or a ledger row itself.

The earlier numbered migrations have not landed on the main branch yet, so this revision
chains from the current head rather than from a revision that does not exist there.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0035_metadata_alerts"
down_revision: str | None = "0031_pair_address_width"
branch_labels: Sequence[str] | None = None
depends_on: Sequence[str] | None = None

MONEY = sa.Numeric(38, 8)


def _tables() -> set[str]:
    from sqlalchemy import inspect

    return set(inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    existing = _tables()
    if "metadata_alert_rules" not in existing:
        op.create_table(
            "metadata_alert_rules",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column("chain", sa.String(40), nullable=False),
            sa.Column("token_address", sa.String(160), nullable=False),
            sa.Column("field", sa.String(120), nullable=False),
            sa.Column("direction", sa.String(8), nullable=False),
            sa.Column("threshold_pct", MONEY, nullable=False),
            sa.Column("window", sa.String(8), nullable=False),
            sa.Column("action", sa.String(16), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_triggered_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index(
            "ix_metadata_alert_rules_token", "metadata_alert_rules", ["chain", "token_address"]
        )
    if "metadata_alert_samples" not in existing:
        op.create_table(
            "metadata_alert_samples",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "rule_id",
                sa.String(36),
                sa.ForeignKey("metadata_alert_rules.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("value", MONEY, nullable=False),
            sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index(
            "ix_metadata_alert_samples_window",
            "metadata_alert_samples",
            ["rule_id", "observed_at"],
        )
    if "metadata_alert_events" not in existing:
        op.create_table(
            "metadata_alert_events",
            sa.Column("id", sa.String(36), primary_key=True),
            sa.Column(
                "rule_id",
                sa.String(36),
                sa.ForeignKey("metadata_alert_rules.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("chain", sa.String(40), nullable=False),
            sa.Column("token_address", sa.String(160), nullable=False),
            sa.Column("field", sa.String(120), nullable=False),
            sa.Column("code", sa.String(64), nullable=False),
            sa.Column("detail", sa.String(400), nullable=False),
            sa.Column("arm_id", sa.String(36), nullable=True),
            sa.Column("triggered_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_metadata_alert_events_time", "metadata_alert_events", ["triggered_at"])


def downgrade() -> None:
    existing = _tables()
    for table in ("metadata_alert_events", "metadata_alert_samples", "metadata_alert_rules"):
        if table in existing:
            op.drop_table(table)
