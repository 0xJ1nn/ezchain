# SPDX-License-Identifier: AGPL-3.0-or-later
"""The agent-order approval queue and the per-user automation tier.

An agent order under the ``manual`` tier waits here for a person. These routes are the
decision surface: an agent key may read the queue, and only a person may approve, reject,
or change the tier. Approving executes the stored order through the one paper execution
path; a rejection refuses it with the person's own reason.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from ezchain_adapters import AdapterError, DexScreenerClient, QuoteRouter
from ezchain_core.reason_codes import message_for

from ..actor import ACTOR_HUMAN, from_principal
from ..config import Settings, get_settings
from ..deps import get_dexscreener, get_quote_router, get_session
from ..errors import adapter_http_error
from ..models import PaperOrderRow
from ..ownership import order_owner, request_principal, require_owned
from ..schemas import (
    ApprovalDecisionIn,
    ApprovalOut,
    ApprovalRejectIn,
    AutomationOut,
    AutomationTierIn,
)
from ..services import agent_pin, approvals, device_pairing, key_scope, paper
from ..services.api_keys import Principal

router = APIRouter(prefix="/api/v1/paper", tags=["approvals"])


def _refusal(exc: approvals.ApprovalError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message, "retryable": False},
    )


def _pin_refusal(exc: agent_pin.PinError) -> HTTPException:
    return HTTPException(
        status_code=exc.status_code,
        detail={"code": exc.code, "message": exc.message, "retryable": False},
    )


def _approval_owner(session: Session, order_id: str) -> str | None:
    order = session.get(PaperOrderRow, order_id)
    return None if order is None else order_owner(session, order)


def _require_device_bound(session: Session, principal: Principal | None, order_id: str) -> None:
    """Refuse a device whose resource bindings do not cover this approval's order."""
    order = session.get(PaperOrderRow, order_id)
    strategy_id = None if order is None else order.strategy_id
    try:
        device_pairing.require_bound(
            principal,
            order_id=order_id,
            strategy_id=strategy_id,
        )
    except device_pairing.DeviceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc


def _visible_to(session: Session, principal: Principal | None, order_id: str) -> bool:
    """True when the caller may see one approval: the operator, or the order's owner.

    A paired device sees only what its scope and resource bindings cover, so a device
    confined to one order cannot even list another.
    """
    if principal is None or getattr(principal, "legacy", False):
        return True
    order = session.get(PaperOrderRow, order_id)
    owner = None if order is None else order_owner(session, order)
    if owner is None or owner != getattr(principal, "subject", None):
        return False
    strategy_id = None if order is None else order.strategy_id
    return device_pairing.permits(
        principal,
        order_id=order_id,
        strategy_id=strategy_id,
    )


@router.get("/approvals", response_model=list[ApprovalOut])
def list_approvals(
    request: Request,
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    session: Session = Depends(get_session),
) -> list[ApprovalOut]:
    """The queue, newest first. An agent key may read it; it shows who decided what.

    A ``pending`` row past its window reports ``expired`` without this read writing
    anything, and a stored status that is not one of the declared values reports
    ``failed`` rather than being read as pending.
    """
    principal = request_principal(request)
    try:
        rows = approvals.list_approvals(session, status=status, limit=limit)
    except Exception as exc:  # noqa: BLE001 - an unreadable queue is a typed refusal
        raise _refusal(
            approvals.ApprovalStateUnreadable(f"the approval queue could not be read: {exc}")
        ) from exc
    return [
        ApprovalOut.model_validate(approvals.to_dict(row))
        for row in rows
        if _visible_to(session, principal, row.order_id)
    ]


@router.get("/approvals/{approval_id}", response_model=ApprovalOut)
def get_approval(
    approval_id: str, request: Request, session: Session = Depends(get_session)
) -> ApprovalOut:
    row = approvals.get(session, approval_id)
    if row is None:
        raise _refusal(approvals.ApprovalNotFound())
    principal = request_principal(request)
    require_owned(principal, _approval_owner(session, row.order_id), resource="approval")
    _require_device_bound(session, principal, row.order_id)
    return ApprovalOut.model_validate(approvals.to_dict(row))


