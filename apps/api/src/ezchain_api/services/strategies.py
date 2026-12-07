# SPDX-License-Identifier: AGPL-3.0-or-later
"""Strategy validation and manual evaluation for the API edge.

The engine owns the decision and the run log; this module only maps a persisted row to the
domain spec and supplies the composition seam for the paper order service.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ezchain_core.strategy import approval_identity, validate_params
from ezchain_core.types import StrategyKind
from ezchain_engine import (
    GraphContextBuilder,
    OrderExecutor,
    PluginContextBuilder,
    PluginHost,
    PluginRegistry,
    RunResult,
    TokenSource,
    evaluate_strategy,
    spec_from_row,
)

from ..actor import OrderActor
from ..models import (
    BacktestRow,
    PaperOrderRow,
    StrategyArmingRow,
    StrategyRow,
    StrategyRunRow,
)
from . import approvals

__all__ = [
    "StrategyArmingError",
    "arm_strategy",
    "delete_strategy",
    "disarm_strategy",
    "run_strategy_once",
    "spec_from_row",
    "validate_strategy_params",
]


class StrategyArmingError(ValueError):
    """A refused arming decision, with the code the API edge answers."""

    status_code = 422

    def __init__(self, code: str, message: str, *, status_code: int = 422) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


def arming_row(session: Session, strategy_id: str) -> StrategyArmingRow | None:
    return session.get(StrategyArmingRow, strategy_id)


def strategy_identity(strategy: StrategyRow) -> tuple[str, str]:
    return approval_identity(strategy.kind, strategy.params or {}, strategy.plugin_version)


def require_current_arming(session: Session, strategy: StrategyRow) -> StrategyArmingRow:
    """The arming that covers this exact strategy, or a typed refusal."""
    row = arming_row(session, strategy.id)
    if row is None:
        raise StrategyArmingError(
            "ARMING_REQUIRED",
            "a strategy runs only after a person arms it",
            status_code=409,
        )
    graph_hash, template_version = strategy_identity(strategy)
    if (graph_hash, template_version) != (row.graph_hash, row.template_version):
        raise StrategyArmingError(
            "ARMING_STALE",
            "the strategy changed since it was armed; arm the exact version again",
            status_code=409,
        )
    return row


def arm_strategy(
    session: Session,
    strategy: StrategyRow,
    payload: Any,
    *,
    person: OrderActor,
    now: datetime | None = None,
) -> StrategyArmingRow:
    """Record a person's arming decision and make the strategy schedulable.

    The approval names the exact strategy: the parameter hash and the template version
    in the request must be the ones this row produces now. It also names its evidence: a
    backtest made from this strategy and a paper-forward window that has already ended
    with at least one fill. Nothing is written unless every check passes.
    """
    approvals.require_person(person)
    if payload.approval_mode != "auto":
        # A confirm hold creates no order-approval row, so nobody could ever resolve
        # it. Refuse the mode now, with a code, instead of holding every run forever.
        raise StrategyArmingError(
            "APPROVAL_MODE_UNSUPPORTED",
            "only approval_mode=auto is available: a run cannot raise an approval yet",
        )
    moment = now or datetime.now(UTC)
    backtest = session.get(BacktestRow, payload.backtest_id)
    if backtest is None or backtest.strategy_id != strategy.id:
        raise StrategyArmingError(
            "BACKTEST_NOT_LINKED", "the named backtest was not made from this strategy"
        )
    started = _aware(payload.paper_forward_started_at)
    ended = _aware(payload.paper_forward_ended_at)
    if ended > _aware(moment):
        raise StrategyArmingError(
            "PAPER_FORWARD_INCOMPLETE", "the paper-forward window has not ended yet"
        )
    fills = int(
        session.scalar(
            select(func.count())
            .select_from(PaperOrderRow)
            .where(
                PaperOrderRow.strategy_id == strategy.id,
                PaperOrderRow.status == "filled",
                PaperOrderRow.filled_at >= started,
                PaperOrderRow.filled_at <= ended,
            )
        )
        or 0
    )
    if fills == 0:
        raise StrategyArmingError(
            "PAPER_FORWARD_NO_FILLS",
            "the paper-forward window has no filled order for this strategy",
        )
    graph_hash, template_version = strategy_identity(strategy)
    if payload.graph_hash != graph_hash:
        raise StrategyArmingError(
            "ARMING_STALE", "the approval does not name this strategy's parameters"
        )
    if payload.template_version != template_version:
        raise StrategyArmingError(
            "ARMING_STALE", f"this strategy's template version is {template_version}"
        )

    row = arming_row(session, strategy.id) or StrategyArmingRow(strategy_id=strategy.id)
    row.notional_cap_usd = payload.notional_cap_usd
    row.max_positions = payload.max_positions
    row.daily_loss_limit_usd = payload.daily_loss_limit_usd
    row.approval_mode = payload.approval_mode
    row.backtest_id = backtest.id
    row.paper_forward_started_at = started
    row.paper_forward_ended_at = ended
    row.graph_hash = graph_hash
    row.template_version = template_version
    row.approved_by_kind = person.kind
    row.approved_by_id = person.id or person.principal
    row.approved_at = moment
    strategy.status = "active"
    session.add(row)
    session.commit()
    session.refresh(row)
    session.refresh(strategy)
    return row


def disarm_strategy(session: Session, strategy: StrategyRow) -> None:
    """Revoke a person's arming and stop the strategy in one transaction.

    The arming is the strategy's only permission to order, so removing it must also
    take the strategy out of the scheduler: a paused row with no arming cannot order.
    """
    row = arming_row(session, strategy.id)
    if row is None:
        raise StrategyArmingError(
            "ARMING_REQUIRED", "there is no arming to revoke", status_code=409
        )
    session.delete(row)
    strategy.status = "paused"
    session.commit()
    session.refresh(strategy)


def _aware(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


def delete_strategy(session: Session, strategy_id: str) -> bool:
    """Delete a strategy and its run log in one transaction.

    ``StrategyRunRow.strategy_id`` is a foreign key, so the runs must go first on
    Postgres. Orders keep their ``strategy_id`` as an opaque historical string: the
    execution trail is never rewritten, while the strategy's decision log is removed
    with it. Callers that need the log should pause instead of deleting.
    """
    row = session.get(StrategyRow, strategy_id)
    if row is None:
        return False
    arming = session.get(StrategyArmingRow, strategy_id)
    if arming is not None:
        session.delete(arming)
    session.execute(delete(StrategyRunRow).where(StrategyRunRow.strategy_id == strategy_id))
    session.delete(row)
    session.commit()
    return True


def validate_strategy_params(kind: str, params: dict[str, Any] | None) -> None:
    """Validate before persisting, so a bad row never reaches the scheduler."""
    validate_params(cast(StrategyKind, kind), params)


async def run_strategy_once(
    session: Session,
    strategy: StrategyRow,
    token_source: TokenSource,
    order_executor: OrderExecutor,
    *,
    graph_runtime: GraphContextBuilder | None = None,
    plugin_runtime: PluginContextBuilder | None = None,
    plugin_host: PluginHost | None = None,
    plugin_registry: PluginRegistry | None = None,
    now: datetime | None = None,
    mode: str = "paper",
    force: bool = False,
) -> RunResult:
    return await evaluate_strategy(
        session,
        strategy,
        token_source,
        order_executor,
        graph_runtime=graph_runtime,
        plugin_runtime=plugin_runtime,
        plugin_host=plugin_host,
        plugin_registry=plugin_registry,
        now=now,
        mode=mode,
        force=force,
    )
