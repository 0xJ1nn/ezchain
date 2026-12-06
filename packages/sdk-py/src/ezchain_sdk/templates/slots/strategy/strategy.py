# SPDX-License-Identifier: Apache-2.0
"""Reference strategy slot plugin. Test vectors only; proposes intents, never orders."""

from __future__ import annotations

from typing import Any


class MeanReversion:
    """Proposes one small buy intent below a host-supplied baseline."""

    def on_candle(self, ctx: dict[str, Any], candle: dict[str, Any]) -> list[dict[str, Any]]:
        price = float(candle.get("close", "0"))
        baseline = float(ctx.get("baseline", "0"))
        if baseline <= 0 or price >= baseline * 0.99:
            return []
        return [
            {
                "side": "buy",
                "notional_usd": "25",
                "reason": "below_baseline",
                "dedupe_key": None,
                "limit_price": None,
                "ttl_s": None,
                "size_pct": None,
            }
        ]

    def on_timer(self, ctx: dict[str, Any]) -> list[dict[str, Any]]:
        if not ctx.get("below", False):
            return []
        return self.on_candle({"baseline": ctx.get("baseline", "1")}, {"close": "0.98"})

    def state(self) -> dict[str, object]:
        return {"version": 1}
