# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure metadata alert decisions.

An alert needs two observations of the same field inside one window. A single value, a
missing value or a value with no observation time is not a change and never fires. The
decision is separated from the database so every boundary is testable without a clock or
a provider.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from ezchain_adapters.metadata import WINDOW_SECONDS, WINDOWS

DIRECTIONS = ("down", "up")
ACTIONS = ("notify", "exit")

FIELDS: tuple[str, ...] = (
    "market.price_usd",
    "market.market_cap_usd",
    "market.fdv_usd",
    "market.liquidity_usd",
    "market.liquidity_change_pct",
    "liquidity.lp_burned_pct",
    "liquidity.lp_locked_pct",
    "liquidity.lp_lock_duration_seconds",
    "holders.count",
    "holders.change_h1_pct",
    "holders.top_10_pct",
    "holders.dev_holdings_pct",
    "safety.buy_tax_pct",
    "safety.sell_tax_pct",
    "pair_age_seconds",
    *(
        f"windows.{window}.{name}"
        for window in WINDOWS
        for name in (
            "price_change_pct",
            "buys",
            "sells",
            "buy_volume_usd",
            "sell_volume_usd",
            "buying_makers",
            "selling_makers",
            "bsr",
        )
    ),
)


def valid_field(field: str) -> bool:
    return field in FIELDS


def valid_window(window: str) -> bool:
    return window in WINDOWS


def window_seconds(window: str) -> int:
    return WINDOW_SECONDS[window]


def _observed(metric: Mapping[str, Any]) -> datetime | None:
    raw = metric.get("observed_at")
    if not isinstance(raw, str) or not raw:
        return None
    try:
        seen = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return seen if seen.tzinfo is not None else seen.replace(tzinfo=UTC)


def field_value(metadata: Mapping[str, Any], field: str) -> tuple[Decimal | None, datetime | None]:
    """Read one wrapped metric. Unknown values and unprovenanced values stay unknown."""
    node: Any = metadata
    for part in field.split("."):
        if not isinstance(node, Mapping):
            return None, None
        node = node.get(part)
    if not isinstance(node, Mapping) or node.get("known") is not True:
        return None, None
    raw = node.get("value")
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float, Decimal)):
        return None, None
    try:
        value = Decimal(str(raw))
    except (InvalidOperation, ValueError):
        return None, None
    return (value if value.is_finite() else None), _observed(node)


def change_pct(before: Decimal, after: Decimal) -> Decimal | None:
    """Signed percentage change. A zero baseline has no percentage to compare."""
    if before == 0:
        return None
    return (after - before) / abs(before) * Decimal(100)


def decide(
    before: Decimal,
    after: Decimal,
    *,
    direction: str,
    threshold_pct: Decimal,
) -> bool:
    """Whether an observed change crosses the rule's threshold in its direction."""
    change = change_pct(before, after)
    if change is None:
        return False
    if direction == "down":
        return change <= -threshold_pct
    return change >= threshold_pct
