# SPDX-License-Identifier: AGPL-3.0-or-later
"""Risk-check routes: read the effective modes, write only the person's own modes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ..actor import from_principal
from ..config import Settings, get_settings
from ..deps import get_session
from ..schemas_risk import RiskChecksOut, RiskModesIn
from ..services import risk

router = APIRouter(prefix="/api/v1/risk", tags=["risk"])


def _owner(request: Request) -> str:
    """The user this request acts for, resolved from the authenticated principal."""
    return from_principal(getattr(request.state, "principal", None)).principal


@router.get("/checks", response_model=RiskChecksOut)
def risk_checks(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """The effective warn | stop mode for every choice limit in this build."""
    return risk.describe_checks(settings, session=session, owner=_owner(request))


@router.put("/checks", response_model=RiskChecksOut)
def update_risk_checks(
    payload: RiskModesIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> RiskChecksOut:
    """Persist one person's mode for the named limits and return the effective rows.

    The body has no agent field: the agent's mode is always ``stop`` and the order gate
    resolves it from the actor, never from a setting a caller can send.
    """
    owner = _owner(request)
    if not owner:
        raise HTTPException(status_code=403, detail="a principal is required to change risk limits")
    actor = from_principal(getattr(request.state, "principal", None))
    try:
        return RiskChecksOut.model_validate(
            risk.update_user_modes(session, settings, owner, payload.modes, actor)
        )
    except risk.RiskLimitRequiresPerson as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": str(exc), "retryable": False},
        ) from exc
