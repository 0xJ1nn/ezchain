# SPDX-License-Identifier: Apache-2.0
"""Ask an enabled ML plugin for a score, with provenance on every value.

The slot contract in :mod:`ezchain_sdk.plugin.slots.ml` says what an ML plugin must
implement. This module is the host side of it: a strategy or the agent asks a registered
plugin for a score, and only a plugin the user has enabled answers. A missing, disabled or
mismatched model is refused with a stable reason instead of inventing a number, because a
score is advice the decision path may use or refuse, never an order.

Diagnostics here stay in the SDK's lowercase token namespace, next to the isolation host's
reasons. They are not money-path reason codes.
"""

from __future__ import annotations

import math
import threading
from collections.abc import Mapping, Sequence
from typing import Any

from .slots.ml import MLMode, Score

REASON_PLUGIN_MISSING = "ml_plugin_missing"
REASON_PLUGIN_DISABLED = "ml_plugin_disabled"
REASON_SCORE_INVALID = "ml_score_invalid"

REASONS: tuple[str, ...] = (
    REASON_PLUGIN_MISSING,
    REASON_PLUGIN_DISABLED,
    REASON_SCORE_INVALID,
)


class ScoreRefusal(ValueError):
    """A typed refusal from the scoring path. ``reason`` is stable and safe to expose."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.message = message

    def to_dict(self) -> dict[str, str]:
        return {"reason": self.reason, "message": self.message}


def features_from_candles(closes: Sequence[float], *, lookback: int = 3) -> dict[str, Any]:
    """Build the slot's feature shape from the user's own stored candles.

    Only closes the host already holds are read; no provider is called and no chain is
    opened. The result matches the reference template's ``returns`` array, so the same
    features work for any plugin that declares that input schema.
    """
    if lookback < 1:
        raise ScoreRefusal(REASON_SCORE_INVALID, "lookback must be at least 1")
    prices: list[float] = []
    for value in closes[-lookback:]:
        if isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number) and number > 0:
            prices.append(number)
    returns = [
        (current - previous) / previous
        for previous, current in zip(prices, prices[1:], strict=False)
    ]
    return {"returns": returns}


def _checked(result: object, model_id: str, version: str) -> Score:
    """Judge one plugin result against the requested provenance."""
    if not isinstance(result, Score):
        raise ScoreRefusal(REASON_SCORE_INVALID, "ML plugin returned a non-score value")
    score = result.score
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(score):
        raise ScoreRefusal(REASON_SCORE_INVALID, "score must be a finite number")
    if result.model_id != model_id or result.version != version:
        raise ScoreRefusal(
            REASON_SCORE_INVALID, "score does not declare the requested model and version"
        )
    return result


class ScoringService:
    """Registered ML plugins, each off until the user enables it.

    The host owns the decision to ask. Enabling is explicit and per plugin, so a plugin
    that is installed but not turned on cannot be reached by a strategy or the agent.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._plugins: dict[str, MLMode] = {}
        self._enabled: set[str] = set()

    def register(self, plugin_id: str, plugin: MLMode) -> None:
        with self._lock:
            self._plugins[plugin_id] = plugin

    def enable(self, plugin_id: str) -> None:
        with self._lock:
            if plugin_id not in self._plugins:
                raise ScoreRefusal(REASON_PLUGIN_MISSING, f"unknown ML plugin {plugin_id}")
            self._enabled.add(plugin_id)

    def disable(self, plugin_id: str) -> None:
        with self._lock:
            self._enabled.discard(plugin_id)

    def is_enabled(self, plugin_id: str) -> bool:
        with self._lock:
            return plugin_id in self._enabled

    def ask(
        self,
        plugin_id: str,
        features: Mapping[str, Any],
        *,
        model_id: str,
        version: str,
    ) -> Score:
        """Ask one enabled plugin for a score of ``features`` at a named model version."""
        with self._lock:
            plugin = self._plugins.get(plugin_id)
            enabled = plugin_id in self._enabled
        if plugin is None:
            raise ScoreRefusal(REASON_PLUGIN_MISSING, f"unknown ML plugin {plugin_id}")
        if not enabled:
            raise ScoreRefusal(REASON_PLUGIN_DISABLED, f"ML plugin {plugin_id} is disabled")
        return _checked(plugin.score(features), model_id, version)


__all__ = [
    "REASONS",
    "REASON_PLUGIN_DISABLED",
    "REASON_PLUGIN_MISSING",
    "REASON_SCORE_INVALID",
    "ScoreRefusal",
    "ScoringService",
    "features_from_candles",
]
