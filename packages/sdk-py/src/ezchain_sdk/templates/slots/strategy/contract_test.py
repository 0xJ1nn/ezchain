# SPDX-License-Identifier: Apache-2.0
"""Contract probe for the strategy reference plugin. Stdlib only; run by the host CLI."""

from __future__ import annotations

from strategy import MeanReversion  # type: ignore[import-not-found]


def run() -> dict[str, object]:
    impl = MeanReversion()
    return {
        "slot": "strategy",
        "plugin": "template.strategy.mean_reversion",
        "methods": {
            "on_candle": {
                "ok": True,
                "value": impl.on_candle({"baseline": "1"}, {"close": "0.98"}),
            },
            "on_timer": {"ok": True, "value": impl.on_timer({"baseline": "1", "below": True})},
        },
    }
