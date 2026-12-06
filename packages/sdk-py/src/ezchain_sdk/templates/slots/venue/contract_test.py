# SPDX-License-Identifier: Apache-2.0
"""Contract probe for the venue reference plugin. Stdlib only; run by the host CLI."""

from __future__ import annotations

from venue import StaticVenue  # type: ignore[import-not-found]


def run() -> dict[str, object]:
    impl = StaticVenue()
    markets, _source = impl.markets(chain="solana", query="TEST", limit=1)
    return {
        "slot": "venue",
        "plugin": "template.venue.static_venue",
        "methods": {
            "quote": {
                "ok": True,
                "value": impl.quote(
                    chain="solana", token_address="TEST_ONLY_TOKEN", side="buy", amount_usd="10"
                ),
            },
            "markets": {"ok": True, "value": markets},
        },
    }
