# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live order routes: prepare, submit-signed, and status.

None of these routes can switch live on. The mode is derived by the server from the signed
gate record on every call, and a request in a paper or gated-off build is refused with the
gate reason code. The browser receives unsigned bytes and sends back a signature; it never
receives, stores or forwards a key.
"""

from __future__ import annotations

import base64
import binascii

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ezchain_core.reason_codes import TRANSACTION_UNDECODABLE, message_for

from ..actor import from_principal
from ..deps import get_session
from ..schemas import (
    LiveOrderStatusOut,
    LivePrepareIn,
    LivePrepareOut,
    LiveSubmitIn,
    LiveWalletTransactionOut,
)
from ..services import agent_pin, key_scope, live_orders

router = APIRouter(prefix="/api/v1/live", tags=["live"])


def get_live_orders(request: Request) -> live_orders.LiveOrderService:
    """The composed live service. Absent means this build has no live executor."""
    service = getattr(request.app.state, "live_orders", None)
    if not isinstance(service, live_orders.LiveOrderService):
        raise HTTPException(
            status_code=503,
            detail={"code": "GATE_NOT_MET", "message": "this build has no live order service"},
        )
    return service


def _base64_bytes(value: str) -> bytes:
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(
            status_code=422, detail={"code": TRANSACTION_UNDECODABLE, "message": "not base64"}
        ) from None


def _refuse(exc: live_orders.LiveOrdersRefused) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": exc.code, "message": str(exc)})


def _require_pin(session: Session, request: Request, owner: str) -> None:
    """A real-mode action needs the person's PIN when one is set, in addition to the hold."""
    try:
        agent_pin.require(session, owner, request.headers.get(agent_pin.PIN_HEADER))
    except agent_pin.PinError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc


def _out(status: live_orders.LiveOrderStatus) -> LiveOrderStatusOut:
    """The schema is built field by field, so no untyped mapping crosses the boundary."""
    return LiveOrderStatusOut(
        order_id=status.order_id,
        mode=status.mode,
        status=status.status,
        approval_digest=status.approval_digest,
        transaction_hash=status.transaction_hash,
        reason=status.reason,
        replayed=status.replayed,
    )


def _principal(request: Request) -> str:
    """The authenticated subject; a live order belongs to exactly one principal."""
    principal = from_principal(getattr(request.state, "principal", None))
    if not principal.owner:
        raise HTTPException(
            status_code=401,
            detail={
                "code": "UNAUTHORIZED",
                "message": "a principal is required",
                "retryable": False,
            },
        )
    return principal.owner


@router.post("/orders/prepare", response_model=LivePrepareOut)
async def prepare_order(
    payload: LivePrepareIn,
    request: Request,
    session: Session = Depends(get_session),
    service: live_orders.LiveOrderService = Depends(get_live_orders),
) -> LivePrepareOut:
    """Build, simulate and hold the exact unsigned bytes the wallet is asked to sign."""
    owner = _principal(request)
    _require_pin(session, request, owner)
    value = live_orders.LiveOrderInput(
        chain=payload.chain,
        token_address=payload.token_address,
        side=payload.side,
        amount_usd=payload.amount_usd,
        idempotency_key=payload.idempotency_key,
        actor=owner,
    )
    # The key's own bounds, before the order is priced or held: a key confined to one
    # strategy or token cannot name another, and its ceiling holds even when the
    # deployment's caps are higher.
    denial = key_scope.check(
        getattr(request.state, "principal", None),
        chain=value.chain,
        token_address=value.token_address,
        notional_usd=value.amount_usd if value.side == "buy" else None,
    )
    if denial is not None:
        raise HTTPException(
            status_code=403,
            detail={"code": denial, "message": message_for(denial), "retryable": False},
        )
    try:
        prepared = await service.prepare(value)
    except live_orders.LiveOrdersRefused as exc:
        raise _refuse(exc) from None
    transaction = prepared.wallet_transaction
    return LivePrepareOut(
        order_id=value.idempotency_key,
        mode="live",
        chain=prepared.chain,
        raw=base64.b64encode(prepared.raw).decode("ascii"),
        payload_digest=prepared.payload_digest,
        approval_digest=prepared.approval_digest,
        transaction=None
        if transaction is None
        else LiveWalletTransactionOut(
            to=transaction.to,
            value=transaction.value,
            data=transaction.data,
            chain_id=transaction.chain_id,
            gas=transaction.gas,
            max_fee_per_gas=transaction.max_fee_per_gas,
            max_priority_fee_per_gas=transaction.max_priority_fee_per_gas,
            nonce=transaction.nonce,
        ),
    )


@router.post("/orders/{order_id}/submit", response_model=LiveOrderStatusOut)
async def submit_signed_order(
    order_id: str,
    payload: LiveSubmitIn,
    request: Request,
    session: Session = Depends(get_session),
    service: live_orders.LiveOrderService = Depends(get_live_orders),
) -> LiveOrderStatusOut:
    """Submit the wallet's answer; only a verified one can reach a venue or the journal."""
    from ezchain_executor import WalletSignature

    _require_pin(session, request, _principal(request))

    signature = (
        None
        if payload.raw is None
        or payload.signature is None
        or payload.payload_digest is None
        or payload.approval_digest is None
        else WalletSignature(
            raw=_base64_bytes(payload.raw),
            signature=_base64_bytes(payload.signature),
            payload_digest=payload.payload_digest,
            approval_digest=payload.approval_digest,
        )
    )
    try:
        status = await service.submit(
            order_id,
            _principal(request),
            signature=signature,
            transaction_hash=payload.transaction_hash,
        )
    except live_orders.LiveOrdersRefused as exc:
        raise _refuse(exc) from None
    return _out(status)


@router.get("/orders/{order_id}", response_model=LiveOrderStatusOut)
def order_status(
    order_id: str,
    request: Request,
    service: live_orders.LiveOrderService = Depends(get_live_orders),
) -> LiveOrderStatusOut:
    """Read the mode-tagged status; a paper read can never answer for a live order."""
    try:
        status = service.status(order_id, _principal(request))
    except live_orders.LiveOrdersRefused as exc:
        raise _refuse(exc) from None
    return _out(status)
