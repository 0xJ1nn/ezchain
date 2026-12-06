# SPDX-License-Identifier: Apache-2.0
"""Contract probe for the data source reference plugin. Stdlib only; run by the host CLI."""

from __future__ import annotations

from data_source import PriceFeed  # type: ignore[import-not-found]


def run() -> dict[str, object]:
    impl = PriceFeed()
    return {
        "slot": "data_source",
        "plugin": "template.data_source.price_feed",
        "methods": {
            "fetch": {"ok": True, "value": impl.fetch("price", chain="solana")},
        },
    }
