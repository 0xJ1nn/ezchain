# SPDX-License-Identifier: Apache-2.0
"""Reference ML slot plugin: a tiny, dependency-free score on real candles a host feeds it.

No performance is claimed. The score is a plain mean of supplied returns, with the model
identity and input schema attached to every result.
"""

from __future__ import annotations

from typing import Any


class TinyScore:
    MODEL_ID = "template-tiny-score"
    VERSION = "1.0.0"
    INPUT_SCHEMA: dict[str, Any] = {
        "type": "object",
        "properties": {"returns": {"type": "array", "items": {"type": "number"}}},
        "required": ["returns"],
    }

    def models(self) -> list[dict[str, Any]]:
        return [
            {
                "model_id": self.MODEL_ID,
                "version": self.VERSION,
                "input_schema": self.INPUT_SCHEMA,
            }
        ]

    def score(self, features: dict[str, Any]) -> dict[str, Any]:
        returns = features.get("returns", [])
        values = [float(item) for item in returns if isinstance(item, (int, float))]
        value = sum(values) / len(values) if values else 0.0
        return {
            "model_id": self.MODEL_ID,
            "version": self.VERSION,
            "score": value,
            "input_schema": self.INPUT_SCHEMA,
        }

    def forecast(self, features: dict[str, Any], horizon: int) -> list[dict[str, Any]]:
        value = self.score(features)["score"]
        return [
            {
                "model_id": self.MODEL_ID,
                "version": self.VERSION,
                "horizon": step,
                "value": value,
                "observed_at": "2026-01-01T00:00:00+00:00",
            }
            for step in range(max(0, horizon))
        ]
