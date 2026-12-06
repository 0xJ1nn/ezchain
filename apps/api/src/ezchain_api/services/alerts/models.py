# SPDX-License-Identifier: AGPL-3.0-or-later
"""Server-side metadata alert storage.

Rules, observations and triggered alerts live in the API's own tables. Nothing here
holds key material or money state: a rule names a metadata field and a threshold, and an
exit action only arms the existing protection path, which places the reduce-only order.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column

from ...db import Base
from ...models import MONEY


def new_id() -> str:
    return str(uuid4())


class MetadataAlertRuleRow(Base):
    """One alert rule, owned by the principal that created it.

    A rule is not workspace-global: ``owner`` is the authenticated subject that wrote it,
    and every list, delete and exit-arming call is scoped to the caller. An exit rule arms
    the shared position, so an agent's rule must never stand in for a person's.
    """

    __tablename__ = "metadata_alert_rules"
    __table_args__ = (
        Index("ix_metadata_alert_rules_token", "chain", "token_address"),
        Index("ix_metadata_alert_rules_owner", "owner"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    owner: Mapped[str] = mapped_column(String(120), nullable=False)
    chain: Mapped[str] = mapped_column(String(40), nullable=False)
    token_address: Mapped[str] = mapped_column(String(160), nullable=False)
    field: Mapped[str] = mapped_column(String(120), nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)
    threshold_pct: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    window: Mapped[str] = mapped_column(String(8), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_triggered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MetadataAlertSampleRow(Base):
    __tablename__ = "metadata_alert_samples"
    __table_args__ = (Index("ix_metadata_alert_samples_window", "rule_id", "observed_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    rule_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("metadata_alert_rules.id", ondelete="CASCADE"), nullable=False
    )
    value: Mapped[Decimal] = mapped_column(MONEY, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MetadataAlertEventRow(Base):
    __tablename__ = "metadata_alert_events"
    __table_args__ = (Index("ix_metadata_alert_events_time", "triggered_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    rule_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("metadata_alert_rules.id", ondelete="CASCADE"), nullable=False
    )
    chain: Mapped[str] = mapped_column(String(40), nullable=False)
    token_address: Mapped[str] = mapped_column(String(160), nullable=False)
    field: Mapped[str] = mapped_column(String(120), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[str] = mapped_column(String(400), nullable=False)
    arm_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    triggered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
