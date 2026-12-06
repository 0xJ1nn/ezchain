"""Position protection routes: arm/profile CRUD plus one manual evaluation."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from ezchain_adapters import DexScreenerClient, get_chain
from ezchain_core.protection import ProtectionValidationError

from ..actor import from_principal
from ..config import Settings, get_settings
from ..deps import get_dexscreener, get_session
from ..models import ProtectionArmRow
from ..schemas import (
    ProtectionArmCancelIn,
    ProtectionArmIn,
    ProtectionArmOut,
    ProtectionArmPatch,
    ProtectionEffectiveOut,
    ProtectionEvaluateOut,
    ProtectionEventOut,
    ProtectionProfileIn,
    ProtectionProfileOut,
)
from ..services import agent_permissions
from ..services import protection as protection_service
from ..services.protection import (
    ProtectionServiceError,
    arm_to_dict,
    profile_to_dict,
)

router = APIRouter(prefix="/api/v1/protection", tags=["protection"])


def _expected_version(value: int | None, request: Request) -> int | None:
    """One precondition, two spellings: the body field or an If-Match header.

    A malformed header is a 400, never silently ignored: a caller that thinks
    it sent a precondition must not get an unguarded write.
    """
    if value is not None:
        return value
    header = request.headers.get("if-match")
    if not header:
        return None
    try:
        return int(header.strip().strip('"'))
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_PRECONDITION",
                "message": "If-Match must carry an integer arm version",
                "retryable": False,
            },
        ) from exc


def _get_or_404(session: Session, arm_id: str) -> ProtectionArmRow:
    row = protection_service.get_arm(session, arm_id)
    if row is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "ARM_NOT_FOUND", "message": "protection arm not found"},
        )
    return row


def _validation_http(exc: ProtectionValidationError) -> HTTPException:
    status = 404 if exc.code in ("PROFILE_NOT_FOUND",) else 422
    return HTTPException(
        status_code=status,
        detail={"code": exc.code, "message": exc.message, "retryable": False},
    )


def _gate_configure(request: Request, session: Session, settings: Settings, change: str) -> None:
    """Hold or refuse an agent arming, editing or cancelling protection.

    An arm changes what happens to money after the app closes, so a ``read_only`` agent is
    refused and an ``ask`` agent's write is held for a person. A person's own call passes.
    """
    try:
        agent_permissions.gate_configure(
            session,
            actor=from_principal(getattr(request.state, "principal", None)),
            settings=settings,
            change=change,
        )
    except agent_permissions.ConfigureError as exc:
        raise agent_permissions.configure_http(exc) from exc


@router.get("/arms", response_model=list[ProtectionArmOut])
def list_arms(
    status: str | None = Query(default=None),
    chain: str | None = Query(default=None),
    token_address: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> list[ProtectionArmOut]:
    return [
        ProtectionArmOut.model_validate(arm_to_dict(row))
        for row in protection_service.list_arms(
            session, status=status, chain=chain, token_address=token_address
        )
    ]


@router.post("/arms", response_model=ProtectionArmOut, status_code=201)
def create_arm(
    payload: ProtectionArmIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProtectionArmOut:
    _gate_configure(request, session, settings, "protection.arm.create")
    if get_chain(payload.chain) is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {payload.chain}"},
        )
    try:
        row = protection_service.create_arm(
            session,
            chain=payload.chain,
            token_address=payload.token_address,
            token_symbol=payload.token_symbol,
            kind=payload.kind,
            params=payload.params,
            profile_id=payload.profile_id,
            expires_at=payload.expires_at,
        )
    except ProtectionValidationError as exc:
        raise _validation_http(exc) from exc
    return ProtectionArmOut.model_validate(arm_to_dict(row))


@router.get("/arms/{arm_id}", response_model=ProtectionArmOut)
def get_arm(arm_id: str, session: Session = Depends(get_session)) -> ProtectionArmOut:
    return ProtectionArmOut.model_validate(arm_to_dict(_get_or_404(session, arm_id)))


@router.patch("/arms/{arm_id}", response_model=ProtectionArmOut)
def patch_arm(
    arm_id: str,
    payload: ProtectionArmPatch,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProtectionArmOut:
    _gate_configure(request, session, settings, "protection.arm.patch")
    expected = _expected_version(payload.expected_version, request)
    try:
        row = protection_service.patch_arm(
            session, arm_id, payload.params, expected_version=expected
        )
    except ProtectionValidationError as exc:
        raise _validation_http(exc) from exc
    except ProtectionServiceError as exc:
        status = 404 if exc.code == "ARM_NOT_FOUND" else 409
        raise HTTPException(
            status_code=status,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc
    return ProtectionArmOut.model_validate(arm_to_dict(row))


@router.post("/arms/{arm_id}/cancel", response_model=ProtectionArmOut)
def cancel_arm(
    arm_id: str,
    request: Request,
    payload: ProtectionArmCancelIn | None = Body(default=None),
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> ProtectionArmOut:
    _gate_configure(request, session, settings, "protection.arm.cancel")
    expected = _expected_version(None if payload is None else payload.expected_version, request)
    try:
        row = protection_service.cancel_arm(session, arm_id, expected_version=expected)
    except ProtectionServiceError as exc:
        status = 404 if exc.code == "ARM_NOT_FOUND" else 409
        raise HTTPException(
            status_code=status,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc
    return ProtectionArmOut.model_validate(arm_to_dict(row))


@router.post("/arms/{arm_id}/evaluate", response_model=ProtectionEvaluateOut)
async def evaluate_arm(
    arm_id: str,
    request: Request,
    session: Session = Depends(get_session),
    dexscreener: DexScreenerClient = Depends(get_dexscreener),
) -> ProtectionEvaluateOut:
    """One engine tick for one arm, through the same OrderExecutor the loop uses."""
    row = _get_or_404(session, arm_id)
    executor = getattr(request.app.state, "order_executor", None)
    if executor is None:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "ORDER_EXECUTOR_UNAVAILABLE",
                "message": "paper order executor is not wired",
                "retryable": True,
            },
        )
    from ezchain_engine import evaluate_arm_row

    result = await evaluate_arm_row(session, row, dexscreener, executor)
    session.refresh(row)
    return ProtectionEvaluateOut(
        arm=ProtectionArmOut.model_validate(arm_to_dict(row)),
        action=result.action,
        reason=result.reason,
        sell_fraction=str(result.sell_fraction),
        order_id=result.order_id,
    )


@router.get("/profiles", response_model=list[ProtectionProfileOut])
def list_profiles(
    chain: str | None = Query(default=None), session: Session = Depends(get_session)
) -> list[ProtectionProfileOut]:
    return [
        ProtectionProfileOut.model_validate(profile_to_dict(row))
        for row in protection_service.list_profiles(session, chain=chain)
    ]


@router.post("/profiles", response_model=ProtectionProfileOut, status_code=201)
def create_profile(
    payload: ProtectionProfileIn, session: Session = Depends(get_session)
) -> ProtectionProfileOut:
    if payload.chain is not None and get_chain(payload.chain) is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {payload.chain}"},
        )
    try:
        row = protection_service.create_profile(
            session,
            name=payload.name,
            chain=payload.chain,
            kind=payload.kind,
            params=payload.params,
            rules=payload.rules,
        )
    except ProtectionValidationError as exc:
        raise _validation_http(exc) from exc
    return ProtectionProfileOut.model_validate(profile_to_dict(row))


@router.get("/profiles/effective", response_model=ProtectionEffectiveOut)
def effective_profile(
    chain: str, session: Session = Depends(get_session)
) -> ProtectionEffectiveOut:
    if get_chain(chain) is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {chain}"},
        )
    row = protection_service.resolve_profile_row(session, chain)
    return ProtectionEffectiveOut(
        chain=chain,
        profile=None if row is None else ProtectionProfileOut.model_validate(profile_to_dict(row)),
    )


def _arm_events(arm_id: str, session: Session, limit: int) -> list[ProtectionEventOut]:
    _get_or_404(session, arm_id)
    return [
        ProtectionEventOut.model_validate(protection_service.event_to_dict(row))
        for row in protection_service.list_events(session, arm_id, limit=limit)
    ]


@router.get("/arms/{arm_id}/events", response_model=list[ProtectionEventOut])
def arm_events(
    arm_id: str,
    limit: int = Query(default=200, ge=1, le=500),
    session: Session = Depends(get_session),
) -> list[ProtectionEventOut]:
    """Newest first. The trail is read-only; there is no event mutation route."""
    return _arm_events(arm_id, session, limit)
