# SPDX-License-Identifier: AGPL-3.0-or-later
"""Alert rules: CRUD and evaluation against observed market data.

A rule is a persisted condition (price above/below, percent change over a window, or
volume). Evaluation reads the latest market snapshot for the token and records an
append-only history event. Missing or unknown data is a reason-coded failure, never a
false trigger and never a fake zero (CONTRACT I3).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from ezchain_adapters import get_chain

from ..models import AlertEventRow, AlertRuleRow, MarketSnapshotRow, now

SUPPORTED_METRICS = ("price_usd", "price_change_pct", "volume_usd")
SUPPORTED_OPERATORS = ("above", "below")
# Percent-change windows map to persisted snapshot fields.
WINDOW_FIELDS: dict[int, str] = {
    300: "price_change_m5",
    3600: "price_change_h1",
    21600: "price_change_h6",
    86400: "price_change_h24",
}


class AlertRuleError(ValueError):
    """A typed refusal for an invalid or missing alert rule."""

    def __init__(self, code: str, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class Evaluation:
    status: str  # triggered | failed | skipped
    reason_code: str | None
    message: str
    observed_value: Decimal | None
    threshold: Decimal | None
    source: str | None
    observed_at: datetime | None


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _iso(value: datetime | None) -> str | None:
    aware = _aware(value)
    return None if aware is None else aware.isoformat()


def _num(value: Decimal | None) -> str | None:
    if value is None:
        return None
    # Normalize without exponent noise but keep precision stable.
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _normalize_chain(value: str) -> str:
    chain = value.strip().lower()[:40]
    if get_chain(chain) is None:
        raise AlertRuleError(
            "ALERT_RULE_INVALID",
            f"unknown chain {chain or '(empty)'}",
        )
    return chain


def _normalize_token(value: str) -> str:
    token = value.strip()[:160]
    if len(token) < 2:
        raise AlertRuleError("ALERT_RULE_INVALID", "token_address is required")
    return token


def _normalize_metric(value: str) -> str:
    metric = value.strip().lower()
    if metric not in SUPPORTED_METRICS:
        raise AlertRuleError(
            "ALERT_RULE_INVALID",
            f"metric must be one of: {', '.join(SUPPORTED_METRICS)}",
        )
    return metric


def _normalize_operator(value: str) -> str:
    op = value.strip().lower()
    if op not in SUPPORTED_OPERATORS:
        raise AlertRuleError(
            "ALERT_RULE_INVALID",
            f"operator must be one of: {', '.join(SUPPORTED_OPERATORS)}",
        )
    return op


def _normalize_threshold(value: Any) -> Decimal:
    try:
        threshold = Decimal(str(value))
    except Exception as exc:
        raise AlertRuleError("ALERT_RULE_INVALID", "threshold must be a decimal number") from exc
    if not threshold.is_finite():
        raise AlertRuleError("ALERT_RULE_INVALID", "threshold must be a finite number")
    return threshold


def _normalize_window(metric: str, value: Any) -> int | None:
    if metric == "price_change_pct":
        if value is None:
            raise AlertRuleError(
                "ALERT_RULE_INVALID",
                "window_seconds is required for price_change_pct rules",
            )
        try:
            window = int(value)
        except Exception as exc:
            raise AlertRuleError("ALERT_RULE_INVALID", "window_seconds must be an integer") from exc
        if window not in WINDOW_FIELDS:
            supported = ", ".join(str(k) for k in WINDOW_FIELDS)
            raise AlertRuleError(
                "ALERT_RULE_INVALID",
                f"window_seconds must be one of: {supported}",
            )
        return window
    if value is not None:
        # For non-window metrics, ignore/forbid? Forbid to keep meaning clear.
        raise AlertRuleError(
            "ALERT_RULE_INVALID",
            "window_seconds is only valid for price_change_pct rules",
        )
    return None


def _normalize_cooldown(value: Any) -> int:
    if value is None:
        return 0
    try:
        cooldown = int(value)
    except Exception as exc:
        raise AlertRuleError("ALERT_RULE_INVALID", "cooldown_seconds must be an integer") from exc
    if cooldown < 0 or cooldown > 86400 * 30:
        raise AlertRuleError("ALERT_RULE_INVALID", "cooldown_seconds must be between 0 and 2592000")
    return cooldown


def validate_payload(payload: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if not partial or "chain" in payload:
        out["chain"] = _normalize_chain(str(payload.get("chain", "")))
    if not partial or "token_address" in payload:
        out["token_address"] = _normalize_token(str(payload.get("token_address", "")))
    if not partial or "metric" in payload:
        out["metric"] = _normalize_metric(str(payload.get("metric", "")))
    if not partial or "operator" in payload:
        out["operator"] = _normalize_operator(str(payload.get("operator", "")))
    if not partial or "threshold" in payload:
        if "threshold" not in payload:
            raise AlertRuleError("ALERT_RULE_INVALID", "threshold is required")
        out["threshold"] = _normalize_threshold(payload["threshold"])
    if not partial or "window_seconds" in payload:
        metric = out.get("metric") or str(payload.get("metric", ""))
        metric = _normalize_metric(metric) if metric else ""
        out["window_seconds"] = _normalize_window(metric, payload.get("window_seconds"))
    if "name" in payload:
        name = payload.get("name")
        if name is None:
            out["name"] = None
        else:
            name = str(name).strip()[:160]
            out["name"] = name or None
    if "enabled" in payload:
        enabled = payload.get("enabled")
        if not isinstance(enabled, bool):
            raise AlertRuleError("ALERT_RULE_INVALID", "enabled must be a boolean")
        out["enabled"] = enabled
    if "cooldown_seconds" in payload:
        out["cooldown_seconds"] = _normalize_cooldown(payload.get("cooldown_seconds"))
    return out


def rule_to_dict(row: AlertRuleRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "chain": row.chain,
        "token_address": row.token_address,
        "metric": row.metric,
        "operator": row.operator,
        "threshold": _num(Decimal(str(row.threshold))),
        "window_seconds": row.window_seconds,
        "enabled": bool(row.enabled),
        "cooldown_seconds": int(row.cooldown_seconds or 0),
        "last_evaluated_at": _iso(row.last_evaluated_at),
        "last_triggered_at": _iso(row.last_triggered_at),
        "created_at": _iso(row.created_at),
        "updated_at": _iso(row.updated_at),
    }


def event_to_dict(row: AlertEventRow) -> dict[str, Any]:
    return {
        "id": row.id,
        "rule_id": row.rule_id,
        "status": row.status,
        "reason_code": row.reason_code,
        "message": row.message,
        "observed_value": _num(Decimal(str(row.observed_value)))
        if row.observed_value is not None
        else None,
        "threshold": _num(Decimal(str(row.threshold))) if row.threshold is not None else None,
        "source": row.source,
        "observed_at": _iso(row.observed_at),
        "created_at": _iso(row.created_at),
    }


def create_rule(session: Session, payload: dict[str, Any]) -> AlertRuleRow:
    data = validate_payload(payload)
    row = AlertRuleRow(**data)
    session.add(row)
    session.flush()
    return row


def list_rules(session: Session, *, limit: int = 200) -> list[AlertRuleRow]:
    return list(
        session.scalars(
            select(AlertRuleRow).order_by(desc(AlertRuleRow.created_at)).limit(limit)
        ).all()
    )


def get_rule(session: Session, rule_id: str) -> AlertRuleRow:
    row = session.get(AlertRuleRow, rule_id)
    if row is None:
        raise AlertRuleError(
            "ALERT_RULE_NOT_FOUND", f"alert rule {rule_id} not found", status_code=404
        )
    return row


def update_rule(session: Session, rule_id: str, payload: dict[str, Any]) -> AlertRuleRow:
    row = get_rule(session, rule_id)
    # Validate against merged view so window/metric consistency is enforced.
    merged = {
        "chain": row.chain,
        "token_address": row.token_address,
        "metric": row.metric,
        "operator": row.operator,
        "threshold": row.threshold,
        "window_seconds": row.window_seconds,
        "name": row.name,
        "enabled": row.enabled,
        "cooldown_seconds": row.cooldown_seconds,
    }
    merged.update(payload)
    data = validate_payload(merged)
    # apply only provided fields (and normalized)
    for key in (
        "name",
        "enabled",
        "cooldown_seconds",
        "chain",
        "token_address",
        "metric",
        "operator",
        "threshold",
        "window_seconds",
    ):
        if key in data:
            setattr(row, key, data[key])
    row.updated_at = now()
    session.add(row)
    session.flush()
    return row


def delete_rule(session: Session, rule_id: str) -> None:
    row = get_rule(session, rule_id)
    # delete history first for FK safety
    events = session.scalars(select(AlertEventRow).where(AlertEventRow.rule_id == row.id)).all()
    for event in events:
        session.delete(event)
    session.delete(row)
    session.flush()


def list_events(
    session: Session, *, rule_id: str | None = None, limit: int = 200
) -> list[AlertEventRow]:
    stmt = select(AlertEventRow).order_by(desc(AlertEventRow.created_at)).limit(limit)
    if rule_id is not None:
        get_rule(session, rule_id)
        stmt = stmt.where(AlertEventRow.rule_id == rule_id)
    return list(session.scalars(stmt).all())


def _snapshot_for(session: Session, chain: str, token_address: str) -> MarketSnapshotRow | None:
    return session.scalar(
        select(MarketSnapshotRow).where(
            MarketSnapshotRow.chain == chain,
            MarketSnapshotRow.token_address == token_address,
        )
    )


def _metric_value(
    rule: AlertRuleRow, snapshot: MarketSnapshotRow
) -> tuple[Decimal | None, str | None]:
    source = snapshot.source
    if rule.metric == "price_usd":
        return (None if snapshot.price_usd is None else Decimal(str(snapshot.price_usd))), source
    if rule.metric == "volume_usd":
        return (
            None if snapshot.volume_24h_usd is None else Decimal(str(snapshot.volume_24h_usd))
        ), source
    if rule.metric == "price_change_pct":
        field = WINDOW_FIELDS.get(int(rule.window_seconds or 0))
        if field is None:
            return None, source
        value = getattr(snapshot, field, None)
        return (None if value is None else Decimal(str(value))), source
    return None, source


def _compare(operator: str, observed: Decimal, threshold: Decimal) -> bool:
    if operator == "above":
        return observed > threshold
    if operator == "below":
        return observed < threshold
    return False


def _fail(
    code: str,
    rule: AlertRuleRow,
    *,
    message: str,
    threshold: Decimal,
    source: str | None,
    observed_at: datetime | None,
) -> AlertEventRow:
    return AlertEventRow(
        rule_id=rule.id,
        status="failed",
        reason_code=code,
        message=message,
        observed_value=None,
        threshold=threshold,
        source=source,
        observed_at=observed_at,
    )


def evaluate_rule(
    session: Session, rule: AlertRuleRow, *, record_skips: bool = False
) -> AlertEventRow | None:
    """Evaluate one rule and record a triggered/failed event.

    Returns the created event, or None when the rule did not trigger and was not a failure.
    """
    evaluated_at = now()
    rule.last_evaluated_at = evaluated_at

    snapshot = _snapshot_for(session, rule.chain, rule.token_address)
    threshold = Decimal(str(rule.threshold))
    if snapshot is None:
        event = _fail(
            "ALERT_DATA_UNAVAILABLE",
            rule,
            message=(
                f"No market snapshot for {rule.chain}:{rule.token_address}; alert not evaluated."
            ),
            threshold=threshold,
            source=None,
            observed_at=None,
        )
        session.add(event)
        session.add(rule)
        session.flush()
        return event

    observed, source = _metric_value(rule, snapshot)
    observed_at = _aware(snapshot.observed_at)
    if observed is None:
        event = _fail(
            "ALERT_DATA_UNAVAILABLE",
            rule,
            message="Required market value is unknown; alert not evaluated.",
            threshold=threshold,
            source=source,
            observed_at=observed_at,
        )
        session.add(event)
        session.add(rule)
        session.flush()
        return event

    # Cooldown: skip triggering (but not evaluation record) when recently triggered.
    if rule.last_triggered_at is not None and int(rule.cooldown_seconds or 0) > 0:
        last = _aware(rule.last_triggered_at)
        if last is not None and evaluated_at - last < timedelta(seconds=int(rule.cooldown_seconds)):
            if record_skips:
                event = AlertEventRow(
                    rule_id=rule.id,
                    status="skipped",
                    reason_code=None,
                    message="Rule is in cooldown window; evaluation skipped.",
                    observed_value=observed,
                    threshold=threshold,
                    source=source,
                    observed_at=observed_at,
                )
                session.add(event)
            session.add(rule)
            session.flush()
            return None

    triggered = _compare(rule.operator, observed, threshold)
    if not triggered:
        session.add(rule)
        session.flush()
        return None

    rule.last_triggered_at = evaluated_at
    direction = "above" if rule.operator == "above" else "below"
    event = AlertEventRow(
        rule_id=rule.id,
        status="triggered",
        reason_code=None,
        message=(
            f"{rule.metric} is {direction} threshold: "
            f"observed {_num(observed)} {direction} {_num(threshold)}."
        ),
        observed_value=observed,
        threshold=threshold,
        source=source,
        observed_at=observed_at,
    )
    session.add(event)
    session.add(rule)
    session.flush()
    return event


def evaluate_enabled_rules(session: Session, *, limit: int = 500) -> list[AlertEventRow]:
    rules = list(
        session.scalars(
            select(AlertRuleRow).where(AlertRuleRow.enabled.is_(True)).limit(limit)
        ).all()
    )
    events: list[AlertEventRow] = []
    for rule in rules:
        event = evaluate_rule(session, rule)
        if event is not None:
            events.append(event)
    return events
