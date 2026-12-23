# SPDX-License-Identifier: AGPL-3.0-or-later
"""Engine evaluation for protection arms on scheduler ticks.

Pure decisions live in ``ezchain_core.protection``; this module adds the side
effects: one market read, one ledger replay, one OrderExecutor intent on a
trigger. The intent carries no strategy attribution, so it shares the single
paper execution path with manual orders (CONTRACT I2) and the ledger journals
the close exactly like any other fill. Unknown or stale marks fail closed
without an order; a missing market read never expires or cancels an arm.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol, cast, runtime_checkable

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

from ezchain_api.models import LedgerEntryRow, ProtectionArmRow
from ezchain_api.offload import on_worker
from ezchain_api.services import protection as protection_service
from ezchain_core.ledger import (
    LedgerEntry,
    book_for_mode,
    position_account,
    replay_position,
)
from ezchain_core.protection import (
    ArmKind,
    ArmStatus,
    ProfileDecision,
    ProtectionArm,
    ProtectionProfile,
    ProtectionValidationError,
    evaluate,
    evaluate_arm,
    validate_arm,
)
from ezchain_core.types import OrderRequest, TokenSnapshot, utcnow

from .scheduler import OrderRejected

logger = logging.getLogger(__name__)


@runtime_checkable
class TokenSource(Protocol):
    """The only market-data call the protection runner needs."""

    async def get_token(
        self, chain: str, address: str, *, max_age_seconds: float | None = None
    ) -> TokenSnapshot: ...


@runtime_checkable
class OrderExecutor(Protocol):
    """The paper order service port; see scheduler.OrderExecutor."""

    async def place_order(self, request: OrderRequest) -> str: ...


@runtime_checkable
class SettledExits(Protocol):
    """An executor that can say whether an exit's order already filled.

    A sent exit can settle after its caller stopped waiting, or just before a crash. The arm
    then still reads as armed, although the order that spends its key is done.
    """

    async def settled_exit(self, idempotency_key: str) -> str | None: ...


@dataclass(frozen=True)
class ProtectionResult:
    arm_id: str
    action: str
    reason: str
    sell_fraction: Decimal
    level_index: int | None
    order_id: str | None
    arm_status: str
    peak_usd: Decimal | None


@dataclass(frozen=True)
class ProfilePaperEvaluation:
    """What the read-only paper seam observed and decided for a whole profile."""

    profile_id: str
    decision: ProfileDecision
    mark_usd: Decimal
    entry_usd: Decimal
    peak_usd: Decimal | None
    quantity: Decimal


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


def _stamp(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value


_ARM_WRITE_RETRIES = 5


def _conditional_arm_write(
    session: Session,
    row: ProtectionArmRow,
    values_for: Callable[[ProtectionArmRow], dict[str, Any] | None],
    *,
    now: datetime,
    require_armed: bool = True,
) -> bool:
    """Compare-and-swap one arm transition against the version this session read.

    ``row`` is loaded before an awaited market fetch. An API writer can commit
    in that gap, so an absolute ``row.version`` assignment would write the old
    version back and silently drop the API edit. The statement matches on the
    loaded version and increments in the database; when another writer won,
    this session reloads and recomputes from the winner's row. Returns false
    when the arm is no longer editable or every retry lost.
    """
    for _ in range(_ARM_WRITE_RETRIES):
        if require_armed and row.status != "armed":
            return False
        values = values_for(row)
        if values is None:
            return False
        statement = (
            update(ProtectionArmRow)
            .where(
                ProtectionArmRow.id == row.id,
                ProtectionArmRow.version == int(row.version or 1),
            )
            .values(version=ProtectionArmRow.version + 1, updated_at=_stamp(now), **values)
        )
        if require_armed:
            statement = statement.where(ProtectionArmRow.status == "armed")
        result = cast(CursorResult[Any], session.execute(statement))
        if result.rowcount == 1:
            session.refresh(row)
            return True
        # The lost statement wrote nothing. Ending the transaction also releases
        # an SQLite read snapshot taken before the winning write, so the reload
        # sees the winner instead of retrying against the stale snapshot.
        session.rollback()
        session.refresh(row)
    return False


def protection_idempotency_key(arm_id: str, level_index: int | None) -> str:
    """Stable per arm and ladder level: a retry after a crash cannot double-fill."""
    suffix = "single" if level_index is None else f"level-{level_index}"
    return f"protection:{arm_id}:{suffix}"


def arm_from_row(row: ProtectionArmRow) -> ProtectionArm:
    """Parse a persisted row through the core validator. Raises on bad params."""
    params = validate_arm(row.kind, row.params or {})
    return ProtectionArm(
        id=row.id,
        chain=row.chain,
        token_address=row.token_address,
        token_symbol=row.token_symbol,
        kind=cast(ArmKind, row.kind),
        status=cast(ArmStatus, row.status),
        params=params,
        peak_usd=Decimal(str(row.peak_usd)) if row.peak_usd is not None else None,
        triggered_level_indexes=tuple(int(v) for v in (row.triggered_levels or [])),
        triggered_at=_aware(row.triggered_at),
        order_id=row.order_id,
        expires_at=_aware(row.expires_at),
        profile_id=row.profile_id,
        created_at=_aware(row.created_at),
        updated_at=_aware(row.updated_at),
    )


def position_state(
    session: Session, chain: str, token_address: str, *, mode: str
) -> tuple[Decimal, Decimal]:
    """(quantity, avg_cost_usd) from the run's book. No mutable scalar.

    The book comes from the run's mode, never a hardcoded paper read.
    """
    rows = session.scalars(
        select(LedgerEntryRow)
        .where(
            LedgerEntryRow.book == book_for_mode(mode),
            LedgerEntryRow.account == position_account(chain, token_address),
        )
        .order_by(LedgerEntryRow.created_at, LedgerEntryRow.id)
    ).all()
    entries = (
        LedgerEntry(
            account=row.account,
            asset=row.asset,
            amount=Decimal(str(row.amount)),
            usd_value=Decimal(str(row.usd_value)),
            kind=row.kind,
        )
        for row in rows
    )
    quantity, cost = replay_position(entries)
    avg = Decimal(0) if quantity == 0 else cost / quantity
    return quantity, avg


async def evaluate_profile_paper(
    session: Session,
    *,
    profile: ProtectionProfile,
    chain: str,
    token_address: str,
    peak_usd: Decimal | None,
    token_source: TokenSource,
    max_mark_age_seconds: float | None = None,
    triggered_target_indexes: tuple[int, ...] = (),
) -> ProfilePaperEvaluation:
    """Read-only paper seam for the whole-profile kernel.

    Reuses the protection pass's one market read and ledger replay, then calls the
    pure kernel. It places no order and writes no arm, event or ledger row; the
    caller can inspect the typed decision before any existing arm path acts on it.
    An unknown/stale mark or an absent position fails closed with a typed refusal.
    """
    snapshot = await token_source.get_token(
        chain, token_address, max_age_seconds=max_mark_age_seconds
    )
    if snapshot.stale:
        raise ProtectionValidationError("MARK_STALE", "mark is stale")
    if snapshot.price_usd is None:
        raise ProtectionValidationError("PROFILE_PRICE_INVALID", "current price is unknown")
    quantity, avg_cost = position_state(session, chain, token_address, mode="paper")
    if quantity <= 0:
        raise ProtectionValidationError("NO_POSITION", "no open position to protect")
    decision = evaluate(
        profile,
        avg_cost,
        peak_usd,
        snapshot.price_usd,
        triggered_target_indexes=triggered_target_indexes,
    )
    return ProfilePaperEvaluation(
        profile_id=profile.id,
        decision=decision,
        mark_usd=snapshot.price_usd,
        entry_usd=avg_cost,
        peak_usd=peak_usd,
        quantity=quantity,
    )


def _move_stops_to_entry(
    session: Session,
    trigger_row: ProtectionArmRow,
    entry_usd: Decimal,
    *,
    mark_usd: Decimal | None,
    now: datetime,
) -> None:
    """Move this profile's armed stops up to entry after the first target (#871).

    A profile that promises "move stop to entry after TP1" must keep that
    promise on armed exits, not only in the pure kernel. The move is written
    into the stop arm's own params (``price_usd`` = entry), so it survives a
    restart and replays from the row plus its audit event. It only ever moves
    a stop up: a stop already at or above entry is left exactly as it is. The
    caller commits: the move and the rung that promises it are one write.
    """
    if trigger_row.profile_id is None or entry_usd <= 0:
        return
    profile = protection_service.profile_by_id(session, trigger_row.profile_id)
    if profile is None or not profile.move_stop_to_entry:
        return
    siblings = list(
        session.scalars(
            select(ProtectionArmRow).where(
                ProtectionArmRow.book == trigger_row.book,
                ProtectionArmRow.chain == trigger_row.chain,
                ProtectionArmRow.token_address == trigger_row.token_address,
                ProtectionArmRow.kind == "stop_loss",
                ProtectionArmRow.status == "armed",
                ProtectionArmRow.profile_id == trigger_row.profile_id,
            )
        ).all()
    )
    for sibling in siblings:
        if sibling.id == trigger_row.id:
            continue
        before = dict(sibling.params or {})

        def moved_values(
            current: ProtectionArmRow, _entry: Decimal = entry_usd
        ) -> dict[str, Any] | None:
            params = dict(current.params or {})
            if params.get("price_usd") is not None:
                threshold = Decimal(str(params["price_usd"]))
            elif params.get("loss_pct") is not None:
                threshold = _entry * (Decimal(1) - Decimal(str(params["loss_pct"])) / Decimal(100))
            else:
                return None
            if threshold >= _entry:
                return None
            new_params = {k: v for k, v in params.items() if k != "loss_pct"}
            new_params["price_usd"] = str(_entry)
            try:
                validate_arm("stop_loss", new_params)
            except ProtectionValidationError:
                return None
            return {"params": new_params}

        if _conditional_arm_write(session, sibling, moved_values, now=now):
            protection_service.record_event(
                session,
                arm_id=sibling.id,
                action="updated",
                reason="STOP_MOVED_TO_ENTRY",
                rule_snapshot={"before": before, "after": dict(sibling.params or {})},
                mark=mark_usd,
                observed_at=now,
                order_id=sibling.order_id,
            )


def _hold(row: ProtectionArmRow, reason: str, peak: Decimal | None) -> ProtectionResult:
    return ProtectionResult(
        arm_id=row.id,
        action="hold",
        reason=reason,
        sell_fraction=Decimal(0),
        level_index=None,
        order_id=None,
        arm_status=row.status,
        peak_usd=peak,
    )


def _write_arm(
    session: Session,
    row: ProtectionArmRow,
    values_for: Callable[[ProtectionArmRow], dict[str, Any] | None],
    *,
    now: datetime,
) -> bool:
    """One arm transition in its own transaction."""
    if not _conditional_arm_write(session, row, values_for, now=now):
        return False
    session.commit()
    session.refresh(row)
    return True


def _expire(
    session: Session, row: ProtectionArmRow, reason: str, *, mark: Decimal | None, now: datetime
) -> bool:
    """Expire the arm and record it together. False when another writer changed the arm."""
    if not _conditional_arm_write(session, row, lambda _: {"status": "expired"}, now=now):
        return False
    protection_service.record_event(
        session,
        arm_id=row.id,
        action="expired",
        reason=reason,
        rule_snapshot=dict(row.params or {}),
        mark=mark,
        observed_at=now,
        order_id=row.order_id,
    )
    session.commit()
    session.refresh(row)
    return True


def _observe(
    session: Session,
    row: ProtectionArmRow,
    *,
    action: str,
    reason: str,
    mark: Decimal | None,
    now: datetime,
    order_id: str | None,
) -> None:
    """Record a hold or a refusal for replay; the arm itself does not change."""
    protection_service.record_event(
        session,
        arm_id=row.id,
        action=action,
        reason=reason,
        rule_snapshot=dict(row.params or {}),
        mark=mark,
        observed_at=now,
        order_id=order_id,
        dedupe=True,
    )
    session.commit()


def _book_trigger(
    session: Session,
    row: ProtectionArmRow,
    values_for: Callable[[ProtectionArmRow], dict[str, Any] | None],
    *,
    reason: str,
    mark: Decimal | None,
    now: datetime,
    order_id: str,
    entry_usd: Decimal | None,
) -> bool:
    """Advance the arm, record the trigger and move sibling stops in one transaction.

    ``entry_usd`` is set for the profile's first target only. The trigger that promises the
    break-even move and the move itself land together: committing the trigger first left a
    crash window in which the arm had advanced and the stop stayed below entry, with
    nothing left to replay it.
    """
    if not _conditional_arm_write(session, row, values_for, now=now):
        return False
    protection_service.record_event(
        session,
        arm_id=row.id,
        action="triggered",
        reason=reason,
        rule_snapshot=dict(row.params or {}),
        mark=mark,
        observed_at=now,
        order_id=order_id,
    )
    if entry_usd is not None:
        _move_stops_to_entry(session, row, entry_usd, mark_usd=mark, now=now)
    session.commit()
    session.refresh(row)
    return True


async def evaluate_arm_row(
    session: Session,
    row: ProtectionArmRow,
    token_source: TokenSource,
    order_executor: OrderExecutor,
    *,
    now: datetime | None = None,
    max_mark_age_seconds: float | None = None,
    mode: str = "paper",
) -> ProtectionResult:
    """Evaluate one arm once. One failing arm never raises to the scheduler pass.

    Every write runs on a worker, one transaction per call: a stop waiting for the
    database's write lock must not stop the process answering anything else.
    """
    now = now or utcnow()
    if row.book != book_for_mode(mode):
        # A caller bug, never a market state: selling from the wrong account must not run.
        raise ValueError(f"a {row.book} exit cannot be evaluated by a {mode} run")
    if row.status != "armed":
        return _hold(row, "NOT_ARMED", row.peak_usd)
    if row.expires_at is not None and now >= _aware(row.expires_at):  # type: ignore[operator]
        if not await on_worker(_expire, session, row, "EXPIRED", mark=None, now=now):
            return _hold(row, "ARM_CHANGED", row.peak_usd)
        return _hold(row, "EXPIRED", row.peak_usd)

    try:
        arm = arm_from_row(row)
    except ProtectionValidationError:
        await on_worker(
            _observe,
            session,
            row,
            action="held",
            reason="INVALID_ARM",
            mark=None,
            now=now,
            order_id=None,
        )
        return _hold(row, "INVALID_ARM", row.peak_usd)

    try:
        snapshot = await token_source.get_token(
            row.chain, row.token_address, max_age_seconds=max_mark_age_seconds
        )
    except Exception:  # fail closed: no mark, no order, arm stays armed
        logger.warning("protection arm %s market data unavailable", row.id)
        await on_worker(
            _observe,
            session,
            row,
            action="held",
            reason="MARKET_DATA_UNAVAILABLE",
            mark=None,
            now=now,
            order_id=None,
        )
        return _hold(row, "MARKET_DATA_UNAVAILABLE", row.peak_usd)

    quantity, avg_cost = position_state(session, row.chain, row.token_address, mode=mode)
    # An exit that filled after nobody was waiting is recorded before anything is decided.
    # Left armed, its spent key would later answer for a position it never sold.
    if isinstance(order_executor, SettledExits):
        for level in _open_levels(row, arm):
            settled = await order_executor.settled_exit(protection_idempotency_key(row.id, level))
            if settled is not None:
                return await _finish(
                    session,
                    row,
                    arm,
                    level_index=level,
                    reason=_TRIGGER_REASONS[row.kind] if level is None else "TAKE_PROFIT_LEVEL",
                    sell_fraction=_sell_fraction(arm, level),
                    peak_usd=row.peak_usd,
                    mark=snapshot.price_usd,
                    now=now,
                    order_id=settled,
                    avg_cost=avg_cost,
                )
    evaluation = evaluate_arm(
        arm,
        price_usd=snapshot.price_usd,
        position_quantity=quantity,
        position_avg_cost_usd=avg_cost,
        stale=snapshot.stale,
        now=now,
    )

    # Persist trailing peaks even on a hold: the peak is persisted input for replay.
    def peak_values(current: ProtectionArmRow) -> dict[str, Any] | None:
        if evaluation.peak_usd is None:
            return None
        current_peak = Decimal(str(current.peak_usd)) if current.peak_usd is not None else None
        if current_peak is not None and current_peak >= evaluation.peak_usd:
            return None
        return {"peak_usd": evaluation.peak_usd}

    if evaluation.peak_usd != (Decimal(str(row.peak_usd)) if row.peak_usd is not None else None):
        await on_worker(_write_arm, session, row, peak_values, now=now)

    if evaluation.action == "hold":
        mark = snapshot.price_usd
        if evaluation.reason == "EXPIRED":
            if not await on_worker(_expire, session, row, evaluation.reason, mark=mark, now=now):
                return _hold(row, "ARM_CHANGED", row.peak_usd)
            return _hold(row, evaluation.reason, evaluation.peak_usd)
        # Record a held observation (including fail-closed holds) for replay.
        await on_worker(
            _observe,
            session,
            row,
            action="held",
            reason=evaluation.reason,
            mark=mark,
            now=now,
            order_id=None,
        )
        return _hold(row, evaluation.reason, evaluation.peak_usd)

    price = snapshot.price_usd
    assert price is not None and quantity > 0
    amount = quantity * price * evaluation.sell_fraction
    request = OrderRequest(
        chain=row.chain,
        token_address=row.token_address,
        side="sell",
        amount_usd=amount,
        idempotency_key=protection_idempotency_key(row.id, evaluation.level_index),
        # The arm knows the position, so it sells an exact token quantity rather than a
        # USD notional divided by a mark that may move between evaluation and order.
        quantity=quantity * evaluation.sell_fraction,
        # A protection exit reduces an existing position; entry-only risk gates must not
        # be able to veto it after the arm has decided to fire.
        reduce_only=True,
    )
    try:
        order_id = await order_executor.place_order(request)
    except OrderRejected as exc:
        # The order service persisted a typed rejection: keep its real reason
        # (for example a risk-limit code) instead of collapsing it to a generic
        # execution failure.
        logger.warning("protection arm %s order %s rejected: %s", row.id, exc.order_id, exc.reason)
        reason = exc.reason or exc.code
        await on_worker(
            _observe,
            session,
            row,
            action="rejected",
            reason=reason,
            mark=snapshot.price_usd,
            now=now,
            order_id=exc.order_id,
        )
        return _hold(row, reason, evaluation.peak_usd)
    except Exception:  # fail closed: retry next tick, keep the arm armed
        logger.warning("protection arm %s order failed; staying armed", row.id)
        await on_worker(
            _observe,
            session,
            row,
            action="rejected",
            reason="ORDER_FAILED",
            mark=snapshot.price_usd,
            now=now,
            order_id=None,
        )
        return _hold(row, "ORDER_FAILED", evaluation.peak_usd)

    return await _finish(
        session,
        row,
        arm,
        level_index=evaluation.level_index,
        reason=evaluation.reason,
        sell_fraction=evaluation.sell_fraction,
        peak_usd=evaluation.peak_usd,
        mark=price,
        now=now,
        order_id=order_id,
        avg_cost=avg_cost,
    )


_TRIGGER_REASONS = {
    "stop_loss": "STOP_LOSS",
    "take_profit": "TAKE_PROFIT",
    "trailing_stop": "TRAILING_STOP",
}


def _open_levels(row: ProtectionArmRow, arm: ProtectionArm) -> list[int | None]:
    """The exits this arm can still send: each untriggered level, or the single one."""
    if not arm.params.levels:
        return [None]
    done = set(row.triggered_levels or [])
    return [index for index in range(len(arm.params.levels)) if index not in done]


def _sell_fraction(arm: ProtectionArm, level_index: int | None) -> Decimal:
    if level_index is None:
        return arm.params.sell_fraction
    return arm.params.levels[level_index].fraction


async def _finish(
    session: Session,
    row: ProtectionArmRow,
    arm: ProtectionArm,
    *,
    level_index: int | None,
    reason: str,
    sell_fraction: Decimal,
    peak_usd: Decimal | None,
    mark: Decimal | None,
    now: datetime,
    order_id: str,
    avg_cost: Decimal,
) -> ProtectionResult:
    """Record a filled exit on its arm: one level of a ladder, or the whole arm."""

    def values(current: ProtectionArmRow) -> dict[str, Any]:
        fired: dict[str, Any] = {
            "status": "triggered",
            "triggered_at": _stamp(now),
            "order_id": order_id,
        }
        if level_index is None:
            return fired
        triggered = list(current.triggered_levels or [])
        if level_index not in triggered:
            triggered.append(level_index)
        return {
            "triggered_levels": triggered,
            **(fired if len(triggered) >= len(arm.params.levels) else {}),
        }

    # A single-percent take-profit is the profile's first (only) target, so it carries the
    # same move-to-entry promise as a ladder's rung 0.
    first_target = level_index == 0 or (level_index is None and row.kind == "take_profit")
    if not await on_worker(
        _book_trigger,
        session,
        row,
        values,
        reason=reason,
        mark=mark,
        now=now,
        order_id=order_id,
        entry_usd=avg_cost if first_target else None,
    ):
        return _hold(row, "ARM_CHANGED", peak_usd)
    return ProtectionResult(
        arm_id=row.id,
        action="trigger",
        reason=reason,
        sell_fraction=sell_fraction,
        level_index=level_index,
        order_id=order_id,
        arm_status=row.status,
        peak_usd=peak_usd,
    )


async def evaluate_all_arms(
    session_factory: Callable[[], Session],
    token_source: TokenSource,
    order_executor: OrderExecutor,
    *,
    now: datetime | None = None,
    max_mark_age_seconds: float | None = None,
    mode: str = "paper",
) -> list[ProtectionResult]:
    """One pass over armed arms. One buckled arm never stops the rest."""
    # An armed switch refuses new entries, never a reduce-only exit: the order service
    # enforces the buy-only gate and an arm can only sell a held position (ADR-0034).
    moment = now or utcnow()
    with session_factory() as session:
        arm_ids = list(
            session.scalars(
                select(ProtectionArmRow.id)
                .where(
                    ProtectionArmRow.status == "armed",
                    # Only this run's own account: a paper exit left armed never sells a
                    # live position, and it is still there when paper runs again.
                    ProtectionArmRow.book == book_for_mode(mode),
                )
                .order_by(ProtectionArmRow.created_at)
            ).all()
        )
    results: list[ProtectionResult] = []
    for arm_id in arm_ids:
        with session_factory() as session:
            row = session.get(ProtectionArmRow, arm_id)
            if row is None or row.status != "armed":
                continue
            try:
                results.append(
                    await evaluate_arm_row(
                        session,
                        row,
                        token_source,
                        order_executor,
                        now=moment,
                        max_mark_age_seconds=max_mark_age_seconds,
                        mode=mode,
                    )
                )
            except Exception:
                logger.exception("protection arm %s evaluation crashed", arm_id)
                results.append(
                    ProtectionResult(
                        arm_id=arm_id,
                        action="hold",
                        reason="EVALUATION_FAILED",
                        sell_fraction=Decimal(0),
                        level_index=None,
                        order_id=None,
                        arm_status="armed",
                        peak_usd=None,
                    )
                )
    return results
