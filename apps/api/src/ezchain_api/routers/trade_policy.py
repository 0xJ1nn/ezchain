# SPDX-License-Identifier: AGPL-3.0-or-later
"""Trade policy: the profiles and sizing fields the order gate applies.

The read model is the same policy the order gate enforces, including each strategy's
effective profile and any sizing the profile would refuse. The write is a per-strategy
profile override; the middleware already refuses a non-read without a principal, so a
browser cannot change a fund-affecting limit anonymously. The preview runs the order
gate's own sizing resolver, so the verdict on the page is the verdict the order gets.
"""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from ezchain_core.trade_policy import PolicyError, SizeMode, size_amount_usd

from ..actor import from_principal
from ..config import Settings, get_settings
from ..deps import get_session
from ..ownership import request_principal, require_owned, strategy_owner
from ..schemas_trade_policy import (
    StrategyPolicyOut,
    StrategyRiskPolicyIn,
    TradePolicyOut,
    TradePolicyPreviewIn,
    TradePolicyPreviewOut,
)
from ..services import paper, risk, trade_policy

router = APIRouter(prefix="/api/v1/trade-policy", tags=["trade-policy"])


def _refusal(exc: PolicyError, status_code: int = 422) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": exc.code, "message": exc.message, "retryable": False},
    )


@router.get("", response_model=TradePolicyOut)
def read_trade_policy(
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> TradePolicyOut:
    """Every profile, its fields, and each strategy's effective policy."""
    return TradePolicyOut.model_validate(trade_policy.describe(session, settings))


@router.get("/preview", response_model=TradePolicyPreviewOut)
def preview_size(
    request: Request,
    amount_usd: Decimal = Query(gt=0),
    equity_usd: Decimal | None = Query(default=None, ge=0),
    profile: str | None = Query(default=None),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> TradePolicyPreviewOut:
    """Check one proposed buy against a profile with the order gate's resolver.

    With no equity supplied, the server prices the equity-relative limits
    against its own account: the ticket sends none, and a size over the
    percent-of-equity cap must warn before the hold, not only refuse after it.
    The snapshot is a read model, so the preview writes nothing.
    """
    requested = profile if profile is not None else settings.trade_risk_profile
    owner = from_principal(getattr(request.state, "principal", None)).principal
    try:
        if equity_usd is None:
            account = paper.account_snapshot(session)
            raw_equity = account.get("equity_usd")
            equity_usd = None if raw_equity is None else Decimal(str(raw_equity))
        return TradePolicyPreviewOut.model_validate(
            trade_policy.preview(
                requested,
                amount_usd,
                equity_usd,
                risk.choice_policy(settings, session=session, owner=owner),
            )
        )
    except PolicyError as exc:
        raise _refusal(exc) from exc


@router.post("/preview", response_model=TradePolicyPreviewOut)
def preview_ticket(
    payload: TradePolicyPreviewIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> TradePolicyPreviewOut:
    """Check a ticket sized by USD, equity percent or risk to the stop.

    The server computes the notional, reads the account equity itself when the mode
    needs it, and returns every reason code the order gate would raise. Nothing is
    quoted, ordered or written: a fresh account with no genesis journal previews at its
    real equity of zero instead of bootstrapping the account as a side effect.
    """
    named = [
        name
        for name, value in (
            ("amount_usd", payload.amount_usd),
            ("equity_pct", payload.equity_pct),
            ("risk_usd", payload.risk_usd),
        )
        if value is not None
    ]
    if len(named) != 1:
        raise _refusal(
            PolicyError("POLICY_INVALID", "name exactly one of amount_usd, equity_pct and risk_usd")
        )
    if payload.risk_usd is not None and payload.stop_loss_pct is None:
        raise _refusal(PolicyError("POLICY_INVALID", "risk_usd needs stop_loss_pct"))
    requested = payload.profile if payload.profile is not None else settings.trade_risk_profile
    owner = from_principal(getattr(request.state, "principal", None)).principal
    equity_usd = payload.equity_usd
    try:
        if equity_usd is None and (payload.equity_pct is not None or payload.risk_usd is not None):
            # The server owns the account read the order gate prices against, and a
            # preview only reads: no genesis bootstrap, so an empty account previews 0.
            account = paper.account_snapshot(session)
            raw_equity = account.get("equity_usd")
            equity_usd = None if raw_equity is None else Decimal(str(raw_equity))
        if payload.amount_usd is not None:
            mode: SizeMode = "usd"
            value: Decimal = payload.amount_usd
        elif payload.equity_pct is not None:
            mode = "equity_pct"
            value = payload.equity_pct
        else:
            assert payload.risk_usd is not None
            mode = "risk"
            value = payload.risk_usd
        size = size_amount_usd(mode, value, equity_usd, stop_loss_pct=payload.stop_loss_pct)
        return TradePolicyPreviewOut.model_validate(
            trade_policy.preview(
                requested,
                size,
                equity_usd,
                risk.choice_policy(settings, session=session, owner=owner),
                size_mode=mode,
                size_value=value,
            )
        )
    except PolicyError as exc:
        raise _refusal(exc) from exc


@router.put("/strategies/{strategy_id}", response_model=StrategyPolicyOut)
def update_strategy_policy(
    strategy_id: str,
    payload: StrategyRiskPolicyIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> StrategyPolicyOut:
    """Set or clear one strategy's profile, with acknowledgement at a loosening."""
    exists, owner = strategy_owner(session, strategy_id)
    if not exists:
        raise _refusal(PolicyError("STRATEGY_NOT_FOUND", "strategy not found"), 404)
    require_owned(request_principal(request), owner, resource="strategy")
    principal = getattr(request.state, "principal", None)
    actor = getattr(principal, "subject", None)
    try:
        updated = trade_policy.update_strategy(
            session,
            settings,
            strategy_id,
            risk_profile=payload.risk_profile,
            acknowledge_risk=payload.acknowledge_risk,
            actor=actor,
        )
    except PolicyError as exc:
        raise _refusal(exc, 404 if exc.code == "STRATEGY_NOT_FOUND" else 422) from exc
    return StrategyPolicyOut.model_validate(updated)
