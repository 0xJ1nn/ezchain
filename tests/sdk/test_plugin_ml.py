"""ML mode asks an enabled plugin for a score, with provenance on every value."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from ezchain_sdk.manifest import load_manifest
from ezchain_sdk.plugin.ml import (
    REASON_INPUT_MISMATCH,
    REASON_PLUGIN_DISABLED,
    REASON_PLUGIN_MISSING,
    REASON_SCORE_INVALID,
    MLProvider,
    Score,
    ScoreRefusal,
    ScoreRequest,
    ScoringService,
    TinyScoreModel,
    features_from_candles,
)

TEMPLATE = Path(__file__).resolve().parents[2] / "packages/sdk-py/src/ezchain_sdk/templates/ml_mode"
NOW = datetime(2026, 1, 1, tzinfo=UTC)


def request(**changes: object) -> ScoreRequest:
    body: dict[str, Any] = {
        "model_id": TinyScoreModel.MODEL_ID,
        "version": TinyScoreModel.VERSION,
        "input_schema": TinyScoreModel.INPUT_SCHEMA,
        "features": {"returns": 0.03, "count": 3},
        "observed_at": NOW,
    }
    body.update(changes)
    return ScoreRequest.from_dict(body)


def test_request_and_score_round_trip_through_json() -> None:
    ask = request()
    body = json.loads(json.dumps(ask.to_dict()))
    restored = ScoreRequest.from_dict(body)
    assert restored.features == {"returns": 0.03, "count": 3.0}
    score = TinyScoreModel().score(restored)
    wire = json.loads(json.dumps(score.to_dict()))
    decoded = Score.from_dict(wire)
    assert decoded.score == pytest.approx(0.01)
    assert decoded.model_id == ask.model_id
    assert decoded.version == ask.version
    assert decoded.input_schema == ask.input_schema


def test_features_come_from_the_users_own_candles() -> None:
    features = features_from_candles([100.0, 101.0, 102.0, 103.0], lookback=3)
    assert features["count"] == 2
    assert features["returns"] == pytest.approx(1 / 101 + 1 / 102)
    assert features["last_close"] == 103.0
    assert features_from_candles([], lookback=3)["count"] == 0


def test_scoring_service_refuses_a_disabled_or_unknown_plugin() -> None:
    service = ScoringService()
    service.register("com.example.ml", TinyScoreModel())
    with pytest.raises(ScoreRefusal) as disabled:
        service.ask("com.example.ml", request())
    assert disabled.value.reason == REASON_PLUGIN_DISABLED
    with pytest.raises(ScoreRefusal) as missing:
        service.ask("com.example.missing", request())
    assert missing.value.reason == REASON_PLUGIN_MISSING

    service.enable("com.example.ml")
    assert service.is_enabled("com.example.ml") is True
    assert service.ask("com.example.ml", request()).score == pytest.approx(0.01)
    service.disable("com.example.ml")
    assert service.is_enabled("com.example.ml") is False


def test_input_schema_and_result_are_checked() -> None:
    with pytest.raises(ScoreRefusal) as mismatch:
        TinyScoreModel().score(request(features={"count": 3}))
    assert mismatch.value.reason == REASON_INPUT_MISMATCH

    service = ScoringService()

    class BadModel:
        def score(self, _request: ScoreRequest) -> Score:
            return Score(
                model_id="some-other",
                version="9.9.9",
                input_schema={},
                score=0.0,
                observed_at=NOW,
            )

    provider: MLProvider = BadModel()
    service.register("com.example.bad", provider)
    service.enable("com.example.bad")
    with pytest.raises(ScoreRefusal) as wrong_model:
        service.ask("com.example.bad", request())
    assert wrong_model.value.reason == REASON_SCORE_INVALID

    with pytest.raises(ScoreRefusal) as non_finite:
        Score.from_dict(
            {
                "model_id": "m",
                "version": "1.0.0",
                "input_schema": {},
                "score": "not-a-number",
            }
        )
    assert non_finite.value.reason == REASON_SCORE_INVALID


def test_reference_plugin_is_a_valid_dependency_free_manifest() -> None:
    manifest = load_manifest(TEMPLATE / "ezchain.plugin.json")
    assert manifest.id == "template.ml_mode.tiny_score"
    assert manifest.permissions == frozenset()
    source = (TEMPLATE / "score.py").read_text(encoding="utf-8")
    for forbidden in ("import socket", "import requests", "from urllib", "open("):
        assert forbidden not in source


def test_no_performance_claim_in_the_ml_surface() -> None:
    banned = re.compile(
        r"\b(APR|win[- ]rate|accuracy|profit|guaranteed|better than|outperform|risk[- ]free)\b",
        re.IGNORECASE,
    )
    files = [
        Path(__file__).resolve().parents[2] / "packages/sdk-py/src/ezchain_sdk/plugin/ml.py",
        TEMPLATE / "score.py",
        TEMPLATE / "ezchain.plugin.json",
    ]
    for path in files:
        assert banned.search(path.read_text(encoding="utf-8")) is None, path
