# SPDX-License-Identifier: AGPL-3.0-or-later
"""The arming gate: a strategy orders only inside the person's approved limits.

A strategy is schedulable only while a :class:`~ezchain_core.models.StrategyArmingRow`
covers the exact strategy (parameter hash and template version). The gate then enforces
the four limits the person set - notional cap, maximum open positions, daily realized
loss and the approval mode - before an order leaves the engine. An exit is never blocked
by an entry limit: a sell is bounded by the position it closes.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ezchain_core.ledger import (
    LedgerEntry,
    book_for_mode,
    position_account,
    realized_account,
    replay_position,
)
from ezchain_core.models import LedgerEntryRow, StrategyArmingRow, StrategyRow
from ezchain_core.strategy import approval_identity

ACTOR_STRATEGY = "strategy"


@dataclass(frozen=True)
class ArmingBlock:
    """Why the gate refused an order, with the numbers that decided it."""

    reason: str
    inputs: dict[str, object] = field(default_factory=dict)


def _entries(session: Session, account: str, book: str) -> tuple[LedgerEntry, ...]:
    rows = session.scalars(
        select(LedgerEntryRow)
        .where(LedgerEntryRow.account == account, LedgerEntryRow.book == book)
        .order_by(LedgerEntryRow.seq)
    ).all()
    return tuple(
        LedgerEntry(
            account=row.account,
            asset=row.asset,
            amount=Decimal(str(row.amount)),
            usd_value=Decimal(str(row.usd_value)),
            kind=row.kind,
        )
        for row in rows
    )


def open_positions(session: Session, strategy_id: str, *, mode: str = "paper") -> int:
    """How many position accounts this strategy currently holds a quantity in."""
    book = book_for_mode(mode)
    accounts = session.scalars(
        select(LedgerEntryRow.account)
        .where(
            LedgerEntryRow.book == book,
            LedgerEntryRow.actor_kind == ACTOR_STRATEGY,
            LedgerEntryRow.actor_id == strategy_id,
            # The core owns the account format; a wildcard pair keeps this in step with it.
            LedgerEntryRow.account.like(position_account("%", "%")),
        )
        .distinct()
    ).all()
    count = 0
    for account in accounts:
        quantity, _cost = replay_position(_entries(session, account, book))
        if quantity > 0:
            count += 1
    return count


def realized_pnl_today(
    session: Session, strategy_id: str, now: datetime, *, mode: str = "paper"
) -> Decimal:
    """This strategy's realized PnL since 00:00 UTC, from the ledger's own PnL account."""
    day_start = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    values = session.scalars(
        select(LedgerEntryRow.usd_value).where(
            LedgerEntryRow.book == book_for_mode(mode),
            LedgerEntryRow.actor_kind == ACTOR_STRATEGY,
            LedgerEntryRow.actor_id == strategy_id,
            LedgerEntryRow.account == realized_account(),
            LedgerEntryRow.created_at >= day_start,
        )
    ).all()
    return -sum((Decimal(str(value)) for value in values), Decimal(0))


def arming_block(
    session: Session,
    strategy: StrategyRow,
    *,
    action: str,
    amount_usd: Decimal,
    position_cost_usd: Decimal,
    now: datetime | None = None,
    mode: str = "paper",
) -> ArmingBlock | None:
    """The refusal for this order, or ``None`` when the arming covers it."""
    moment = now or datetime.now(UTC)
    if action != "buy":
        # A sell closes risk: no arming limit, no stale approval and no confirm hold may
        # trap a position. The order gate still bounds it by the held quantity.
        return None
    arming = session.get(StrategyArmingRow, strategy.id)
    if arming is None:
        return ArmingBlock("ARMING_REQUIRED")
    graph_hash, template_version = approval_identity(
        strategy.kind, strategy.params or {}, strategy.plugin_version
    )
    if (graph_hash, template_version) != (arming.graph_hash, arming.template_version):
        return ArmingBlock(
            "ARMING_STALE",
            {
                "approved_graph_hash": arming.graph_hash,
                "current_graph_hash": graph_hash,
                "approved_template_version": arming.template_version,
                "current_template_version": template_version,
            },
        )
    if arming.approval_mode != "auto":
        # A confirm hold would create no order-approval row, so no person could ever
        # resolve it. Arming refuses the mode; a stored row that still carries it is
        # named here instead of reported as pending.
        return ArmingBlock("APPROVAL_MODE_UNSUPPORTED", {"approval_mode": arming.approval_mode})
    realized = realized_pnl_today(session, strategy.id, moment, mode=mode)
    if realized <= -arming.daily_loss_limit_usd:
        return ArmingBlock(
            "DAILY_LOSS_LIMIT",
            {
                "daily_realized_pnl_usd": str(realized),
                "limit_usd": str(arming.daily_loss_limit_usd),
            },
        )
    held = open_positions(session, strategy.id, mode=mode)
    if held >= arming.max_positions:
        return ArmingBlock(
            "MAX_OPEN_POSITIONS",
            {"open_positions": held, "limit": arming.max_positions},
        )
    notional = position_cost_usd + amount_usd
    if notional > arming.notional_cap_usd:
        return ArmingBlock(
            "POSITION_LIMIT",
            {"notional_usd": str(notional), "limit_usd": str(arming.notional_cap_usd)},
        )
    return None


__all__ = ["ArmingBlock", "arming_block", "open_positions", "realized_pnl_today"]
