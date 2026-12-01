"""ML mode: features in, scores out, with model provenance on every value.

A strategy or the agent asks an enabled ML plugin for a score. The host owns the
decision: a score is advice, never an order, and an unreachable or disabled model
produces a refusal rather than an invented number. The reference model here is a
small, dependency-free computation over features the host derives from stored candles.
"""

from __future__ import annotations

import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable

REASON_PLUGIN_MISSING = "ml_plugin_missing"
REASON_PLUGIN_DISABLED = "ml_plugin_disabled"
REASON_INPUT_MISMATCH = "ml_input_schema_mismatch"
REASON_SCORE_INVALID = "ml_score_invalid"

REASONS: tuple[str, ...] = (
    REASON_PLUGIN_MISSING,
    REASON_PLUGIN_DISABLED,
    REASON_INPUT_MISMATCH,
    REASON_SCORE_INVALID,
)

ScoreValue = int | float


class ScoreRefusal(ValueError):
    """A typed refusal from the scoring path. ``reason`` is stable and safe to expose."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message

    def to_dict(self) -> dict[str, str]:
        return {"reason": self.reason, "message": self.message}


@dataclass(frozen=True)
class ScoreRequest:
    """What the host asks a model to score, including the schema it intends to use."""

    model_id: str
    version: str
    input_schema: Mapping[str, Any]
    features: Mapping[str, ScoreValue] = field(default_factory=dict)
    observed_at: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "version": self.version,
            "input_schema": dict(self.input_schema),
            "features": dict(self.features),
            "observed_at": None
            if self.observed_at is None
            else self.observed_at.astimezone(UTC).isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ScoreRequest:
        observed = data.get("observed_at")
        return cls(
            model_id=str(data["model_id"]),
            version=str(data["version"]),
            input_schema=dict(data["input_schema"]),
            features={
                str(key): float(value)
                for key, value in dict(data.get("features", {})).items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            },
            observed_at=None if observed is None else datetime.fromisoformat(str(observed)),
        )


@dataclass(frozen=True)
class Score:
    """A model output that says which model and schema produced it."""

    model_id: str
    version: str
    input_schema: Mapping[str, Any]
    score: float
    observed_at: datetime

    def to_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "version": self.version,
            "input_schema": dict(self.input_schema),
            "score": self.score,
            "observed_at": self.observed_at.astimezone(UTC).isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Score:
        try:
            score = float(data["score"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ScoreRefusal(REASON_SCORE_INVALID, "score must be a finite number") from exc
        if score != score or score in (float("inf"), float("-inf")):
            raise ScoreRefusal(REASON_SCORE_INVALID, "score must be a finite number")
        observed = data.get("observed_at")
        moment = (
            datetime.now(UTC)
            if observed is None
            else datetime.fromisoformat(str(observed)).astimezone(UTC)
        )
        return cls(
            model_id=str(data["model_id"]),
            version=str(data["version"]),
            input_schema=dict(data["input_schema"]),
            score=score,
            observed_at=moment,
        )


@runtime_checkable
class MLProvider(Protocol):
    """A plugin that scores features. It sees no key, ledger or network handle."""

    def score(self, request: ScoreRequest) -> Score: ...


def features_from_candles(closes: Sequence[float], *, lookback: int = 3) -> dict[str, ScoreValue]:
    """Build features from the user's own stored candles. No external data is consulted."""
    if lookback < 1:
        raise ScoreRefusal(REASON_INPUT_MISMATCH, "lookback must be at least 1")
    prices = [float(value) for value in closes[-lookback:] if value > 0]
    returns = [
        (current - previous) / previous
        for previous, current in zip(prices, prices[1:], strict=False)
    ]
    return {
        "returns": sum(returns),
        "count": len(returns),
        "last_close": prices[-1] if prices else 0.0,
    }


class TinyScoreModel:
    """Reference ML plugin: the mean of the supplied returns, with provenance attached."""

    MODEL_ID = "tiny-score"
    VERSION = "1.0.0"
    INPUT_SCHEMA: dict[str, Any] = {
        "type": "object",
        "properties": {
            "returns": {"type": "number"},
            "count": {"type": "integer"},
        },
        "required": ["returns", "count"],
    }

    def score(self, request: ScoreRequest) -> Score:
        required = self.INPUT_SCHEMA.get("required", [])
        missing = [name for name in required if name not in request.features]
        if missing:
            raise ScoreRefusal(
                REASON_INPUT_MISMATCH,
                f"features are missing {', '.join(str(name) for name in missing)}",
            )
        count = request.features.get("count", 0)
        value = request.features.get("returns", 0.0)
        total = count if isinstance(count, (int, float)) else 0
        result = value / total if isinstance(total, (int, float)) and total > 0 else 0.0
        return Score(
            model_id=request.model_id,
            version=request.version,
            input_schema=request.input_schema,
            score=float(result),
            observed_at=request.observed_at or datetime.now(UTC),
        )


class ScoringService:
    """Registered ML plugins, each off until enabled."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._providers: dict[str, MLProvider] = {}
        self._enabled: set[str] = set()

    def register(self, plugin_id: str, provider: MLProvider) -> None:
        with self._lock:
            self._providers[plugin_id] = provider

    def enable(self, plugin_id: str) -> None:
        with self._lock:
            if plugin_id not in self._providers:
                raise ScoreRefusal(REASON_PLUGIN_MISSING, f"unknown ML plugin {plugin_id}")
            self._enabled.add(plugin_id)

    def disable(self, plugin_id: str) -> None:
        with self._lock:
            self._enabled.discard(plugin_id)

    def is_enabled(self, plugin_id: str) -> bool:
        with self._lock:
            return plugin_id in self._enabled

    def ask(self, plugin_id: str, request: ScoreRequest) -> Score:
        with self._lock:
            provider = self._providers.get(plugin_id)
            enabled = plugin_id in self._enabled
        if provider is None:
            raise ScoreRefusal(REASON_PLUGIN_MISSING, f"unknown ML plugin {plugin_id}")
        if not enabled:
            raise ScoreRefusal(REASON_PLUGIN_DISABLED, f"ML plugin {plugin_id} is disabled")
        result = provider.score(request)
        if isinstance(result, Mapping):
            result = Score.from_dict(result)
        if not isinstance(result, Score):
            raise ScoreRefusal(REASON_SCORE_INVALID, "ML plugin returned a non-score value")
        if result.model_id != request.model_id or result.version != request.version:
            raise ScoreRefusal(
                REASON_SCORE_INVALID, "score does not declare the requested model and version"
            )
        return result


__all__ = [
    "REASONS",
    "REASON_INPUT_MISMATCH",
    "REASON_PLUGIN_DISABLED",
    "REASON_PLUGIN_MISSING",
    "REASON_SCORE_INVALID",
    "MLProvider",
    "Score",
    "ScoreRefusal",
    "ScoreRequest",
    "ScoringService",
    "TinyScoreModel",
    "features_from_candles",
]