@router.post("/approvals/{approval_id}/approve", response_model=ApprovalOut)
async def approve(
    approval_id: str,
    request: Request,
    payload: ApprovalDecisionIn | None = None,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    dexscreener: DexScreenerClient = Depends(get_dexscreener),
    quotes: QuoteRouter = Depends(get_quote_router),
) -> ApprovalOut:
    """Approve the stored order and execute it, through the normal paper path.

    The body may carry a note; it may not carry an order. What executes is what the agent
    proposed and the server stored, so an approval cannot be widened into a different
    trade. Refusals keep their reason code: an expired approval, an already-decided one,
    and a principal that is not a person each answer with their own code.
    """
    principal = request_principal(request)
    approval = approvals.get(session, approval_id)
    if approval is not None:
        require_owned(principal, _approval_owner(session, approval.order_id), resource="approval")
        _require_device_bound(session, principal, approval.order_id)
    person = from_principal(principal)
    note = None if payload is None else payload.note
    # The key's own bounds apply to the decision too: approving is what lets the stored
    # order run, so a key confined elsewhere cannot release it.
    stored = approvals.get(session, approval_id)
    if stored is not None:
        try:
            intent = approvals.intent_from_dict(stored.intent)
        except Exception:  # noqa: BLE001 - the service reports an invalid stored intent
            intent = None
        if intent is not None:
            denial = key_scope.check(
                principal,
                strategy_id=intent.strategy_id,
                chain=intent.chain,
                token_address=intent.token_address,
                notional_usd=intent.amount_usd if intent.side == "buy" else None,
            )
            if denial is not None:
                raise HTTPException(
                    status_code=403,
                    detail={"code": denial, "message": message_for(denial), "retryable": False},
                )
    # Approving is irreversible and releases a stored order, so a person's PIN (when one
    # is set) is required in addition to the hold. An agent key is refused by the service
    # below; it is never asked for a PIN it could not legitimately have.
    if person.kind == ACTOR_HUMAN:
        owner = (
            _approval_owner(session, stored.order_id) if stored is not None else None
        ) or person.principal
        try:
            agent_pin.require(session, owner, request.headers.get(agent_pin.PIN_HEADER))
        except agent_pin.PinError as exc:
            raise _pin_refusal(exc) from exc
    try:
        row, _order = await paper.approve_order(
            session,
            approval_id,
            settings,
            dexscreener,
            quotes,
            person=person,
            note=note,
        )
    except approvals.ApprovalError as exc:
        raise _refusal(exc) from exc
    except AdapterError as exc:
        # The service already recorded the spent claim as failed; the refusal is typed.
        raise adapter_http_error(exc) from exc
    return ApprovalOut.model_validate(approvals.to_dict(row))


@router.post("/approvals/{approval_id}/reject", response_model=ApprovalOut)
def reject(
    approval_id: str,
    request: Request,
    payload: ApprovalRejectIn,
    session: Session = Depends(get_session),
) -> ApprovalOut:
    """Refuse the stored order with the person's own reason."""
    principal = request_principal(request)
    approval = approvals.get(session, approval_id)
    if approval is not None:
        require_owned(principal, _approval_owner(session, approval.order_id), resource="approval")
        _require_device_bound(session, principal, approval.order_id)
    person = from_principal(getattr(request.state, "principal", None))
    try:
        row = paper.reject_order(session, approval_id, person=person, note=payload.note)
    except approvals.ApprovalError as exc:
        raise _refusal(exc) from exc
    return ApprovalOut.model_validate(approvals.to_dict(row))


def _automation_user(request: Request, settings: Settings) -> str:
    """The user whose tier these routes read or change: the caller's owner."""
    actor = from_principal(getattr(request.state, "principal", None))
    return approvals.ordering_user(actor, settings)


@router.get("/automation", response_model=AutomationOut)
def read_automation(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AutomationOut:
    """This user's automation tier. A new user is ``manual``: agent orders wait."""
    return AutomationOut.model_validate(
        approvals.automation_state(session, settings, _automation_user(request, settings))
    )


@router.put("/automation", response_model=AutomationOut)
def set_automation(
    payload: AutomationTierIn,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> AutomationOut:
    """Switch the tier. Only a person may, and ``full_auto`` needs the acknowledgement.

    The acknowledgement is persisted as an append-only consent row naming the user, the
    disclosure version and the moment; returning to ``manual`` leaves that history in
    place. A refused change writes nothing.
    """
    person = from_principal(getattr(request.state, "principal", None))
    try:
        state = approvals.set_tier(
            session,
            tier=payload.tier,
            actor=person,
            settings=settings,
            acknowledge_risk=payload.acknowledge_risk,
        )
    except approvals.ApprovalError as exc:
        raise _refusal(exc) from exc
    return AutomationOut.model_validate(state)
