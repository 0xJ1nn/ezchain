# SPDX-License-Identifier: AGPL-3.0-or-later
"""ML mode asks an enabled plugin for a score, with provenance on every value."""

from __future__ import annotations

import importlib
import math
import re
from decimal import Decimal
from pathlib import Path

import pytest

from ezchain_sdk.plugin.ml import (
    REASON_PLUGIN_DISABLED,
    REASON_PLUGIN_MISSING,
    REASON_SCORE_INVALID,
    MLMode,
    ScoreRefusal,
    ScoringService,
    features_from_candles,
)
from ezchain_sdk.plugin.slots import SLOTS
from ezchain_sdk.plugin.slots.ml import Score

TEMPLATES = Path(__file__).resolve().parents[2] / "packages/sdk-py/src/ezchain_sdk/templates/slots"
MODULE = Path(__file__).resolve().parents[2] / "packages/sdk-py/src/ezchain_sdk/plugin/ml.py"
_DEFAULT = object()


def score_of(model_id: str = "tiny-score", version: str = "1.0.0") -> Score:
    return Score(model_id=model_id, version=version, score=0.25, input_schema={"type": "object"})


class FixedModel:
    """A test plugin with the slot's method shape and no network or key."""

    def __init__(self, result: object = _DEFAULT) -> None:
        self._result = score_of() if result is _DEFAULT else result

    def models(self) -> list[dict[str, object]]:
        return [{"model_id": "tiny-score", "version": "1.0.0", "input_schema": {}}]

    def score(self, features: object) -> object:
        return self._result

    def forecast(self, features: object, horizon: int) -> list[dict[str, object]]:
        return []


def test_features_match_the_reference_template_shape() -> None:
    features = features_from_candles([100.0, 101.0, 102.0, 103.0], lookback=3)
    assert features["returns"] == pytest.approx([1 / 101, 1 / 102])
    assert features_from_candles([100.0], lookback=3)["returns"] == []
    assert features_from_candles([-1.0, 0.0, 100.0], lookback=3)["returns"] == []


def test_a_short_lookback_is_refused() -> None:
    with pytest.raises(ScoreRefusal) as refusal:
        features_from_candles([100.0, 101.0], lookback=0)
    assert refusal.value.reason == REASON_SCORE_INVALID


def test_non_numeric_candles_are_skipped() -> None:
    """Malformed stored candles are ignored, not turned into a crash."""
    features = features_from_candles([1.0, "x", 3.0, None, True, float("nan")], lookback=6)
    assert features["returns"] == pytest.approx([2.0])


def test_the_reference_template_scores_the_derived_features(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    template = TEMPLATES / "ml"
    monkeypatch.syspath_prepend(str(template))
    module = importlib.import_module("ml")
    score = module.TinyScore().score(features_from_candles([100.0, 101.0, 102.0, 103.0]))
    assert score["model_id"] == module.TinyScore.MODEL_ID
    assert score["score"] == pytest.approx((1 / 101 + 1 / 102) / 2)
    assert SLOTS["ml"].method_names == ("models", "score", "forecast")


def test_only_an_enabled_plugin_is_asked() -> None:
    service = ScoringService()
    plugin: MLMode = FixedModel()
    service.register("com.example.ml", plugin)
    with pytest.raises(ScoreRefusal) as disabled:
        service.ask("com.example.ml", {"returns": [0.01]}, model_id="tiny-score", version="1.0.0")
    assert disabled.value.reason == REASON_PLUGIN_DISABLED

    service.enable("com.example.ml")
    assert service.is_enabled("com.example.ml") is True
    assert (
        service.ask(
            "com.example.ml", {"returns": [0.01]}, model_id="tiny-score", version="1.0.0"
        ).score
        == 0.25
    )
    service.disable("com.example.ml")
    assert service.is_enabled("com.example.ml") is False


def test_an_unknown_plugin_is_refused_and_cannot_be_enabled() -> None:
    service = ScoringService()
    with pytest.raises(ScoreRefusal) as missing:
        service.ask("com.example.missing", {}, model_id="m", version="1.0.0")
    assert missing.value.reason == REASON_PLUGIN_MISSING
    with pytest.raises(ScoreRefusal) as enable_missing:
        service.enable("com.example.missing")
    assert enable_missing.value.reason == REASON_PLUGIN_MISSING


@pytest.mark.parametrize(
    "result",
    (
        score_of(model_id="some-other"),
        score_of(version="9.9.9"),
        Score(model_id="tiny-score", version="1.0.0", score=math.inf, input_schema={}),
        Score(model_id="tiny-score", version="1.0.0", score="0.5", input_schema={}),  # type: ignore[arg-type]
        Score(model_id="tiny-score", version="1.0.0", score=None, input_schema={}),  # type: ignore[arg-type]
        Score(model_id="tiny-score", version="1.0.0", score=True, input_schema={}),  # type: ignore[arg-type]
        Score(model_id="tiny-score", version="1.0.0", score=Decimal("0.5"), input_schema={}),  # type: ignore[arg-type]
        "not-a-score",
        None,
    ),
)
def test_a_mismatched_or_invalid_result_is_refused(result: object) -> None:
    service = ScoringService()
    service.register("com.example.ml", FixedModel(result))
    service.enable("com.example.ml")
    with pytest.raises(ScoreRefusal) as refusal:
        service.ask("com.example.ml", {}, model_id="tiny-score", version="1.0.0")
    assert refusal.value.reason == REASON_SCORE_INVALID


def test_the_host_side_adds_no_second_slot_contract() -> None:
    source = MODULE.read_text(encoding="utf-8")
    assert "register_slot" not in source
    assert "SlotContract" not in source
    assert SLOTS["ml"].kind == "ml"


def test_no_performance_claim_in_the_ml_surface() -> None:
    banned = re.compile(
        r"\b(APR|win[- ]rate|accuracy|profit|guaranteed|better than|outperform|risk[- ]free)\b",
        re.IGNORECASE,
    )
    files = [MODULE, *sorted((TEMPLATES / "ml").glob("*"))]
    for path in files:
        if path.is_file():
            assert banned.search(path.read_text(encoding="utf-8")) is None, path
