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
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ezchain_core import Intent, utcnow
from ezchain_core.ledger import BOOK_LIVE
from ezchain_core.reason_codes import TRANSACTION_UNDECODABLE, message_for

from ..actor import ACTOR_HUMAN, from_principal
from ..config import Settings, get_settings
from ..deps import get_session
from ..schemas import (
    LiveAccountOut,
    LiveExecutionOut,
    LiveOrderIn,
    LiveOrderStatusOut,
    LivePrepareIn,
    LivePrepareOut,
    LiveQuoteOut,
    LiveSubmitIn,
    LiveTradeIn,
    LiveWalletTransactionOut,
    PositionOut,
    RiskReasonOut,
)
from ..services import agent_pin, key_scope, live_execution, live_orders, paper
from ..services.ledger_read import ledger_query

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


def get_live_execution(request: Request) -> live_execution.LiveExecution:
    """The composed live pipeline. Absent means a precondition is missing: 503."""
    service = getattr(request.app.state, "live_execution", None)
    if not isinstance(service, live_execution.LiveExecution):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "GATE_NOT_MET",
                "message": "live execution is not available; the live readiness report says why",
            },
        )
    return service


def _live_refusal(exc: live_execution.LiveExecutionRefused) -> HTTPException:
    return HTTPException(
        status_code=409, detail={"code": exc.code, "message": str(exc), "retryable": False}
    )


async def _live_intent(
    payload: LiveTradeIn,
    request: Request,
    service: live_execution.LiveExecution,
    *,
    idempotency_key: str,
) -> tuple[Intent, bool]:
    """The intent and whether a person asked for it, both from the principal."""
    principal = getattr(request.state, "principal", None)
    owner = _principal(request)
    actor = from_principal(principal)
    denial = key_scope.check(
        principal,
        chain=payload.chain,
        token_address=payload.token_address,
        notional_usd=payload.amount_usd,
    )
    if denial is not None:
        raise HTTPException(
            status_code=403,
            detail={"code": denial, "message": message_for(denial), "retryable": False},
        )
    quantity = payload.quantity
    if payload.side == "sell" and quantity is None:
        try:
            quantity = await service.exit_quantity(payload.chain, payload.token_address)
        except live_execution.LiveExecutionRefused as exc:
            raise _live_refusal(exc) from None
    intent = Intent(
        side=payload.side,
        amount_usd=payload.amount_usd or Decimal(0),
        quantity=quantity,
        reduce_only=payload.side == "sell",
        chain=payload.chain,
        token_address=payload.token_address,
        idempotency_key=idempotency_key,
        actor=owner,
    )
    return intent, actor.kind == ACTOR_HUMAN


@router.get("/account", response_model=LiveAccountOut)
def live_account(
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
) -> LiveAccountOut:
    """The live book alone. It stays readable after a return to paper."""
    principal = getattr(request.state, "principal", None)
    owner = _principal(request)
    if not getattr(principal, "legacy", False) and owner != settings.live_signer_owner:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "CUSTODY_OWNER_MISMATCH",
                "message": "this live wallet belongs to someone else",
                "retryable": False,
            },
        )
    now = utcnow()
    if session.scalar(ledger_query(BOOK_LIVE).limit(1)) is None:
        return LiveAccountOut(
            mode="live",
            opened=False,
            as_of=now,
            cash_usd=None,
            equity_usd=None,
            realized_usd=None,
            unrealized_usd=None,
            complete=False,
            positions=[],
        )
    account = paper.account_snapshot(session, book=BOOK_LIVE)
    return LiveAccountOut(
        mode="live",
        opened=True,
        as_of=now,
        cash_usd=account["cash_usd"],
        equity_usd=account["equity_usd"],
        realized_usd=account["realized_usd"],
        unrealized_usd=account["unrealized_usd"],
        complete=account["complete"],
        positions=[PositionOut.model_validate(view) for view in account["positions"]],
    )


@router.post("/quote", response_model=LiveQuoteOut)
async def quote_live_order(
    payload: LiveTradeIn,
    request: Request,
    service: live_execution.LiveExecution = Depends(get_live_execution),
) -> LiveQuoteOut:
    """Price a live trade for the confirm step. Nothing is built, signed or sent."""
    intent, person = await _live_intent(payload, request, service, idempotency_key="preview")
    try:
        quote = await service.preview(intent, person=person)
    except live_execution.LiveExecutionRefused as exc:
        raise _live_refusal(exc) from None
    return LiveQuoteOut(
        side=quote.side,
        amount_in=format(quote.amount_in, "f"),
        amount_out=format(quote.amount_out, "f"),
        min_amount_out=format(quote.min_amount_out, "f"),
        price_usd=format(quote.price_usd, "f"),
        network_fee_usd=None
        if quote.network_fee_usd is None
        else format(quote.network_fee_usd, "f"),
        max_priority_fee_lamports=quote.max_priority_fee_lamports,
        confirm_token=quote.confirm_token,
        expires_at=quote.expires_at.isoformat(),
        warnings=[RiskReasonOut.model_validate(item.to_dict()) for item in quote.warnings],
    )


@router.post("/orders", response_model=LiveExecutionOut)
async def place_live_order(
    payload: LiveOrderIn,
    request: Request,
    session: Session = Depends(get_session),
    service: live_execution.LiveExecution = Depends(get_live_execution),
) -> LiveExecutionOut:
    """Send one confirmed order. The answer is what the ledger and the outbox prove."""
    _require_pin(session, request, _principal(request))
    intent, person = await _live_intent(
        payload, request, service, idempotency_key=payload.idempotency_key
    )
    try:
        result = await service.place_confirmed(
            intent, confirm_token=payload.confirm_token, person=person
        )
    except live_execution.LiveExecutionRefused as exc:
        raise _live_refusal(exc) from None
    status = await service.status(f"order:{intent.key}", intent.actor or "")
    refused = status.status == "unknown"
    return LiveExecutionOut(
        order_id=status.order_id,
        mode="live",
        status="refused" if refused else status.status,
        transaction_hash=status.transaction_hash,
        reason=status.reason or (None if status.status == "filled" else result.reason),
    )


@router.get("/executions/{order_id}", response_model=LiveExecutionOut)
async def live_execution_status(
    order_id: str,
    request: Request,
    service: live_execution.LiveExecution = Depends(get_live_execution),
) -> LiveExecutionOut:
    """One order's state after any restart; an id this principal does not own is unknown."""
    status = await service.status(order_id, _principal(request))
    return LiveExecutionOut(
        order_id=status.order_id,
        mode="live",
        status=status.status,
        transaction_hash=status.transaction_hash,
        reason=status.reason,
    )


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
