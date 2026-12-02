# SPDX-License-Identifier: Apache-2.0
"""Data source slot: every value carries a source and an age."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, runtime_checkable

from .base import MethodContract, SlotContract, register_slot


@dataclass(frozen=True)
class SourcedValue:
    """A value that says where it came from and when it was observed.

    A missing or stale observation is not guessed into a fresh-looking zero: ``age_seconds``
    is computed by the host from the source's own clock, never by the plugin from wall time.
    """

    value: str
    source: Mapping[str, Any]
    observed_at: datetime
    age_seconds: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "source": dict(self.source),
            "observed_at": self.observed_at.isoformat(),
            "age_seconds": self.age_seconds,
        }


@runtime_checkable
class DataSourceSlot(Protocol):
    """Prices, metadata, wallet activity or news with provenance on every value."""

    def fetch(self, kind: str, *, chain: str | None = None) -> SourcedValue: ...


CONTRACT = register_slot(
    SlotContract(
        slot="data_source",
        kind="data_source",
        summary=(
            "Supplies prices, metadata, wallet activity or news. Every value carries a "
            "source and an age; the host refuses an unknown or stale observation under "
            "the same fail-closed rules it uses for its own sources."
        ),
        methods=(
            MethodContract(
                "fetch",
                ("kind", "chain"),
                "value",
                "object",
                "One sourced value; source and age are mandatory.",
            ),
        ),
        shapes={"value": ("value", "source", "observed_at", "age_seconds")},
        capabilities=("read_market",),
        forbidden_fields=("api_key", "private_key", "seed_phrase", "secret", "ledger_write"),
    )
)


__all__ = ["CONTRACT", "DataSourceSlot", "SourcedValue"]
