"""Live-only spend caps and per-chain enable gates, inert until an operator sets them.

Live money is not paper money, so it carries a second budget that paper never sees: a
largest single order, a daily notional, a daily realized loss, the chains this build may
trade live, and a passing gate record for every strategy version that may place a live
order. One object holds all of it, in integer ledger minor units, and the pipeline asks it
before it creates an order.

The defaults are the inert end: a zero cap and no enabled chain. A live intent is refused
until an operator states a budget, so shipping this feature enables nothing. Every
comparison is exact — ``amount_usd`` is converted with the same minor-unit function the
ledger uses — and a figure the caller cannot supply is not treated as zero: an unreadable
daily usage refuses the live intent with ``LIVE_SPEND_UNKNOWN``.

Exits never trap funds. The daily notional and daily-loss caps gate new risk only; a sell
that reduces the held position is charged against the per-order cap but is not blocked by
the daily budgets. Chain enablement is different: a chain the operator did not enable has
no live adapter, so every live order on it is refused.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal

from .money import MoneyError, to_minor_units

LIVE_SPEND_NOT_CONFIGURED = "LIVE_SPEND_NOT_CONFIGURED"
LIVE_SPEND_UNKNOWN = "LIVE_SPEND_UNKNOWN"
LIVE_CHAIN_NOT_ENABLED = "LIVE_CHAIN_NOT_ENABLED"
LIVE_ORDER_ABOVE_CAP = "LIVE_ORDER_ABOVE_CAP"
LIVE_DAILY_NOTIONAL_ABOVE_CAP = "LIVE_DAILY_NOTIONAL_ABOVE_CAP"
LIVE_DAILY_LOSS_ABOVE_CAP = "LIVE_DAILY_LOSS_ABOVE_CAP"
LIVE_STRATEGY_NOT_GATED = "LIVE_STRATEGY_NOT_GATED"


@dataclass(frozen=True)
class LiveDayUsage:
    """What this wallet has already spent and lost today, in ledger minor units."""

    notional_minor: int = 0
    realized_loss_minor: int = 0

    def __post_init__(self) -> None:
        if self.notional_minor < 0 or self.realized_loss_minor < 0:
            raise ValueError("live usage is a non-negative count of minor units")


@dataclass(frozen=True)
class LiveStrategyGate:
    """A strategy version's passing paper-to-live gate record.

    ``version`` is recorded so the fact is auditable; the intent names only the strategy
    id, so the check is that some passing record exists for that id.
    """

    strategy_id: str
    version: str


@dataclass(frozen=True)
class LiveSpendLimits:
    """The live budget and enable list. Zero spend and no chain is the default."""

    max_order_minor: int = 0
    max_daily_notional_minor: int = 0
    max_daily_loss_minor: int = 0
    enabled_chains: frozenset[str] = frozenset()
    strategy_gates: Mapping[str, LiveStrategyGate] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.max_order_minor < 0 or self.max_daily_notional_minor < 0:
            raise ValueError("a live cap cannot be negative")
        if self.max_daily_loss_minor < 0:
            raise ValueError("a live loss cap cannot be negative")

    def preflight(
        self, *, chain: str, strategy_id: str | None, usage: LiveDayUsage | None
    ) -> str | None:
        """The checks that need no quote. ``None`` when the intent may be priced."""
        if not self.enabled_chains or chain not in self.enabled_chains:
            return LIVE_CHAIN_NOT_ENABLED
        if strategy_id is not None and strategy_id not in self.strategy_gates:
            return LIVE_STRATEGY_NOT_GATED
        if usage is None:
            return LIVE_SPEND_UNKNOWN
        if not (
            self.max_order_minor and self.max_daily_notional_minor and self.max_daily_loss_minor
        ):
            return LIVE_SPEND_NOT_CONFIGURED
        return None

    def check_order(self, *, side: str, amount_usd: Decimal, usage: LiveDayUsage) -> str | None:
        """The checks on a priced order. ``None`` when it may be signed."""
        try:
            notional = to_minor_units(amount_usd, field="live order notional")
        except MoneyError:
            return LIVE_SPEND_UNKNOWN
        if notional <= 0:
            return LIVE_SPEND_UNKNOWN
        if not self.max_order_minor:
            return LIVE_SPEND_NOT_CONFIGURED
        if notional > self.max_order_minor:
            return LIVE_ORDER_ABOVE_CAP
        if side != "buy":
            return None
        if not self.max_daily_notional_minor:
            return LIVE_SPEND_NOT_CONFIGURED
        if usage.notional_minor + notional > self.max_daily_notional_minor:
            return LIVE_DAILY_NOTIONAL_ABOVE_CAP
        if not self.max_daily_loss_minor:
            return LIVE_SPEND_NOT_CONFIGURED
        if usage.realized_loss_minor >= self.max_daily_loss_minor:
            return LIVE_DAILY_LOSS_ABOVE_CAP
        return None


__all__ = [
    "LIVE_CHAIN_NOT_ENABLED",
    "LIVE_DAILY_LOSS_ABOVE_CAP",
    "LIVE_DAILY_NOTIONAL_ABOVE_CAP",
    "LIVE_ORDER_ABOVE_CAP",
    "LIVE_SPEND_NOT_CONFIGURED",
    "LIVE_SPEND_UNKNOWN",
    "LIVE_STRATEGY_NOT_GATED",
    "LiveDayUsage",
    "LiveSpendLimits",
    "LiveStrategyGate",
]
