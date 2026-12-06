# SPDX-License-Identifier: AGPL-3.0-or-later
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

Exits never trap funds. The daily notional and daily-loss caps gate new risk only, and a
reduce-only sell is not charged against the per-order cap either: a stop that a size gate
can veto is a stop that does not work. A sell whose proceeds carry a fraction of a minor
unit is rounded for the comparison rather than refused. Chain enablement is different: a
chain the operator did not enable has no live adapter, so every live order on it is
refused.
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

    The intent carries the strategy's version and the check compares it with ``version``:
    a record for 1.0.0 does not admit a 2.0.0 run, whose logic the gate never saw.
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
        self,
        *,
        chain: str,
        strategy_id: str | None,
        usage: LiveDayUsage | None,
        strategy_version: str | None = None,
    ) -> str | None:
        """The checks that need no quote. ``None`` when the intent may be priced."""
        if not self.enabled_chains or chain not in self.enabled_chains:
            return LIVE_CHAIN_NOT_ENABLED
        # A strategy may only trade live on the record for the exact version it is
        # running. An intent that names no version cannot be matched to a record, so it
        # is refused rather than admitted on the strength of its id.
        if strategy_id is not None:
            gate = self.strategy_gates.get(strategy_id)
            if gate is None or strategy_version is None or gate.version != strategy_version:
                return LIVE_STRATEGY_NOT_GATED
        if usage is None:
            return LIVE_SPEND_UNKNOWN
        if not (
            self.max_order_minor and self.max_daily_notional_minor and self.max_daily_loss_minor
        ):
            return LIVE_SPEND_NOT_CONFIGURED
        return None

    def check_order(
        self,
        *,
        side: str,
        amount_usd: Decimal,
        usage: LiveDayUsage,
        reduce_only: bool = False,
    ) -> str | None:
        """The checks on a priced order. ``None`` when it may be signed.

        A reduce-only exit skips every spend cap: it returns assets rather than opening
        risk, and ``SAFETY.md`` §4 says a stop is never blocked by an entry gate. A
        sell whose proceeds do not convert to a whole minor unit is rounded for the cap
        comparison instead of being refused as unknown.
        """
        if reduce_only and side != "buy":
            return None
        try:
            notional = to_minor_units(amount_usd, field="live order notional")
        except MoneyError:
            if side != "buy":
                return None
            return LIVE_SPEND_UNKNOWN
        if notional <= 0:
            if side != "buy":
                return None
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
