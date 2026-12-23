# SPDX-License-Identifier: AGPL-3.0-or-later
"""Metadata alert rules, evaluated against a bounded observation history.

A rule never reads a key and never places an order. It records a sample when a source
answers, compares two samples inside the rule's window, and — when the user asked for an
exit — arms the existing protection path, which places the reduce-only sell on its own
tick. Missing data only records nothing: no sample, no change and no alert.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ezchain_core import ProtectionValidationError
from ezchain_core.ledger import BOOK_LIVE, book_for_mode

from ...services.protection import ProtectionServiceError, create_arm
from .evaluate import (
    ACTIONS,
    DIRECTIONS,
    decide,
    field_value,
    valid_field,
    valid_window,
    window_seconds,
)
from .models import MetadataAlertEventRow, MetadataAlertRuleRow, MetadataAlertSampleRow

INVALID_RULE = "METADATA_ALERT_INVALID_RULE"
TRIGGERED = "METADATA_ALERT_TRIGGERED"
MAX_SAMPLES_PER_RULE = 500
LIVE_EXIT_REFUSED = (
    "an alert cannot arm an exit on the live account; set a stop on the position instead"
)


class AlertRuleError(ValueError):
    """A rule was written with a field, window, direction or threshold that cannot be read."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _decimal(raw: Any) -> Decimal:
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float, Decimal)):
        raise AlertRuleError(INVALID_RULE, "threshold_pct must be a finite number")
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError) as exc:
        raise AlertRuleError(INVALID_RULE, "threshold_pct must be a finite number") from exc
    if not value.is_finite() or value <= 0 or value > 100:
        raise AlertRuleError(INVALID_RULE, "threshold_pct must be between 0 and 100")
    return value


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (
        value.astimezone(UTC).isoformat() if value.tzinfo else value.replace(tzinfo=UTC).isoformat()
    )


def add_rule(
    session: Session,
    *,
    owner: str,
    chain: str,
    token_address: str,
    field: str,
    direction: str,
    threshold_pct: Any,
    window: str,
    action: str,
    now: datetime,
    mode: str = "paper",
) -> MetadataAlertRuleRow:
    """Create one rule for ``owner``, or return the same rule with that identity and threshold.

    A rule is owned, so a repeat is matched per owner: two principals adding the same terms
    each get their own row, and one can never be answered with another's rule.
    """
    if not owner.strip():
        raise AlertRuleError(INVALID_RULE, "owner is required")
    if not chain.strip() or not token_address.strip():
        raise AlertRuleError(INVALID_RULE, "chain and token_address are required")
    if not valid_field(field):
        raise AlertRuleError(INVALID_RULE, "field is not a served metadata metric")
    if direction not in DIRECTIONS:
        raise AlertRuleError(INVALID_RULE, "direction must be down or up")
    if not valid_window(window):
        raise AlertRuleError(INVALID_RULE, "window must be a served activity window")
    if action not in ACTIONS:
        raise AlertRuleError(INVALID_RULE, "action must be notify or exit")
    if action == "exit" and book_for_mode(mode) == BOOK_LIVE:
        raise AlertRuleError(INVALID_RULE, LIVE_EXIT_REFUSED)
    threshold = _decimal(threshold_pct)

    existing = session.scalar(
        select(MetadataAlertRuleRow).where(
            MetadataAlertRuleRow.owner == owner,
            MetadataAlertRuleRow.chain == chain,
            MetadataAlertRuleRow.token_address == token_address,
            MetadataAlertRuleRow.field == field,
            MetadataAlertRuleRow.direction == direction,
            MetadataAlertRuleRow.window == window,
            MetadataAlertRuleRow.action == action,
            MetadataAlertRuleRow.threshold_pct == threshold,
        )
    )
    if existing is not None:
        return existing
    row = MetadataAlertRuleRow(
        owner=owner,
        chain=chain,
        token_address=token_address,
        field=field,
        direction=direction,
        threshold_pct=threshold,
        window=window,
        action=action,
        created_at=now,
    )
    session.add(row)
    session.commit()
    session.refresh(row)
    return row


def list_rules(
    session: Session, *, owner: str, chain: str, token_address: str
) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(MetadataAlertRuleRow)
        .where(
            MetadataAlertRuleRow.owner == owner,
            MetadataAlertRuleRow.chain == chain,
            MetadataAlertRuleRow.token_address == token_address,
        )
        .order_by(MetadataAlertRuleRow.created_at)
    ).all()
    return [rule_to_dict(row) for row in rows]


def all_rules(session: Session) -> list[MetadataAlertRuleRow]:
    return list(
        session.scalars(
            select(MetadataAlertRuleRow).order_by(MetadataAlertRuleRow.created_at)
        ).all()
    )


def remove_rule(session: Session, rule_id: str, *, owner: str) -> bool:
    """Remove one rule the caller owns; another owner's rule is never touched."""
    row = session.get(MetadataAlertRuleRow, rule_id)
    if row is None or row.owner != owner:
        return False
    session.delete(row)
    session.commit()
    return True


def rule_to_dict(row: MetadataAlertRuleRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "chain": row.chain,
        "token_address": row.token_address,
        "field": row.field,
        "direction": row.direction,
        "threshold_pct": str(row.threshold_pct),
        "window": row.window,
        "action": row.action,
        "created_at": _iso(row.created_at),
        "last_triggered_at": _iso(row.last_triggered_at),
    }


