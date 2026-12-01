"""Reference ML plugin: a dependency-free score over features from the user's own candles.

The host derives the features from stored candles and passes them in; this module reads
no chain, opens no socket and holds no key. It computes a mean of supplied returns and
attaches the model identity and input schema to the result.
"""

from __future__ import annotations

from typing import Any


class TinyScore:
    MODEL_ID = "template-tiny-score"
    VERSION = "1.0.0"
    INPUT_SCHEMA: dict[str, Any] = {
        "type": "object",
        "properties": {"returns": {"type": "number"}, "count": {"type": "integer"}},
        "required": ["returns", "count"],
    }

    def score(self, request: dict[str, Any]) -> dict[str, Any]:
        features = request.get("features", {})
        missing = [name for name in self.INPUT_SCHEMA["required"] if name not in features]
        if missing:
            raise ValueError("features are missing " + ", ".join(missing))
        count = float(features.get("count", 0))
        total = float(features.get("returns", 0))
        return {
            "model_id": request.get("model_id", self.MODEL_ID),
            "version": request.get("version", self.VERSION),
            "input_schema": self.INPUT_SCHEMA,
            "score": total / count if count > 0 else 0.0,
            "observed_at": request.get("observed_at", "2026-01-01T00:00:00+00:00"),
        }
