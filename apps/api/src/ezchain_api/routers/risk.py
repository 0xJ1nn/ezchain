# SPDX-License-Identifier: AGPL-3.0-or-later
"""Risk-check read route. It exposes settings, never an order or a key."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ..config import Settings, get_settings
from ..schemas_risk import RiskChecksOut
from ..services import risk

router = APIRouter(prefix="/api/v1/risk", tags=["risk"])


@router.get("/checks", response_model=RiskChecksOut)
def risk_checks(settings: Settings = Depends(get_settings)) -> dict[str, object]:
    """The effective warn | stop mode for every choice limit in this build."""
    return risk.describe_checks(settings)
