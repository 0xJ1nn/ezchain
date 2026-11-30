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

from ezchain_core.reason_codes import TRANSACTION_UNDECODABLE

from ..actor import from_principal
from ..schemas import LiveOrderStatusOut, LivePrepareIn, LivePrepareOut, LiveSubmitIn
from ..services import live_orders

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


def _out(status: live_orders.LiveOrderStatus) -> LiveOrderStatusOut:
    """The schema is built field by field, so no untyped mapping crosses the boundary."""
    return LiveOrderStatusOut(
        order_id=status.order_id,
        mode=status.mode,
        status=status.status,
        approval_digest=status.approval_digest,
        transaction_hash=status.transaction_hash,
        reason=status.reason,
    )


@router.post("/orders/prepare", response_model=LivePrepareOut)
async def prepare_order(
    payload: LivePrepareIn,
    request: Request,
    service: live_orders.LiveOrderService = Depends(get_live_orders),
) -> LivePrepareOut:
    """Build, simulate and hold the exact unsigned bytes the wallet is asked to sign."""
    value = live_orders.LiveOrderInput(
        chain=payload.chain,
        token_address=payload.token_address,
        side=payload.side,
        amount_usd=payload.amount_usd,
        idempotency_key=payload.idempotency_key,
        actor=from_principal(getattr(request.state, "principal", None)).principal,
    )
    try:
        prepared = await service.prepare(value)
    except live_orders.LiveOrdersRefused as exc:
        raise _refuse(exc) from None
    return LivePrepareOut(
        order_id=value.idempotency_key,
        mode="live",
        chain=prepared.chain,
        raw=base64.b64encode(prepared.raw).decode("ascii"),
        payload_digest=prepared.payload_digest,
        approval_digest=prepared.approval_digest,
    )


@router.post("/orders/{order_id}/submit", response_model=LiveOrderStatusOut)
async def submit_signed_order(
    order_id: str,
    payload: LiveSubmitIn,
    service: live_orders.LiveOrderService = Depends(get_live_orders),
) -> LiveOrderStatusOut:
    """Submit the wallet's signature; only a verified signature can reach a venue."""
    from ezchain_executor import WalletSignature

    signature = WalletSignature(
        raw=_base64_bytes(payload.raw),
        signature=_base64_bytes(payload.signature),
        payload_digest=payload.payload_digest,
        approval_digest=payload.approval_digest,
    )
    try:
        status = await service.submit(order_id, signature)
    except live_orders.LiveOrdersRefused as exc:
        raise _refuse(exc) from None
    return _out(status)


@router.get("/orders/{order_id}", response_model=LiveOrderStatusOut)
def order_status(
    order_id: str,
    service: live_orders.LiveOrderService = Depends(get_live_orders),
) -> LiveOrderStatusOut:
    """Read the mode-tagged status; a paper read can never answer for a live order."""
    try:
        status = service.status(order_id)
    except live_orders.LiveOrdersRefused as exc:
        raise _refuse(exc) from None
    return _out(status)