def events(
    session: Session, *, owner: str, chain: str, token_address: str, limit: int = 50
) -> list[dict[str, Any]]:
    rows = session.scalars(
        select(MetadataAlertEventRow)
        .join(MetadataAlertRuleRow, MetadataAlertRuleRow.id == MetadataAlertEventRow.rule_id)
        .where(
            MetadataAlertRuleRow.owner == owner,
            MetadataAlertEventRow.chain == chain,
            MetadataAlertEventRow.token_address == token_address,
        )
        .order_by(MetadataAlertEventRow.triggered_at.desc())
        .limit(min(max(limit, 1), 100))
    ).all()
    return [
        {
            "id": row.id,
            "rule_id": row.rule_id,
            "chain": row.chain,
            "token_address": row.token_address,
            "field": row.field,
            "code": row.code,
            "detail": row.detail,
            "arm_id": row.arm_id,
            "triggered_at": _iso(row.triggered_at),
        }
        for row in rows
    ]


def _store_sample(
    session: Session,
    rule: MetadataAlertRuleRow,
    value: Decimal,
    observed_at: datetime,
    now: datetime,
) -> None:
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=UTC)
    duplicate = session.scalar(
        select(MetadataAlertSampleRow).where(
            MetadataAlertSampleRow.rule_id == rule.id,
            MetadataAlertSampleRow.value == value,
            MetadataAlertSampleRow.observed_at == observed_at,
        )
    )
    if duplicate is not None:
        return
    session.add(
        MetadataAlertSampleRow(
            rule_id=rule.id, value=value, observed_at=observed_at, created_at=now
        )
    )
    session.commit()
    count = session.scalar(
        select(func.count())
        .select_from(MetadataAlertSampleRow)
        .where(MetadataAlertSampleRow.rule_id == rule.id)
    )
    if count is not None and count > MAX_SAMPLES_PER_RULE:
        oldest = session.scalars(
            select(MetadataAlertSampleRow)
            .where(MetadataAlertSampleRow.rule_id == rule.id)
            .order_by(MetadataAlertSampleRow.observed_at)
            .limit(count - MAX_SAMPLES_PER_RULE)
        ).all()
        for row in oldest:
            session.delete(row)
        session.commit()


def _arm_exit(
    session: Session,
    rule: MetadataAlertRuleRow,
    metadata: Mapping[str, Any],
    price: Decimal,
    now: datetime,
) -> str | None:
    symbol = metadata.get("symbol")
    token_symbol = symbol.get("value") if isinstance(symbol, Mapping) else None
    try:
        arm = create_arm(
            session,
            chain=rule.chain,
            token_address=rule.token_address,
            token_symbol=str(token_symbol or ""),
            kind="stop_loss",
            params={"price_usd": str(price), "sell_fraction": "1"},
        )
    except (ProtectionValidationError, ProtectionServiceError):
        # No position, or an exit of that kind is already armed: there is nothing this
        # alert can add. The alert still stands, but no order and no arm are created
        # from a rule that cannot move money.
        return None
    return arm.id


def evaluate_rule(
    session: Session,
    rule: MetadataAlertRuleRow,
    metadata: Mapping[str, Any],
    *,
    now: datetime,
    mode: str = "paper",
) -> dict[str, Any] | None:
    """Record one observation and return an event only when two samples cross a threshold.

    A rule does not record which account it was written for, so it never sells real money: on
    the live account an exit rule still fires, and its event says that no exit was armed.
    """
    value, observed_at = field_value(metadata, rule.field)
    if value is None or observed_at is None:
        return None
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=UTC)
    span = window_seconds(rule.window)
    if observed_at > now + timedelta(minutes=5) or now - observed_at > timedelta(seconds=span):
        return None

    _store_sample(session, rule, value, observed_at, now)
    if rule.last_triggered_at is not None:
        last = rule.last_triggered_at
        if last.tzinfo is None:
            last = last.replace(tzinfo=UTC)
        if now - last < timedelta(seconds=span):
            return None

    samples = session.scalars(
        select(MetadataAlertSampleRow)
        .where(
            MetadataAlertSampleRow.rule_id == rule.id,
            MetadataAlertSampleRow.observed_at >= now - timedelta(seconds=span),
        )
        .order_by(MetadataAlertSampleRow.observed_at)
    ).all()
    distinct = {sample.observed_at: sample.value for sample in samples}
    if len(distinct) < 2:
        return None
    before, after = list(distinct.values())[0], list(distinct.values())[-1]
    if not decide(before, after, direction=rule.direction, threshold_pct=rule.threshold_pct):
        return None

    arm_id = None
    live = book_for_mode(mode) == BOOK_LIVE
    if rule.action == "exit" and not live:
        price, _ = field_value(metadata, "market.price_usd")
        if price is not None and price > 0:
            arm_id = _arm_exit(session, rule, metadata, price, now)

    detail = (
        f"{rule.field} moved from {before} to {after} "
        f"in {rule.window} ({rule.direction} {rule.threshold_pct}%)"
    )
    if rule.action == "exit" and live:
        detail = f"{detail}. No exit was armed: {LIVE_EXIT_REFUSED}"
    event = MetadataAlertEventRow(
        rule_id=rule.id,
        chain=rule.chain,
        token_address=rule.token_address,
        field=rule.field,
        code=TRIGGERED,
        detail=detail,
        arm_id=arm_id,
        triggered_at=now,
    )
    session.add(event)
    rule.last_triggered_at = now
    session.commit()
    return {
        "id": event.id,
        "rule_id": rule.id,
        "code": TRIGGERED,
        "detail": detail,
        "arm_id": arm_id,
        "triggered_at": _iso(now),
    }


def prune_samples(session: Session, *, now: datetime, max_age_seconds: int = 86400) -> int:
    cutoff = now - timedelta(seconds=max_age_seconds)
    stale = session.scalars(
        select(MetadataAlertSampleRow).where(MetadataAlertSampleRow.observed_at < cutoff)
    ).all()
    for row in stale:
        session.delete(row)
    session.commit()
    return len(stale)
