# SPDX-License-Identifier: AGPL-3.0-or-later
"""Paper account and order routes."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from contextlib import suppress
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from ezchain_adapters import AdapterError, DexScreenerClient, QuoteRouter, get_chain
from ezchain_core import OrderRequest, TakeProfitTarget
from ezchain_core.reason_codes import message_for
from ezchain_core.trade_policy import PolicyError, size_amount_usd

from ..actor import ACTOR_UNKNOWN, from_principal
from ..config import Settings, get_settings
from ..deps import (
    get_dexscreener,
    get_order_scheduler,
    get_quote_router,
    get_session,
    get_session_factory,
)
from ..errors import adapter_http_error
from ..models import OrderApprovalRow, PaperFillRow, PaperOrderRow
from ..offload import on_worker
from ..schemas import (
    ActorOut,
    FillOut,
    FundingOut,
    OrderOut,
    PaperAccountOut,
    PaperOrderIn,
    PaperWalletOut,
    PolicyOut,
    PositionOut,
    ReconciliationOut,
    RiskReasonOut,
)
from ..services import approvals, device_pairing, key_scope, paper, reconciliation, trade_policy

router = APIRouter(prefix="/api/v1/paper", tags=["paper"])


def _dt(value: object) -> str:
    if isinstance(value, datetime):
        return (
            value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)
        ).isoformat()
    return str(value)


def _actor(row: PaperOrderRow) -> ActorOut:
    """The persisted actor, read as unknown when the row predates the columns."""
    return ActorOut(kind=row.actor_kind or ACTOR_UNKNOWN, id=row.actor_id)


def _order(row: PaperOrderRow, approval: OrderApprovalRow | None = None) -> OrderOut:
    return OrderOut(
        id=row.id,
        chain=row.chain,
        token_address=row.token_address,
        side=row.side,
        amount_usd=str(row.amount_usd),
        status=row.status,
        reason=row.reason,
        reasons=[
            RiskReasonOut(
                code=item["code"],
                message=item["message"],
                detail=item.get("detail"),
            )
            for item in (row.reasons or [])
        ]
        if row.reasons is not None
        else (
            [
                RiskReasonOut(
                    code=row.reason,
                    message=message_for(row.reason),
                    detail=None,
                )
            ]
            if row.reason is not None
            else []
        ),
        funding=FundingOut.model_validate(row.funding_json) if row.funding_json else None,
        policy=PolicyOut.model_validate(row.policy_json) if row.policy_json else None,
        quote_kind=row.quote_kind,
        actor=_actor(row),
        approval_id=None if approval is None else approval.id,
        approval_status=None if approval is None else approvals.effective_status(approval),
        created_at=_dt(row.created_at),
        filled_at=None if row.filled_at is None else _dt(row.filled_at),
    )


def _fill(row: PaperFillRow) -> FillOut:
    return FillOut(
        id=row.id,
        order_id=row.order_id,
        chain=row.chain,
        token_address=row.token_address,
        side=row.side,
        quantity=str(row.quantity),
        price_usd=str(row.price_usd),
        notional_usd=str(row.notional_usd),
        fee_usd=str(row.fee_usd),
        quote_kind=row.quote_kind,
        created_at=_dt(row.created_at),
    )


@router.get("/account", response_model=PaperAccountOut)
async def account(session: Session = Depends(get_session)) -> PaperAccountOut:
    """The paper account as a pure ledger projection.

    Read-only by construction: genesis and the wallet declarations are bootstrapped at
    boot and on order placement, so this route never creates a row. A missing wallet is
    reported as missing (its cash appears in the unallocated bucket) instead of being
    healed by the read that is supposed to expose it.
    """
    return PaperAccountOut.model_validate(await on_worker(paper.account_snapshot, session))


@router.get("/wallets", response_model=list[PaperWalletOut])
async def wallets(session: Session = Depends(get_session)) -> list[PaperWalletOut]:
    """Every paper wallet with the cash the ledger has settled to it.

    Read-only: the declared wallets are seeded at boot and on order placement, and a
    wallet is a view over the journal whose balance does not exist as a stored number.
    The route never writes, so a read cannot change what the next read sees. Cash whose
    attributed wallet row is gone is reported in a final ``unallocated`` row with a null
    id, so the rows always add up to the account's cash instead of dropping it.
    """
    rows = await on_worker(paper.wallets, session)
    return [PaperWalletOut.model_validate(row) for row in rows]


@router.get("/positions", response_model=list[PositionOut])
async def positions(
    session: Session = Depends(get_session), settings: Settings = Depends(get_settings)
) -> list[PositionOut]:
    rows = await on_worker(paper.positions, session, max_age_seconds=settings.max_mark_age_seconds)
    return [PositionOut.model_validate(row) for row in rows]


@router.get("/orders", response_model=list[OrderOut])
async def order_history(
    limit: int = Query(default=50, ge=1, le=200),
    # Bounded so a paging client cannot ask the database to skip an unbounded number
    # of rows; the oldest page is reachable well inside this ceiling.
    offset: int = Query(default=0, ge=0, le=10000),
    session: Session = Depends(get_session),
) -> list[OrderOut]:
    """Newest-first orders. ``offset`` pages past the newest ``limit`` rows."""
    rows = await on_worker(paper.orders, session, limit, offset)
    pending = await on_worker(approvals.by_orders, session, [row.id for row in rows])
    return [_order(row, pending.get(row.id)) for row in rows]


@router.get("/fills", response_model=list[FillOut])
async def fill_history(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0, le=10000),
    session: Session = Depends(get_session),
) -> list[FillOut]:
    """Newest-first fills. ``offset`` pages past the newest ``limit`` rows."""
    rows = await on_worker(paper.fills, session, limit, offset)
    return [_fill(row) for row in rows]


@router.get("/reconciliation", response_model=ReconciliationOut)
async def reconciliation_report(session: Session = Depends(get_session)) -> ReconciliationOut:
    """Read-only proof that the journal, fills and orders agree."""
    report = await on_worker(reconciliation.reconciliation, session)
    return ReconciliationOut.model_validate(report)


@router.post("/orders", response_model=OrderOut, status_code=201)
async def create_order(
    payload: PaperOrderIn,
    request: Request,
    response: Response,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    dexscreener: DexScreenerClient = Depends(get_dexscreener),
    quotes: QuoteRouter = Depends(get_quote_router),
    new_session: Callable[[], Session] = Depends(get_session_factory),
    schedule: Callable[[Coroutine[Any, Any, None]], object] = Depends(get_order_scheduler),
) -> OrderOut:
    if get_chain(payload.chain) is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "CHAIN_NOT_FOUND", "message": f"unknown chain {payload.chain}"},
        )
    # The actor is the authenticated caller, resolved here and never taken from the body.
    # ``PaperOrderIn`` refuses the field outright, so a client cannot supply one; a request
    # with no principal (the development fallback, or a loopback read-only process) is
    # attributed to ``unknown`` rather than to a guess.
    actor = from_principal(getattr(request.state, "principal", None))
    # A device confined to named resources may not open a new order: the request names no
    # order yet, so there is nothing its binding could cover.
    try:
        device_pairing.require_bound(getattr(request.state, "principal", None))
    except device_pairing.DeviceError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, "retryable": False},
        ) from exc
    if settings.execution_mode != "paper":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "GATE_NOT_MET",
                "message": "this server is not in paper mode; use the live order route",
                "retryable": False,
            },
        )
    amount_usd = payload.amount_usd
    # An exit that already carries its size (a token quantity, a percent or initials of
    # the position, or the whole position as reduce-only) does not need entry sizing:
    # the service derives it from the held position. Resolving a profile here would let
    # an unknown equity refuse a reduce-only exit before it is ever read.
    server_sized_sell = payload.side == "sell" and (
        payload.quantity is not None
        or payload.sell_percent is not None
        or payload.sell_initials
        or payload.reduce_only
    )
    if amount_usd is None and not server_sized_sell:
        # The caller left sizing to the server: a share of equity, a risk budget against
        # the stop, or the profile's own resolver. Read equity from the account the gate
        # prices against, and never invent a smaller ticket than the mode asks for.
        requested = payload.risk_profile or payload.trade_risk_profile or payload.profile
        try:
            profile_name = await on_worker(
                paper.resolve_profile_name,
                session,
                strategy_id=None,
                requested=requested,
                side=payload.side,
                settings=settings,
            )
            # The account read needs the genesis journal to have a cash balance to price.
            # place_order ensures it too; doing it here means the sizing read sees the same
            # starting equity the fill will.
            await on_worker(paper.ensure_genesis, session, settings.paper_starting_cash_usd)
            account = await on_worker(paper.account_snapshot, session)
            raw_equity = account.get("equity_usd")
            equity = None if raw_equity is None else Decimal(str(raw_equity))
            if payload.equity_pct is not None:
                amount_usd = size_amount_usd("equity_pct", payload.equity_pct, equity)
            elif payload.risk_usd is not None:
                amount_usd = size_amount_usd(
                    "risk",
                    payload.risk_usd,
                    equity,
                    stop_loss_pct=payload.stop_loss_pct,
                )
            else:
                resolved = trade_policy.resolve_size(profile_name, equity, settings)
                amount_usd = resolved.amount_usd
        except (PolicyError, ValueError) as exc:
            code = exc.code if isinstance(exc, PolicyError) else str(exc)
            message = exc.message if isinstance(exc, PolicyError) else "unknown profile"
            raise HTTPException(
                status_code=422,
                detail={"code": code, "message": message, "retryable": False},
            ) from exc
    # The key's own bounds, checked before the order is placed: a key confined to one
    # strategy or token cannot name another, and its ceiling holds even when the
    # deployment's caps are higher. A sell returns cash, so the ceiling bounds a buy.
    denial = key_scope.check(
        getattr(request.state, "principal", None),
        chain=payload.chain,
        token_address=payload.token_address,
        notional_usd=amount_usd if payload.side == "buy" else None,
    )
    if denial is not None:
        raise HTTPException(
            status_code=403,
            detail={"code": denial, "message": message_for(denial), "retryable": False},
        )
    # The access log's money-path context: the intent's identity is the client's
    # idempotency key, so a refusal can be traced even before an order row exists. The
    # persisted order id is set below, after the one write path returns.
    request.state.intent_id = payload.idempotency_key
    order_request = OrderRequest(
        chain=payload.chain,
        token_address=payload.token_address,
        side=payload.side,
        amount_usd=amount_usd if amount_usd is not None else Decimal("0"),
        idempotency_key=payload.idempotency_key,
        quantity=payload.quantity,
        reduce_only=payload.reduce_only,
        sell_percent=payload.sell_percent,
        sell_initials=payload.sell_initials,
        stop_loss_pct=payload.stop_loss_pct,
        take_profit_pct=payload.take_profit_pct,
        take_profit_levels=tuple(
            TakeProfitTarget(gain_pct=level.gain_pct, fraction=level.fraction)
            for level in payload.take_profit_levels
        ),
        trailing_pct=payload.trailing_pct,
        limit_price=payload.limit_price,
        risk_profile=payload.risk_profile or payload.trade_risk_profile or payload.profile,
    )
    try:
        # The key is claimed and committed as a pending order before the venue is
        # touched. That row is what a client polls when the budget expires, and what a
        # retry with the same key resumes, so the venue's latency can never produce a
        # second order.
        pending, created = await on_worker(paper.claim_pending, session, order_request, actor)
    except paper.IdempotencyConflict as exc:
        raise HTTPException(
            status_code=409,
            detail={"code": "IDEMPOTENCY_CONFLICT", "message": str(exc)},
        ) from exc
    response.status_code = 201 if created else 200
    if pending.status == "pending":
        try:
            task = asyncio.create_task(
                paper.place_order(
                    session,
                    order_request,
                    settings,
                    dexscreener,
                    quotes,
                    actor=actor,
                    resume_order=pending,
                )
            )
            done, _ = await asyncio.wait({task}, timeout=settings.order_response_budget_seconds)
        except AdapterError as exc:
            raise adapter_http_error(exc) from exc
        if task in done:
            try:
                row = task.result()
            except AdapterError as exc:
                raise adapter_http_error(exc) from exc
        else:
            # Out of budget. The venue may still answer; keep the pending row, name the
            # timeout, and hand the completion to the server so polling reaches a final
            # state even if the client never retries.
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task
            await on_worker(session.rollback)
            stored = await on_worker(paper.mark_quote_timeout, session, pending.id)
            if stored is None:  # pragma: no cover - the row was just read back
                raise HTTPException(
                    status_code=500,
                    detail={"code": "ORDER_LOST", "message": "pending order disappeared"},
                )
            row = stored
            # A fill already being written when the budget ran out finishes before the
            # cancellation lands. Its outcome is final, so there is nothing to complete.
            if row.status == "pending":
                schedule(
                    paper.complete_pending(
                        new_session,
                        pending.id,
                        order_request,
                        settings,
                        dexscreener,
                        quotes,
                        actor,
                    )
                )
                response.status_code = 202
    else:
        row = pending
    request.state.order_id = row.id
    request.state.strategy_id = row.strategy_id
    return _order(row, await on_worker(approvals.by_order, session, row.id))


@router.post("/orders/{order_id}/cancel", response_model=OrderOut)
async def cancel_order(order_id: str, session: Session = Depends(get_session)) -> OrderOut:
    """Cancel a resting limit order. A final or in-flight order is left alone."""
    try:
        row = await on_worker(paper.cancel_open_order, session, order_id)
    except paper.OrderNotFound as exc:
        raise HTTPException(
            status_code=404, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    except paper.OrderNotCancellable as exc:
        raise HTTPException(
            status_code=409, detail={"code": exc.code, "message": str(exc)}
        ) from exc
    return _order(row, await on_worker(approvals.by_order, session, row.id))


@router.post("/orders/{order_id}/match", response_model=OrderOut)
async def match_order(
    order_id: str,
    request: Request,
    session: Session = Depends(get_session),
    settings: Settings = Depends(get_settings),
    dexscreener: DexScreenerClient = Depends(get_dexscreener),
    quotes: QuoteRouter = Depends(get_quote_router),
) -> OrderOut:
    """Evaluate one resting limit order against the current market.

    The paper venue has no matching engine of its own, so the caller that owns the
    open order (the ticket, the open-orders table, a scheduler) asks for one pass.
    The fill itself still runs through the one write path, never here.
    """
    actor = from_principal(getattr(request.state, "principal", None))
    rows = await paper.match_open_orders(
        session, settings, dexscreener, quotes, actor=actor, order_id=order_id
    )
    if not rows:
        raise HTTPException(
            status_code=404,
            detail={"code": "ORDER_NOT_FOUND", "message": "no open order with that id"},
        )
    row = rows[0]
    return _order(row, await on_worker(approvals.by_order, session, row.id))
