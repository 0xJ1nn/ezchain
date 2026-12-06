# SPDX-License-Identifier: AGPL-3.0-or-later
"""Alert rule CRUD, evaluation and history.

Rules are user-defined conditions over observed market data. Evaluation never fabricates a
price: missing or unknown data produces a reason-coded failed event, not a trigger.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..deps import get_session
from ..schemas_alerts import (
    AlertEvaluateOut,
    AlertEventOut,
    AlertRuleIn,
    AlertRuleOut,
    AlertRulePatch,
)
from ..services import alert_rules

router = APIRouter(prefix="/api/v1/alerts", tags=["alerts"])


def _refusal(exc: alert_rules.AlertRuleError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message, "retryable": False},
    )


@router.get("/rules", response_model=list[AlertRuleOut])
def list_rules(
    limit: int = Query(default=200, ge=1, le=500),
    session: Session = Depends(get_session),
) -> list[AlertRuleOut]:
    return [
        AlertRuleOut.model_validate(alert_rules.rule_to_dict(row))
        for row in alert_rules.list_rules(session, limit=limit)
    ]


@router.post("/rules", response_model=AlertRuleOut, status_code=201)
def create_rule(payload: AlertRuleIn, session: Session = Depends(get_session)) -> AlertRuleOut:
    try:
        row = alert_rules.create_rule(session, payload.model_dump())
    except alert_rules.AlertRuleError as exc:
        raise _refusal(exc) from exc
    session.commit()
    session.refresh(row)
    return AlertRuleOut.model_validate(alert_rules.rule_to_dict(row))


@router.get("/rules/{rule_id}", response_model=AlertRuleOut)
def get_rule(rule_id: str, session: Session = Depends(get_session)) -> AlertRuleOut:
    try:
        row = alert_rules.get_rule(session, rule_id)
    except alert_rules.AlertRuleError as exc:
        raise _refusal(exc) from exc
    return AlertRuleOut.model_validate(alert_rules.rule_to_dict(row))


@router.patch("/rules/{rule_id}", response_model=AlertRuleOut)
def update_rule(
    rule_id: str,
    payload: AlertRulePatch,
    session: Session = Depends(get_session),
) -> AlertRuleOut:
    try:
        row = alert_rules.update_rule(
            session,
            rule_id,
            payload.model_dump(exclude_unset=True),
        )
    except alert_rules.AlertRuleError as exc:
        raise _refusal(exc) from exc
    session.commit()
    session.refresh(row)
    return AlertRuleOut.model_validate(alert_rules.rule_to_dict(row))


@router.delete("/rules/{rule_id}", response_model=dict[str, bool])
def delete_rule(rule_id: str, session: Session = Depends(get_session)) -> dict[str, bool]:
    try:
        alert_rules.delete_rule(session, rule_id)
    except alert_rules.AlertRuleError as exc:
        raise _refusal(exc) from exc
    session.commit()
    return {"deleted": True}


@router.get("/history", response_model=list[AlertEventOut])
def list_history(
    rule_id: str | None = Query(default=None, min_length=1, max_length=36),
    limit: int = Query(default=200, ge=1, le=500),
    session: Session = Depends(get_session),
) -> list[AlertEventOut]:
    try:
        rows = alert_rules.list_events(session, rule_id=rule_id, limit=limit)
    except alert_rules.AlertRuleError as exc:
        raise _refusal(exc) from exc
    return [AlertEventOut.model_validate(alert_rules.event_to_dict(row)) for row in rows]


@router.post("/evaluate", response_model=AlertEvaluateOut)
def evaluate_rules(
    rule_id: str | None = Query(default=None, min_length=1, max_length=36),
    session: Session = Depends(get_session),
) -> AlertEvaluateOut:
    """Evaluate enabled rules (or one rule) against the latest market snapshots.

    Triggered and failed evaluations are recorded as history events. Missing data is a
    reason-coded failure, never a false trigger.
    """
    try:
        if rule_id is not None:
            rule = alert_rules.get_rule(session, rule_id)
            event = alert_rules.evaluate_rule(session, rule)
            events = [] if event is None else [event]
            evaluated = 1
        else:
            rules = alert_rules.list_rules(session)
            # evaluate only enabled rules, but report enabled count
            enabled = [r for r in rules if r.enabled]
            events = []
            for rule in enabled:
                ev = alert_rules.evaluate_rule(session, rule)
                if ev is not None:
                    events.append(ev)
            evaluated = len(enabled)
    except alert_rules.AlertRuleError as exc:
        raise _refusal(exc) from exc
    session.commit()
    for event in events:
        session.refresh(event)
    out = [AlertEventOut.model_validate(alert_rules.event_to_dict(event)) for event in events]
    return AlertEvaluateOut(
        evaluated=evaluated,
        triggered=sum(1 for e in out if e.status == "triggered"),
        failed=sum(1 for e in out if e.status == "failed"),
        events=out,
    )
