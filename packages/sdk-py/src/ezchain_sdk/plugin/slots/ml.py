# SPDX-License-Identifier: Apache-2.0
"""ML mode slot: features in, scores and forecasts out, with model provenance."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from .base import MethodContract, SlotContract, register_slot


@dataclass(frozen=True)
class Score:
    """One model score. Provenance is part of the value, not a side channel."""

    model_id: str
    version: str
    score: float
    input_schema: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "version": self.version,
            "score": self.score,
            "input_schema": dict(self.input_schema),
        }


@runtime_checkable
class MLMode(Protocol):
    """A model a strategy, alert or the agent may ask for a score."""

    def models(self) -> list[dict[str, object]]: ...

    def score(self, features: Mapping[str, object]) -> Score: ...

    def forecast(self, features: Mapping[str, object], horizon: int) -> list[dict[str, object]]: ...


CONTRACT = register_slot(
    SlotContract(
        slot="ml",
        kind="ml",
        summary=(
            "Scores or forecasts from features the host supplies. Every result carries "
            "model_id, version and input_schema, so a consumer can tell which model "
            "produced it and what it was fed. No performance claim is implied."
        ),
        methods=(
            MethodContract(
                "models", (), "model", "array", "The models this plugin can be asked to run."
            ),
            MethodContract("score", ("features",), "score", "object", "One score."),
            MethodContract(
                "forecast", ("features", "horizon"), "forecast", "array", "A scored path."
            ),
        ),
        shapes={
            "model": ("model_id", "version", "input_schema"),
            "score": ("model_id", "version", "score", "input_schema"),
            "forecast": ("model_id", "version", "horizon", "value", "observed_at"),
        },
        capabilities=("read_market",),
        forbidden_fields=("api_key", "private_key", "seed_phrase", "secret", "ledger_write"),
    )
)


__all__ = ["CONTRACT", "MLMode", "Score"]
