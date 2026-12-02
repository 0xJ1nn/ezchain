# SPDX-License-Identifier: Apache-2.0
"""Reference data source slot plugin. Every value carries its source and its age."""

from __future__ import annotations

from typing import Any

OBSERVED_AT = "2026-01-01T00:00:00+00:00"


class PriceFeed:
    """A fixed observation whose provenance is part of the value."""

    SOURCE: dict[str, Any] = {"name": "test-vector", "url": None}

    def fetch(self, kind: str, *, chain: str | None = None) -> dict[str, Any]:
        return {
            "value": "1" if kind == "price" else kind,
            "source": dict(self.SOURCE),
            "observed_at": OBSERVED_AT,
            "age_seconds": 0,
        }
